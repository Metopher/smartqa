"""Tests for the AI Lab features: spec diff, usage tracking, auto-fix, mutation testing, chat.

The LLM is replaced by scripted fakes, so these run without a Groq key.
"""

from types import SimpleNamespace

import pytest

from core import db, executor, ingest, llm, mutation
from core.agents import analyst, assistant, fixer
from tests.conftest import EXAMPLES


# ---------- spec diff ----------

def _req(code, source, desc=None, ambiguous=False):
    """Build an analyst Requirement for the fake extractor."""
    return analyst.Requirement(req_code=code, description=desc or source, is_ambiguous=ambiguous,
                               source_text=source)


def test_spec_diff_keeps_unchanged_and_catches_small_edits(project, monkeypatch):
    """Unchanged keeps its tests; a 400 -> 409 edit is 'changed'; added/removed are detected."""
    first = [_req("REQ-1", "Create returns 201."), _req("REQ-2", "Overdraw returns 400."),
             _req("REQ-3", "Delete returns 204.")]
    monkeypatch.setattr(analyst, "extract_requirements", lambda spec, pid=None: first)
    analyst.analyze_project(project)
    reqs = {r["req_code"]: r for r in db.list_requirements(project)}
    for r in reqs.values():
        db.add_test_case(r["id"], "test_x", "d", "def test_x():\n    pass\n")

    # Reworded description but same spec text, one number changed, one removed, one new.
    second = [_req("REQ-1", "Create  returns 201.", desc="POST creates an account (201)"),
              _req("REQ-2", "Overdraw returns 409."), _req("REQ-4", "List returns 200.")]
    monkeypatch.setattr(analyst, "extract_requirements", lambda spec, pid=None: second)
    diff = analyst.analyze_project(project)

    assert diff == {"new": ["REQ-4"], "changed": ["REQ-2"], "unchanged": ["REQ-1"], "removed": ["REQ-3"]}
    after = {r["req_code"]: r for r in db.list_requirements(project)}
    assert db.count_tests_of_requirement(after["REQ-1"]["id"]) == 1     # kept
    assert db.count_tests_of_requirement(after["REQ-2"]["id"]) == 0     # to regenerate
    assert after["REQ-1"]["description"] == "Create returns 201."     # stored wording kept
    assert "REQ-3" not in after


def test_fresh_run_regenerates_everything(project, monkeypatch):
    """fresh=True marks every requirement as new."""
    reqs = [_req("REQ-1", "Create returns 201.")]
    monkeypatch.setattr(analyst, "extract_requirements", lambda spec, pid=None: reqs)
    analyst.analyze_project(project)
    assert analyst.analyze_project(project, fresh=True)["new"] == ["REQ-1"]


# ---------- usage tracking ----------

class _FakeStructured:
    """Stands in for llm.with_structured_output(..., include_raw=True)."""

    def __init__(self, answers):
        """`answers` are returned (or raised) one per invoke call."""
        self.answers = list(answers)

    def invoke(self, _messages):
        """Return the next scripted answer."""
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_ask_structured_records_usage_and_retries(project, monkeypatch):
    """A bad answer is retried; every attempt is recorded with tokens and ok flag."""
    raw = SimpleNamespace(usage_metadata={"input_tokens": 120, "output_tokens": 30})
    good = analyst.RequirementList(requirements=[])
    fake = _FakeStructured([ValueError("tool call failed"),
                            {"raw": raw, "parsed": None, "parsing_error": ValueError("bad json")},
                            {"raw": raw, "parsed": good, "parsing_error": None}])
    monkeypatch.setattr(llm, "get_llm", lambda: SimpleNamespace(with_structured_output=lambda *a, **k: fake))

    assert llm.ask_structured(analyst.RequirementList, "s", "u", agent="analyst", project_id=project) == good
    usage = db.usage_by_agent(project)
    assert usage[0]["agent"] == "analyst" and usage[0]["calls"] == 3 and usage[0]["failures"] == 2
    assert usage[0]["input_tokens"] == 240


