"""Mutation testing (AI Lab): measures how good the generated tests really are.

A "mutant" is a copy of the code with one small planted bug, e.g. `>` turned
into `>=`, `+` into `-`, `and` into `or`, or a return value replaced by None.
We run the tests that currently pass against each mutant:

    killed    at least one test now fails  -> the tests noticed the bug (good)
    survived  every test still passes      -> behaviour no test checks (a gap)

mutation score = killed / total. Passing tests alone say little (a test with
no asserts always passes); the score shows whether they would catch real bugs.
No LLM is involved: it is an objective check of the AI-written tests.

WORKFLOW: AI Lab, after a run. Input: the code and the run's passing tests.
Output: a mutation_runs row and one mutants row per planted bug.
"""

import ast
import random
import tempfile
from pathlib import Path

from core import db, executor
from core.ingest import list_python_files, project_dir

MAX_MUTANTS = 25          # keeps a session to about a minute on small projects
MUTANT_TEST_TIMEOUT = 10  # a mutant may cause an infinite loop; give up quickly

# Operator swaps: each maps an AST operator class to the one it is replaced with.
COMPARE_SWAPS = {ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Lt: ast.LtE, ast.LtE: ast.Lt,
                 ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.In: ast.NotIn, ast.NotIn: ast.In,
                 ast.Is: ast.IsNot, ast.IsNot: ast.Is}
BINOP_SWAPS = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div, ast.Div: ast.Mult,
               ast.FloorDiv: ast.Mult, ast.Mod: ast.Mult}
BOOL_SWAPS = {ast.And: ast.Or, ast.Or: ast.And}
SYMBOLS = {ast.Gt: ">", ast.GtE: ">=", ast.Lt: "<", ast.LtE: "<=", ast.Eq: "==", ast.NotEq: "!=",
           ast.In: "in", ast.NotIn: "not in", ast.Is: "is", ast.IsNot: "is not",
           ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.FloorDiv: "//",
           ast.Mod: "%", ast.And: "and", ast.Or: "or"}


def _docstring_ids(tree):
    """Return ids of string constants that are docstrings (never worth mutating)."""
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def find_mutations(source):
    """List every possible mutant of a file as (node_index, slot, line, description).

    node_index is the node's position in ast.walk order, which is the same every
    time the same source is parsed, so apply_mutation can find it again.
    """
    tree = ast.parse(source)
    skip = _docstring_ids(tree)
    found = []
    for i, node in enumerate(ast.walk(tree)):
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Compare):
            for slot, op in enumerate(node.ops):
                if type(op) in COMPARE_SWAPS:
                    new = COMPARE_SWAPS[type(op)]
                    found.append((i, slot, line, f"`{SYMBOLS[type(op)]}` changed to `{SYMBOLS[new]}`"))
        elif isinstance(node, ast.BinOp) and type(node.op) in BINOP_SWAPS:
            new = BINOP_SWAPS[type(node.op)]
            found.append((i, 0, line, f"`{SYMBOLS[type(node.op)]}` changed to `{SYMBOLS[new]}`"))
        elif isinstance(node, ast.BoolOp) and type(node.op) in BOOL_SWAPS:
            new = BOOL_SWAPS[type(node.op)]
            found.append((i, 0, line, f"`{SYMBOLS[type(node.op)]}` changed to `{SYMBOLS[new]}`"))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            found.append((i, 0, line, "`not` removed"))
        elif isinstance(node, ast.Constant) and id(node) not in skip:
            if isinstance(node.value, bool):
                found.append((i, 0, line, f"`{node.value}` changed to `{not node.value}`"))
            elif isinstance(node.value, int):
                found.append((i, 0, line, f"`{node.value}` changed to `{node.value + 1}`"))
        elif isinstance(node, ast.Return) and node.value is not None and not (
                isinstance(node.value, ast.Constant) and node.value.value is None):
            found.append((i, 0, line, "return value replaced by `None`"))
    return found


class _Mutator:
    """Applies one mutation to the node at a given ast.walk position."""

    def __init__(self, target, slot):
        """Remember which node (by walk index) and which operator slot to change."""
        self.target, self.slot = target, slot

    def mutate(self, tree):
        """Change the target node in place and return the tree."""
        node = list(ast.walk(tree))[self.target]
        if isinstance(node, ast.Compare):
            node.ops[self.slot] = COMPARE_SWAPS[type(node.ops[self.slot])]()
        elif isinstance(node, ast.BinOp):
            node.op = BINOP_SWAPS[type(node.op)]()
        elif isinstance(node, ast.BoolOp):
            node.op = BOOL_SWAPS[type(node.op)]()
        elif isinstance(node, ast.Constant):
            node.value = (not node.value) if isinstance(node.value, bool) else node.value + 1
        elif isinstance(node, ast.Return):
            node.value = ast.Constant(value=None)
        return tree


