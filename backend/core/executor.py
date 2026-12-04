"""Runs generated tests against the target project, isolated from SmartQA.

The target gets its own virtual environment (workspace/project_<id>/.smartqa_venv)
so its packages never mix with ours. Every command runs in a subprocess with a
timeout and a minimal environment, so untrusted target code cannot see our
GROQ_API_KEY or DATABASE_URL.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

VENV_NAME = ".smartqa_venv"
TESTS_DIR = "smartqa_tests"      # generated test files are written here
INSTALL_TIMEOUT = 600            # seconds for pip installs
TEST_TIMEOUT = 300               # seconds for one pytest run
MAX_ERROR_CHARS = 4000           # long tracebacks are cut to this size


def venv_python(project_root):
    """Return the path of the target venv's python executable."""
    return Path(project_root) / VENV_NAME / "bin" / "python"


def _safe_env(project_root):
    """Build a minimal environment for target code: no secrets, project on sys.path."""
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", "/tmp"),
        "PYTHONPATH": str(project_root),
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _run(cmd, project_root, timeout):
    """Run a command in the project folder; return (ok, combined output)."""
    try:
        proc = subprocess.run(
            cmd, cwd=project_root, env=_safe_env(project_root),
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, f"Timed out after {timeout}s: {' '.join(map(str, cmd))}"
    return proc.returncode == 0, (proc.stdout + proc.stderr)[-MAX_ERROR_CHARS:]


def prepare_env(project_root):
    """Create the target's venv and install its requirements plus pytest.

    Returns (ok, log). Safe to call again: an existing venv is reused.
    """
    root = Path(project_root)
    log = []
    python = venv_python(root)

    if not python.exists():
        ok, out = _run([sys.executable, "-m", "venv", VENV_NAME], root, INSTALL_TIMEOUT)
        log.append(out)
        if not ok:
            return False, "\n".join(log)

    pip = [str(python), "-m", "pip", "install", "-q", "--disable-pip-version-check"]
    steps = [pip + ["pytest", "pytest-json-report"]]
    if (root / "requirements.txt").exists():
        steps.append(pip + ["-r", "requirements.txt"])
    if (root / "pyproject.toml").exists() or (root / "setup.py").exists():
        steps.append(pip + ["-e", "."])

    all_ok = True
    for cmd in steps:
        ok, out = _run(cmd, root, INSTALL_TIMEOUT)
        log.append(f"$ {' '.join(cmd[3:])}\n{out}".strip())
        all_ok = all_ok and ok
    return all_ok, "\n".join(log)


def collect_check(project_root, code):
    """Check that pytest can import and find the tests in `code`, without running them.

    Returns (ok, error_text). This catches bad imports and wrong module paths
    that ast.parse alone cannot see.
    """
    tests_dir = Path(project_root) / TESTS_DIR
    tests_dir.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", suffix=".py", prefix="test_check_", dir=tests_dir, delete=False
    ) as f:
        f.write(code)
        path = Path(f.name)
    try:
        ok, out = _run(
            [str(venv_python(project_root)), "-m", "pytest", "--collect-only", "-q",
             "-p", "no:cacheprovider", str(path.relative_to(project_root))],
            project_root, TEST_TIMEOUT,
        )
        if ok and "no tests collected" in out:
            return False, "pytest found no test functions (names must start with test_)"
        return ok, "" if ok else out
    finally:
        path.unlink(missing_ok=True)


def _test_file_name(test_case_id):
    """Each test case gets its own file, so a pytest node id maps back to one test."""
    return f"test_tc_{test_case_id}.py"


def _error_text(test):
    """Pull the most useful error text out of one pytest-json-report test entry."""
    for stage in ("setup", "call", "teardown"):
        info = test.get(stage) or {}
        if info.get("outcome") in ("failed", "error") or info.get("longrepr"):
            text = info.get("longrepr") or info.get("crash", {}).get("message", "")
            if text:
                return text[-MAX_ERROR_CHARS:]
    return None


def _map_outcome(outcome):
    """Map pytest's outcomes onto the four the database allows."""
    return {"xfailed": "skipped", "xpassed": "passed"}.get(outcome, outcome)


def run_tests(project_root, test_cases):
    """Run the given test cases and return {test_case_id: (outcome, error_message)}.

    `test_cases` is a list of dicts with at least "id" and "code".
    A test whose file cannot even be imported is reported as 'error'.
    """
    root = Path(project_root)
    tests_dir = root / TESTS_DIR
    tests_dir.mkdir(exist_ok=True)
    for old in tests_dir.glob("test_tc_*.py"):
        old.unlink()                                   # start from a clean folder

    files = {}
    for tc in test_cases:
        name = _test_file_name(tc["id"])
        (tests_dir / name).write_text(tc["code"], encoding="utf-8")
        files[name] = tc["id"]

    report_path = tests_dir / "report.json"
    report_path.unlink(missing_ok=True)
    _, output = _run(
        [str(venv_python(root)), "-m", "pytest", TESTS_DIR, "-q",
         "-p", "no:cacheprovider", "--continue-on-collection-errors", "--json-report",
         f"--json-report-file={report_path.relative_to(root)}"],
        root, TEST_TIMEOUT,
    )

    # Default: every test errored (used if pytest crashed or timed out).
    results = {tc_id: ("error", output) for tc_id in files.values()}
    if not report_path.exists():
        return results
    report = json.loads(report_path.read_text())

    # A file that fails to import shows up as a failed "collector".
    for collector in report.get("collectors", []):
        name = Path(collector.get("nodeid", "")).name
        if collector.get("outcome") == "failed" and name in files:
            results[files[name]] = ("error", (collector.get("longrepr") or "")[-MAX_ERROR_CHARS:])

    # One test case may hold several test functions: the worst outcome wins.
    rank = {"passed": 0, "skipped": 1, "failed": 2, "error": 3}
    seen = set()
    for test in report.get("tests", []):
        name = Path(test["nodeid"].split("::")[0]).name
        if name not in files:
            continue
        tc_id = files[name]
        outcome = _map_outcome(test["outcome"])
        error = _error_text(test) if outcome in ("failed", "error") else None
        if tc_id not in seen or rank[outcome] > rank[results[tc_id][0]]:
            results[tc_id] = (outcome, error)
        seen.add(tc_id)
    return results