def test_ask_structured_gives_up_after_three_bad_answers(project, monkeypatch):
    """Three malformed answers raise a clear error instead of looping forever."""
    fake = _FakeStructured([ValueError("bad")] * 3)
    monkeypatch.setattr(llm, "get_llm", lambda: SimpleNamespace(with_structured_output=lambda *a, **k: fake))
    with pytest.raises(RuntimeError, match="failed 3 times"):
        llm.ask_structured(analyst.RequirementList, "s", "u", project_id=project)


# ---------- auto-fix ----------

def test_apply_edits_is_strict(tmp_path):
    """Edits must target an existing file inside the project with a unique match."""
    (tmp_path / "a.py").write_text("x = 1\ny = 1\n")
    edit = fixer.CodeEdit
    with pytest.raises(fixer.EditError, match="found 2 times"):
        fixer.apply_edits(tmp_path, [edit(file_path="a.py", search="= 1", replace="= 2")])
    with pytest.raises(fixer.EditError, match="no such file"):
        fixer.apply_edits(tmp_path, [edit(file_path="../etc/passwd", search="x", replace="y")])
    diff = fixer.apply_edits(tmp_path, [edit(file_path="a.py", search="x = 1", replace="x = 2")])
    assert "-x = 1" in diff and "+x = 2" in diff


OVERDRAW_TEST = ("from bank.app import create_app\n"
                 "def test_overdraw():\n    c = create_app().test_client()\n"
                 "    c.post('/accounts', json={'owner': 'A'})\n"
                 "    c.post('/accounts/1/deposit', json={'amount': 10})\n"
                 "    assert c.post('/accounts/1/withdraw', json={'amount': 11}).status_code == 400\n")
DEPOSIT_TEST = ("from bank.app import create_app\n"
                "def test_deposit():\n    c = create_app().test_client()\n"
                "    assert c.post('/accounts', json={'owner': 'Ann'}).get_json()['owner'] == 'Ann'\n"
                "    assert c.post('/accounts/1/deposit', json={'amount': 5}).get_json()['balance'] == 5\n")


def _bank_project_with_results(project):
    """Load the bank demo, add two approved tests and a run where the overdraw test failed."""
    root = ingest.load_from_zip(project, EXAMPLES / "bank_app.zip")
    executor.prepare_env(root)
    ingest.ingest_project(project)
    req = db.add_requirement(project, "REQ-6", "Overdraw rejected with 400", source_text="x")
    t1 = db.add_test_case(req, "test_overdraw", "d", OVERDRAW_TEST)
    t2 = db.add_test_case(req, "test_deposit", "d", DEPOSIT_TEST)
    for t in (t1, t2):
        db.update_test_case(t, status="approved")
    run = db.create_run(project)
    results = executor.run_tests(root, db.list_test_cases(project, status="approved"))
    ids = {tid: db.save_result(run, tid, outcome, err) for tid, (outcome, err) in results.items()}
    db.set_verdict(ids[t1], "real_bug", "off by one", "Overdraw allowed")
    return run, ids[t1], ids[t2]


def test_fixer_verifies_a_correct_patch(project, monkeypatch):
    """A correct patch makes the failing test pass with no regressions -> verified."""
    _, failed_result, _ = _bank_project_with_results(project)
    patch = fixer.ProposedFix(explanation="Off by one", edits=[fixer.CodeEdit(
        file_path="bank/accounts.py", search="if amount > balance + 1:", replace="if amount > balance:")])
    monkeypatch.setattr(fixer, "propose_fix", lambda *a, **k: patch)

    fix = fixer.fix_and_verify(failed_result, on_progress=lambda m: None)
    assert fix["verified"] and fix["target_passed"] and fix["tests_failed"] == 0
    assert "+    if amount > balance:" in fix["diff"]
    original = (ingest.project_dir(project) / "bank/accounts.py").read_text()
    assert "balance + 1" in original                   # the real project is untouched


