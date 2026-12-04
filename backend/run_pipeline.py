"""Run the whole SmartQA pipeline from the terminal, no UI needed.

Examples (from the backend/ folder, venv active):
    python run_pipeline.py --zip ../examples/bank_app.zip --spec ../examples/bank_app/spec.md
    python run_pipeline.py --github https://github.com/user/repo --spec spec.md --review

Without --review every generated test is approved automatically.
With no arguments at all (e.g. VS Code's Run button) it runs the bank demo
in examples/ and writes the report next to this file.

WORKFLOW: same steps as the browser flow, but the review (step 4) is done
in the terminal or skipped (everything approved).
"""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXAMPLES = HERE.parent / "examples"
sys.path.insert(0, str(HERE))      # so `core` imports even when run from another folder

from core import db, graph, ingest  # noqa: E402
from core.agents import coverage  # noqa: E402


def parse_args():
    """Read the command-line options."""
    p = argparse.ArgumentParser(description="Generate, run and triage tests for a codebase.")
    source = p.add_mutually_exclusive_group()
    source.add_argument("--github", help="GitHub URL of the project to test")
    source.add_argument("--zip", help="path to a .zip of the project to test")
    p.add_argument("--spec", help="path to the requirements file (text/markdown)")
    p.add_argument("--name", help="project name (default: taken from the source)")
    p.add_argument("--review", action="store_true", help="approve/reject each test in the terminal")
    p.add_argument("--out", default=str(HERE / "smartqa_report.md"), help="where to write the markdown report")
    args = p.parse_args()
    if not (args.github or args.zip):           # no source given: use the bank demo
        args.zip = str(EXAMPLES / "bank_app.zip")
        args.spec = args.spec or str(EXAMPLES / "bank_app" / "spec.md")
        print(f"No --zip/--github given: running the bank demo ({args.zip})")
    if not args.spec:
        p.error("--spec is required when you give --zip or --github")
    return args


def review_in_terminal(project_id):
    """Show each pending test and ask y/n; everything else is approved automatically."""
    for t in db.list_test_cases(project_id, status="pending"):
        print(f"\n--- {t['req_code']} · {t['name']}: {t['description']}\n{t['code']}")
        answer = input("Approve? [Y/n] ").strip().lower()
        db.update_test_case(t["id"], status="rejected" if answer == "n" else "approved")


def main():
    """Create the project, run until review, approve tests, resume, and write the report."""
    args = parse_args()
    source = args.github or args.zip
    name = args.name or Path(source.rstrip("/")).stem
    project_id = db.create_project(name, source, Path(args.spec).read_text())

    if args.github:
        ingest.load_from_github(project_id, args.github)
    else:
        ingest.load_from_zip(project_id, args.zip)

    run_id = graph.start_run(project_id)
    graph.execute_run(project_id, run_id)

    if args.review:
        review_in_terminal(project_id)
    else:
        for t in db.list_test_cases(project_id, status="pending"):
            db.update_test_case(t["id"], status="approved")
    graph.resume_run(run_id)

    matrix = coverage.build_matrix(project_id, run_id)
    report = coverage.to_markdown(db.get_project(project_id), db.get_run(run_id), matrix)
    Path(args.out).write_text(report)
    print(f"\nReport written to {args.out} (project {project_id}, run {run_id})")


if __name__ == "__main__":
    main()
