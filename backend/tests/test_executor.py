"""Tests for running generated tests in isolation (pipeline step 5)."""

from core import executor


def test_outcomes_are_mapped_correctly(bank_root, monkeypatch):
    """Pass, fail, skip, import error, fixture error, multi-test files, hangs."""
    monkeypatch.setattr(executor, "PER_TEST_TIMEOUT", 5)
    tests = [
        {"id": 1, "code": "def test_ok():\n    assert 1 + 1 == 2\n"},
        {"id": 2, "code": "import time\ndef test_hangs():\n    time.sleep(600)\n"},
        {"id": 3, "code": "import pytest\ndef test_skip():\n    pytest.skip('x')\n"},
        {"id": 4, "code": "def test_a():\n    assert True\ndef test_b():\n    assert False\n"},
        {"id": 5, "code": "from bank.nope import x\ndef test_x():\n    pass\n"},
        {"id": 6, "code": "import pytest\n@pytest.fixture\ndef f():\n    raise RuntimeError\ndef test_f(f):\n    pass\n"},
    ]
    results = executor.run_tests(bank_root, tests)
    outcomes = {k: v[0] for k, v in results.items()}
    assert outcomes == {1: "passed", 2: "failed", 3: "skipped", 4: "failed", 5: "error", 6: "error"}
    assert "Timeout" in results[2][1]
    assert "ModuleNotFoundError" in results[5][1]


def test_secrets_are_not_visible_to_target_code(bank_root):
    """Generated tests run without SmartQA's GROQ_API_KEY and DATABASE_URL."""
    code = ("import os\ndef test_env():\n"
            "    assert 'GROQ_API_KEY' not in os.environ\n"
            "    assert 'DATABASE_URL' not in os.environ\n")
    assert executor.run_tests(bank_root, [{"id": 1, "code": code}])[1][0] == "passed"


def test_a_crashing_test_does_not_take_others_down(bank_root):
    """If one test kills pytest, the others are re-run alone and keep their result."""
    tests = [
        {"id": 1, "code": "import os\ndef test_die():\n    os._exit(3)\n"},
        {"id": 2, "code": "def test_fine():\n    assert True\n"},
    ]
    results = executor.run_tests(bank_root, tests)
    assert results[1][0] == "error" and "crashed" in results[1][1]
    assert results[2] == ("passed", None)


def test_target_pytest_options_are_ignored(bank_root):
    """A target pytest.ini with --cov (plugin not installed) must not break collection."""
    ini = bank_root / "pytest.ini"
    ini.write_text("[pytest]\naddopts = --cov=bank --strict-markers\n")
    try:
        ok, error = executor.collect_check(bank_root, "def test_x():\n    assert True\n")
        assert ok, error
    finally:
        ini.unlink()


def test_collect_check_reports_bad_tests(bank_root):
    """Collection catches wrong imports and files without test functions."""
    ok, error = executor.collect_check(bank_root, "from bank.nope import x\ndef test_x():\n    pass\n")
    assert not ok and "ModuleNotFoundError" in error
    ok, error = executor.collect_check(bank_root, "def helper():\n    pass\n")
    assert not ok and "no test functions" in error
