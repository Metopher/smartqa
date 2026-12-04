"""Coverage agent: builds the traceability matrix (requirement -> tests -> status).

This step needs no LLM: once results and verdicts exist, the matrix is plain
bookkeeping, and doing it in code keeps it exact.

Requirement status, from best to worst:
    passing    every test of the requirement passed
    failing    at least one test failed (see the triage verdicts)
    untested   no test was written or approved for it
    ambiguous  the analyst flagged it as not testable as written

WORKFLOW: step 7 (coverage), the last step. Also used by the API to
build the results page and the downloadable reports.
"""

import csv
import io

from core import db


def build_matrix(project_id, run_id):
    """Return one dict per requirement with its tests, their outcomes and a status."""
    results_by_test = {r["test_case_id"]: r for r in db.list_results(run_id)}
    fixes = db.latest_fixes(run_id)
    tests_by_req = {}
    for t in db.list_test_cases(project_id, status="approved"):
        tests_by_req.setdefault(t["requirement_id"], []).append(t)

    matrix = []
    for req in db.list_requirements(project_id):
        tests = []
        for t in tests_by_req.get(req["id"], []):
            res = results_by_test.get(t["id"], {})
            tests.append({
                "test_case_id": t["id"],
                "result_id": res.get("id"),
                "name": t["name"],
                "description": t["description"],
                "code": t["code"],
                "outcome": res.get("outcome", "not_run"),
                "error_message": res.get("error_message"),
                "verdict": res.get("verdict"),
                "explanation": res.get("explanation"),
                "bug_report": res.get("bug_report"),
                "fix": fixes.get(res.get("id")),
            })
        matrix.append({
            "requirement_id": req["id"],
            "change_status": req["change_status"],
            "source_text": req["source_text"],
            "req_code": req["req_code"],
            "description": req["description"],
            "is_ambiguous": req["is_ambiguous"],
            "notes": req["notes"],
            "status": _requirement_status(req, tests),
            "tests": tests,
        })
    return matrix


def _requirement_status(req, tests):
    """Pick one status word for a requirement from its tests' outcomes."""
    if req["is_ambiguous"]:
        return "ambiguous"
    if not tests or all(t["outcome"] == "not_run" for t in tests):
        return "untested"
    if any(t["outcome"] in ("failed", "error") for t in tests):
        return "failing"
    return "passing"


def summarize(matrix):
    """Count requirements per status and list the ones with no passing test (the gaps)."""
    counts = {"passing": 0, "failing": 0, "untested": 0, "ambiguous": 0}
    for row in matrix:
        counts[row["status"]] += 1
    gaps = [row["req_code"] for row in matrix if row["status"] != "passing"]
    real_bugs = sum(1 for row in matrix for t in row["tests"] if t["verdict"] == "real_bug")
    return {"counts": counts, "gaps": gaps, "real_bugs": real_bugs, "total": len(matrix)}


def to_csv(matrix):
    """Render the matrix as CSV text: one row per test (or per requirement with none)."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["requirement", "description", "status", "test", "outcome", "verdict", "explanation"])
    for row in matrix:
        base = [row["req_code"], row["description"], row["status"]]
        if not row["tests"]:
            writer.writerow(base + ["", "", "", row["notes"] or ""])
        for t in row["tests"]:
            writer.writerow(base + [t["name"], t["outcome"], t["verdict"] or "", t["explanation"] or ""])
    return out.getvalue()


def to_markdown(project, run, matrix):
    """Render a full human-readable report: summary, matrix table and bug reports."""
    summary = summarize(matrix)
    c = summary["counts"]
    lines = [
        f"# SmartQA report: {project['name']}",
        "",
        f"Run {run['id']} · {run['status']} · started {run['started_at']:%Y-%m-%d %H:%M}",
        "",
        f"**{c['passing']}/{summary['total']} requirements passing** · "
        f"{c['failing']} failing · {c['untested']} untested · {c['ambiguous']} ambiguous · "
        f"{summary['real_bugs']} real bug(s)",
        "",
        "## Traceability matrix",
        "",
        "| Requirement | Status | Tests | Verdicts |",
        "|---|---|---|---|",
    ]
    for row in matrix:
        tests = ", ".join(f"{t['name']} ({t['outcome']})" for t in row["tests"]) or "—"
        verdicts = ", ".join(sorted({t["verdict"] for t in row["tests"] if t["verdict"]})) or "—"
        desc = row["description"].replace("|", "\\|")
        lines.append(f"| **{row['req_code']}** {desc} | {row['status']} | {tests} | {verdicts} |")

    if summary["gaps"]:
        lines += ["", "## Coverage gaps", ""]
        for row in matrix:
            if row["status"] != "passing":
                reason = row["notes"] if row["is_ambiguous"] else row["status"]
                lines.append(f"- **{row['req_code']}**: {reason}")

    bugs = [(row, t) for row in matrix for t in row["tests"] if t["verdict"] == "real_bug"]
    if bugs:
        lines += ["", "## Bug reports"]
        for row, t in bugs:
            lines += ["", f"### {row['req_code']} · {t['name']}", "", t["bug_report"] or t["explanation"] or ""]
    return "\n".join(lines) + "\n"
