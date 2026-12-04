"""End-to-end test of the LangGraph pipeline with a scripted fake LLM.

Covers: pause for review, resume after a simulated server restart, the
broken-test rewrite loop, real-bug verdicts, ambiguous requirements and the
coverage matrix. No Groq key or network calls needed.
"""

from core import db, graph, ingest
from core.agents import analyst, coverage, designer, triage
from tests.conftest import EXAMPLES

APP = "from bank.app import create_app\n"
GOOD = APP + "def test_create():\n    r = create_app().test_client().post('/accounts', json={'owner': 'A'})\n    assert r.status_code == 201\n"
WRONG_URL = GOOD.replace("test_create", "test_wrong_url").replace("'/accounts'", "'/account'")
OVERDRAW = APP + ("def test_overdraw():\n    c = create_app().test_client()\n"
                  "    c.post('/accounts', json={'owner': 'A'})\n"
                  "    c.post('/accounts/1/deposit', json={'amount': 10})\n"
                  "    assert c.post('/accounts/1/withdraw', json={'amount': 11}).status_code == 400\n")
BAD_IMPORT = "from bank.nothere import x\ndef test_bad():\n    pass\n"
FIXED_BAD = APP + "def test_bad():\n    assert create_app()\n"


def fake_llm(schema, system, user, **_tracking):
    """Return canned answers, chosen by which Pydantic schema is being asked for."""
    name = schema.__name__
    if name == "RequirementList":
        return schema(requirements=[
            analyst.Requirement(req_code="REQ-1", description="POST /accounts returns 201", is_ambiguous=False,
                                source_text="POST /accounts creates an account and returns 201."),
            analyst.Requirement(req_code="REQ-6", description="Overdraw is rejected with 400", is_ambiguous=False,
                                source_text="A withdrawal larger than the balance is rejected with 400."),
            analyst.Requirement(req_code="REQ-7", description="fast", is_ambiguous=True, notes="no threshold",
                                source_text="The system should be fast."),
        ])
    if name == "TestSuite":
        if "REQ-1" in user:
            return schema(tests=[designer.GeneratedTest(name="test_create", description="d", code=GOOD),
                                 designer.GeneratedTest(name="test_wrong_url", description="d", code=WRONG_URL)])
        return schema(tests=[designer.GeneratedTest(name="test_overdraw", description="d", code=OVERDRAW),
                             designer.GeneratedTest(name="test_bad", description="d", code=BAD_IMPORT)])
    if name == "FixedTest":
        return schema(code=FIXED_BAD)
    if name == "TriageVerdict":
        if "test_wrong_url" in user:
            return schema(verdict="broken_test", explanation="wrong URL",
                          fixed_code=WRONG_URL.replace("'/account'", "'/accounts'"))
        return schema(verdict="real_bug", explanation="off by one", bug_report="Overdraw allowed")
    raise AssertionError(f"unexpected schema {name}")


def test_full_pipeline_with_fake_llm(project, monkeypatch):
    """Run every step; check the pause, the resume, the verdicts and the matrix."""
    for module in (analyst, designer, triage):
        monkeypatch.setattr(module, "ask_structured", fake_llm)
    ingest.load_from_zip(project, EXAMPLES / "bank_app.zip")

    run_id = graph.start_run(project)
    graph.execute_run(project, run_id)
    assert db.get_run(run_id)["status"] == "paused"
    assert len(db.list_test_cases(project, status="pending")) == 4   # test_bad was repaired

    for t in db.list_test_cases(project):
        db.update_test_case(t["id"], status="approved")
    monkeypatch.setattr(graph, "_graph", None)    # simulate a restart: rebuild from Postgres
    graph.resume_run(run_id)
    assert db.get_run(run_id)["status"] == "done"

    matrix = {row["req_code"]: row for row in coverage.build_matrix(project, run_id)}
    assert matrix["REQ-1"]["status"] == "passing"             # wrong URL was rewritten
    assert matrix["REQ-6"]["status"] == "failing"
    assert [t["verdict"] for t in matrix["REQ-6"]["tests"] if t["verdict"]] == ["real_bug"]
    assert matrix["REQ-7"]["status"] == "ambiguous"
    summary = coverage.summarize(list(matrix.values()))
    assert summary["gaps"] == ["REQ-6", "REQ-7"] and summary["real_bugs"] == 1

    # A second run with the same spec is incremental: no new tests, no review pause.
    designed = []
    monkeypatch.setattr(designer, "design_tests_for", lambda *a, **k: designed.append(a) or 0)
    run2 = graph.start_run(project)
    graph.execute_run(project, run2)
    assert db.get_run(run2)["status"] == "done"          # went straight through
    assert designed == []                                # nothing regenerated
    assert {r["change_status"] for r in db.list_requirements(project)} == {"unchanged"}