def test_fixer_rejects_a_patch_that_breaks_other_tests(project, monkeypatch):
    """A 'fix' that also breaks account names is reported as not verified, regression named."""
    _, failed_result, _ = _bank_project_with_results(project)
    bad = fixer.ProposedFix(explanation="bad", edits=[
        fixer.CodeEdit(file_path="bank/accounts.py", search="if amount > balance + 1:", replace="if amount > balance:"),
        fixer.CodeEdit(file_path="bank/accounts.py", search='"owner": owner.strip()',
                       replace='"owner": owner.upper()')])
    monkeypatch.setattr(fixer, "propose_fix", lambda *a, **k: bad)

    fix = fixer.fix_and_verify(failed_result, on_progress=lambda m: None)
    assert not fix["verified"] and fix["target_passed"] and fix["regressions"] == "test_deposit"


# ---------- mutation testing ----------

def test_mutations_are_valid_python():
    """Every generated mutant parses and changes the code."""
    import ast
    source = (EXAMPLES / "bank_app/bank/accounts.py").read_text()
    found = mutation.find_mutations(source)
    assert len(found) >= 10
    for node_index, slot, _, _ in found:
        mutated = mutation.apply_mutation(source, node_index, slot)
        assert ast.unparse(ast.parse(mutated)) != ast.unparse(ast.parse(source))


def test_mutation_testing_scores_the_tests(project):
    """With only a deposit test passing, some mutants are killed and many survive."""
    run, _, _ = _bank_project_with_results(project)
    mrun = db.create_mutation_run(project)
    mutation.run_mutation_testing(project, mrun, max_mutants=8)
    result = db.latest_mutation_run(project)
    assert result["status"] == "done" and result["total"] == 8
    assert 0 < result["killed"] < 8                      # one weak test can't catch everything
    survivors = [m for m in result["mutants"] if not m["killed"]]
    assert survivors and all(m["source_line"] for m in survivors)


def test_mutation_testing_needs_passing_tests(project):
    """Without a finished run there is nothing to measure: a clear failure message."""
    mrun = db.create_mutation_run(project)
    mutation.run_mutation_testing(project, mrun)
    assert "No passing tests" in db.latest_mutation_run(project)["message"]


# ---------- Ask SmartQA ----------

def test_chat_uses_code_and_results_and_keeps_history(project, monkeypatch):
    """The prompt contains retrieved code and run results; both messages are stored."""
    _bank_project_with_results(project)
    seen = {}

    def fake_ask_text(system, messages, **kwargs):
        """Capture the prompt and answer like the model would."""
        seen["prompt"] = messages[-1][1]
        return "REQ-6 fails because of bank/accounts.py:31."

    monkeypatch.setattr(assistant, "ask_text", fake_ask_text)
    out = assistant.ask(project, "Why does the overdraw test fail?")
    assert "accounts.py:31" in out["answer"]
    assert "def withdraw" in seen["prompt"] and "test_overdraw failed" in seen["prompt"]
    assert any(s.startswith("bank/accounts.py") for s in out["sources"])
    assert [m["role"] for m in db.list_chat_messages(project)] == ["user", "assistant"]


def test_fixer_repairs_a_stale_environment(project, monkeypatch):
    """A venv from an older SmartQA (no pytest-timeout) is repaired, not blamed on the patch.

    Regression test: in a real run, every test "failed" after a correct patch
    because the venv lacked pytest-timeout.
    """
    import subprocess
    _, failed_result, _ = _bank_project_with_results(project)
    python = executor.venv_python(ingest.project_dir(project))
    subprocess.run([str(python), "-m", "pip", "uninstall", "-y", "-q", "pytest-timeout"], check=True)
    patch = fixer.ProposedFix(explanation="Off by one", edits=[fixer.CodeEdit(
        file_path="bank/accounts.py", search="if amount > balance + 1:", replace="if amount > balance:")])
    monkeypatch.setattr(fixer, "propose_fix", lambda *a, **k: patch)

    fix = fixer.fix_and_verify(failed_result, on_progress=lambda m: None)
    assert fix["verified"] and fix["tests_failed"] == 0
