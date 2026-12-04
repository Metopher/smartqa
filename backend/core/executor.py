"""Runs generated tests against the target project, isolated from SmartQA.

The target gets its own virtual environment (workspace/project_<id>/.smartqa_venv)
so its packages never mix with ours. Every command runs in a subprocess with a
timeout and a minimal environment, so untrusted target code cannot see our
GROQ_API_KEY or DATABASE_URL.

WORKFLOW: step 1 builds the venv (prepare_env), step 3 validates tests
(collect_check), step 5 runs them (run_tests). The AI Lab's fixer and mutation
tester run tests in a copy of the project (copy_project) with the same venv.
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

VENV_NAME = ".smartqa_venv"
TESTS_DIR = "smartqa_tests"      # generated test files are written here
INSTALL_TIMEOUT = 600            # seconds for pip installs
TEST_TIMEOUT = 300               # seconds for one whole pytest run
PER_TEST_TIMEOUT = 30            # seconds for one single test (pytest-timeout)
MAX_ERROR_CHARS = 4000           # long tracebacks are cut to this size

# Flags used for every pytest call:
#   no:cacheprovider  don't write a .pytest_cache into the target project
#   -o addopts=       ignore the target's own pytest options (e.g. --cov needs a
#                     plugin we never installed, and would break every run)
#   --rootdir=.       always treat the project root as pytest's root
PYTEST_FLAGS = ["-p", "no:cacheprovider", "-o", "addopts=", "--rootdir=."]


def venv_python(project_root):
    """Return the absolute path of the target venv's python executable."""
    return Path(project_root).resolve() / VENV_NAME / "bin" / "python"


RUNNER_MODULES = "import pytest, pytest_jsonreport, pytest_timeout"


def ensure_env(project_root):
    """Make sure the target venv exists and has SmartQA's test runners; repair it if not.

    A venv made by an older SmartQA version may lack a runner (e.g. pytest-timeout),
    which would make every test "fail" for a reason that has nothing to do with
    the code. Returns (ok, log) like prepare_env.
    """
    python = venv_python(project_root)
    if python.exists():
        ok, _ = _run([str(python), "-c", RUNNER_MODULES], project_root, 60)
        if ok:
            return True, "environment ready"
    return prepare_env(project_root)


def _import_roots(project_root):
    """Folders put on sys.path: the project root, plus src/ for "src layout" packages."""
    roots = [str(project_root)]
    if (Path(project_root) / "src").is_dir():
        roots.append(str(Path(project_root) / "src"))
    return roots


def _safe_env(project_root):
    """Build a minimal environment for target code: no secrets, project on sys.path."""
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", "/tmp"),
        "PYTHONPATH": os.pathsep.join(_import_roots(project_root)),
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _run(cmd, project_root, timeout):
    """Run a command in the project folder; return (ok, combined output).

    The command gets its own process group, so on timeout we kill it AND
    anything it started (e.g. a server a test forgot to stop).
    """
    proc = subprocess.Popen(
        cmd, cwd=project_root, env=_safe_env(project_root),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        start_new_session=True,
    )
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return False, f"Timed out after {timeout}s: {' '.join(map(str, cmd))}"
    return proc.returncode == 0, out[-MAX_ERROR_CHARS:]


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
    steps = [pip + ["pytest", "pytest-json-report", "pytest-timeout"]]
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
             *PYTEST_FLAGS, str(path.relative_to(project_root))],
            project_root, TEST_TIMEOUT,
        )
        # Exactly "no tests collected in ..." (exit code 5) means the file imported
        # fine but has no test_ functions; "no tests collected, 1 error" is an
        # import error, whose own message is more useful to the LLM.
        if "no tests collected in" in out:
            return False, "pytest found no test functions (names must start with test_)"
        return ok, "" if ok else out
    finally:
        path.unlink(missing_ok=True)


def copy_project(project_root, dest):
    """Copy a project's code (not its venv, tests or git data) to `dest`.

    Used to try changes (a proposed fix, a mutant) without touching the original.
    """
    import shutil
    ignore = shutil.ignore_patterns(VENV_NAME, TESTS_DIR, ".git", "__pycache__", ".pytest_cache")
    shutil.copytree(project_root, dest, ignore=ignore)
    return Path(dest)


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


def run_tests(project_root, test_cases, python=None, per_test_timeout=None):
    """Run the given test cases and return {test_case_id: (outcome, error_message)}.

    `test_cases` is a list of dicts with at least "id" and "code".
    A test whose file cannot even be imported is reported as 'error'.
    `python` lets a copy of the project (auto-fix, mutation testing) reuse the
    original project's venv; `per_test_timeout` overrides PER_TEST_TIMEOUT.
    If pytest itself dies (a test calls os._exit, or the whole run times out)
    no report is written; each test is then re-run on its own, so one bad
    test cannot take the others down with it.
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

    python = python or venv_python(root)
    timeout = per_test_timeout or PER_TEST_TIMEOUT
    results = _run_pytest(root, files, [TESTS_DIR], python, timeout)
    if results is None and len(files) > 1:
        results = {}
        for name, tc_id in files.items():               # fallback: one at a time
            one = _run_pytest(root, {name: tc_id}, [f"{TESTS_DIR}/{name}"], python, timeout)
            results.update(one or {tc_id: ("error", _CRASH_MESSAGE)})
    return results or {tc_id: ("error", _CRASH_MESSAGE) for tc_id in files.values()}


_CRASH_MESSAGE = ("pytest stopped before writing its report: the test crashed the "
                  "Python process (e.g. os._exit, segfault) or the run timed out.")


def _run_pytest(root, files, targets, python, per_test_timeout):
    """Run pytest on `targets` and map its JSON report back to test case ids.

    `files` maps test file names to test case ids. Returns
    {test_case_id: (outcome, error)}, or None if pytest wrote no report.
    """
    report_path = root / TESTS_DIR / "report.json"
    report_path.unlink(missing_ok=True)
    _run(
        [str(python), "-m", "pytest", *targets, "-q", *PYTEST_FLAGS,
         "--continue-on-collection-errors", f"--timeout={per_test_timeout}",
         "--json-report", f"--json-report-file={report_path.relative_to(root)}"],
        root, TEST_TIMEOUT,
    )
    if not report_path.exists():
        return None
    report = json.loads(report_path.read_text())

    results = {}
    # A file that fails to import shows up as a failed "collector".
    for collector in report.get("collectors", []):
        name = Path(collector.get("nodeid", "")).name
        if collector.get("outcome") == "failed" and name in files:
            results[files[name]] = ("error", (collector.get("longrepr") or "")[-MAX_ERROR_CHARS:])

    # One test case may hold several test functions: the worst outcome wins.
    rank = {"passed": 0, "skipped": 1, "failed": 2, "error": 3}
    for test in report.get("tests", []):
        name = Path(test["nodeid"].split("::")[0]).name
        if name not in files:
            continue
        tc_id = files[name]
        outcome = _map_outcome(test["outcome"])
        error = _error_text(test) if outcome in ("failed", "error") else None
        if tc_id not in results or rank[outcome] > rank[results[tc_id][0]]:
            results[tc_id] = (outcome, error)

    # A file with no test functions at all is an error too.
    for tc_id in files.values():
        results.setdefault(tc_id, ("error", "pytest found no test in this file"))
    return results