def apply_mutation(source, node_index, slot):
    """Return the source code with one mutation applied."""
    tree = ast.parse(source)
    if isinstance(list(ast.walk(tree))[node_index], ast.UnaryOp):
        # `not x` -> `x`: replace the UnaryOp with its operand in its parent.
        target = list(ast.walk(tree))[node_index]
        for parent in ast.walk(tree):
            for field, value in ast.iter_fields(parent):
                if value is target:
                    setattr(parent, field, target.operand)
                elif isinstance(value, list) and target in value:
                    value[value.index(target)] = target.operand
        return ast.unparse(tree)
    return ast.unparse(_Mutator(node_index, slot).mutate(tree))


def _product_files(root):
    """Python files of the product itself: no tests, conftest or setup scripts."""
    files = []
    for rel in list_python_files(root):
        name, parts = rel.name, {p.lower() for p in rel.parts[:-1]}
        if name.startswith("test_") or name.endswith("_test.py") or name in ("conftest.py", "setup.py"):
            continue
        if parts & {"tests", "test", "docs", "examples"}:
            continue
        files.append(rel)
    return files


def run_mutation_testing(project_id, mutation_run_id, max_mutants=MAX_MUTANTS):
    """Plant mutants one at a time in a copy of the project and record which are caught."""
    root = project_dir(project_id)
    run = db.latest_run(project_id)
    passing_ids = {r["test_case_id"] for r in db.list_results(run["id"]) if r["outcome"] == "passed"} if run else set()
    tests = [t for t in db.list_test_cases(project_id, status="approved") if t["id"] in passing_ids]
    if not tests:
        db.update_mutation_run(mutation_run_id, status="failed",
                               message="No passing tests yet: finish a run first.")
        return
    ok, log = executor.ensure_env(root)
    if not ok:
        db.update_mutation_run(mutation_run_id, status="failed",
                               message=f"Test environment could not be prepared: {log[-300:]}")
        return
    # Keep only tests that pass right now on the unmodified code: a test that
    # already fails cannot tell us whether it "caught" a mutant.
    baseline = executor.run_tests(root, tests)
    tests = [t for t in tests if baseline.get(t["id"], ("error",))[0] == "passed"]
    if not tests:
        db.update_mutation_run(mutation_run_id, status="failed",
                               message="No test passes on the unmodified code right now.")
        return

    candidates = []
    for rel in _product_files(root):
        source = (root / rel).read_text(encoding="utf-8", errors="replace")
        try:
            candidates += [(rel, source, *m) for m in find_mutations(source)]
        except SyntaxError:
            continue
    if len(candidates) > max_mutants:   # fixed seed: the same project gives the same sample
        candidates = sorted(random.Random(42).sample(candidates, max_mutants), key=lambda c: (str(c[0]), c[4]))
    db.update_mutation_run(mutation_run_id, total=len(candidates), killed=0,
                           message=f"0/{len(candidates)} mutants tested")

    python = executor.venv_python(root)
    names = {t["id"]: t["name"] for t in tests}
    killed = 0
    with tempfile.TemporaryDirectory() as tmp:
        copy = executor.copy_project(root, Path(tmp) / "project")
        for done, (rel, source, node_index, slot, line, description) in enumerate(candidates, 1):
            target = copy / rel
            target.write_text(apply_mutation(source, node_index, slot), encoding="utf-8")
            results = executor.run_tests(copy, tests, python=python, per_test_timeout=MUTANT_TEST_TIMEOUT)
            target.write_text(source, encoding="utf-8")            # undo before the next one

            catchers = [names[tid] for tid, (outcome, _) in results.items() if outcome != "passed"]
            killed += bool(catchers)
            lines = source.splitlines()
            source_line = lines[line - 1].strip() if 0 < line <= len(lines) else ""
            db.add_mutant(mutation_run_id, str(rel), line, description, source_line,
                          bool(catchers), ", ".join(catchers) or None)
            db.update_mutation_run(mutation_run_id, killed=killed,
                                   message=f"{done}/{len(candidates)} mutants tested")

    db.update_mutation_run(mutation_run_id, status="done", killed=killed,
                           message=f"{killed}/{len(candidates)} mutants killed")
