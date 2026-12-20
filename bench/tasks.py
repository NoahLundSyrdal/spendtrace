"""Tasks with a hidden outcome: rebuild the function bodies of an open-source library.

A task takes a library at a fixed commit, replaces every function body in the target files with
`raise NotImplementedError`, and gives the agent the package, the README and a sixth of the test
files. The score is the number of upstream tests passing with the agent's target files laid over the
intact library, as a share of the number passing for the intact library; tests
that already pass with empty bodies are left out of both.

The libraries are read from local git checkouts under $SPENDTRACE_BENCH_REPOS (see bench/README.md).
"""
from __future__ import annotations

import ast
import itertools
import os
import random
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPOS = Path(os.environ.get("SPENDTRACE_BENCH_REPOS", "/home/ubuntu/bench/commit0"))
STATE = Path(os.environ.get("SPENDTRACE_BENCH_STATE", "/home/ubuntu/st-runs"))
PYTHON = os.environ.get("SPENDTRACE_BENCH_PYTHON", str(STATE / "venv/bin/python"))
SEED = 20261220

# name: (intact revision, package directory, test directory, lines of target files to sample or None for all)
LIBS = {
    "cachetools": ("a0a7e2b7^", "src/cachetools", "tests", None),
    "tinydb": ("ed761a72^", "tinydb", "tests", None),
    "simpy": ("2549671^", "src/simpy", "tests", None),
    "sqlparse": ("8d73951d^", "sqlparse", "tests", (900, 1500)),
    "click": ("313921ba^", "src/click", "tests", (900, 1500)),
    "marshmallow": ("bd290d2b^", "src/marshmallow", "tests", (900, 1500)),
}


@dataclass
class Task:
    name: str
    source: Path  # what the agent starts from
    original: Path  # the intact library, never shown to the agent
    targets: list[str]
    tests: str
    goal: str
    reference_passed: int = 0
    skeleton_passed: int = 0  # tests passing before any work; the score counts only tests above this


class _Skeleton(ast.NodeTransformer):
    def visit_FunctionDef(self, node):
        if any(isinstance(d, ast.Name) and d.id == "overload" for d in node.decorator_list):
            return node
        doc = node.body[:1] if ast.get_docstring(node) is not None else []
        node.body = doc + [ast.Raise(exc=ast.Name(id="NotImplementedError", ctx=ast.Load()), cause=None)]
        return node

    visit_AsyncFunctionDef = visit_FunctionDef


def _functions(text: str) -> int:
    return sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in ast.walk(ast.parse(text)))


def _targets(original: Path, package: str, tests: str, lines: tuple[int, int] | None) -> list[str]:
    files = []
    for path in sorted((original / package).rglob("*.py")):
        rel = str(path.relative_to(original))
        if rel.startswith(tests + "/"):
            continue
        text = path.read_text()
        if _functions(text) >= (1 if lines is None else 3):
            files.append((rel, len(text.splitlines())))
    if lines is None:
        return [f for f, _ in files]
    groups = [g for n in range(2, 6) for g in itertools.combinations(files, n)
              if lines[0] <= sum(size for _, size in g) <= lines[1]]
    return [f for f, _ in random.Random(SEED).choice(groups)]


def sandbox(argv: list[str], cwd: Path, network: bool = False) -> list[str]:
    """Read-only file system except `cwd`; the home directory (references, other runs) and the system's
    Python packages are empty; no network."""
    box = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", "/var/tmp",
           "--unshare-pid", "--die-with-parent", "--tmpfs", str(Path.home()),
           "--tmpfs", "/usr/lib/python3/dist-packages", "--tmpfs", "/usr/local/lib"]
    if not network:
        box.append("--unshare-net")
    venv = str(Path(PYTHON).resolve().parent.parent) if "venv" in PYTHON else None
    if venv:
        box += ["--ro-bind", str(Path(PYTHON).parent.parent), str(Path(PYTHON).parent.parent)]
    cwd = str(Path(cwd).resolve())
    return box + ["--bind", cwd, cwd, "--chdir", cwd, "--"] + argv


def env() -> dict[str, str]:
    return {"PATH": f"{Path(PYTHON).parent}:/usr/bin:/bin", "HOME": str(Path.home()), "LANG": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": "src:."}


def run_tests(root: Path, tests: str, timeout: int = 600) -> dict:
    cmd = [PYTHON, "-m", "pytest", tests, "-q", "-p", "no:cacheprovider", "--timeout", "5",
           "--continue-on-collection-errors", "-o", "addopts=", "-o", "filterwarnings="]
    try:
        p = subprocess.run(sandbox(cmd, root), cwd=root, capture_output=True, text=True, errors="replace",
                           timeout=timeout, env=env(), start_new_session=True)
    except subprocess.TimeoutExpired:
        return {"passed": 0, "summary": "timed out"}
    if p.stderr.startswith("bwrap:") or "No module named pytest" in p.stderr:
        raise RuntimeError(f"pytest could not run: {p.stderr[-300:]}")
    tail = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ""
    m = re.search(r"(\d+) passed", tail)
    return {"passed": int(m.group(1)) if m else 0, "summary": tail[:200] or (p.stdout + p.stderr)[-200:]}


def evaluate(task: Task, files: dict[str, str], scratch: Path) -> dict:
    """Score target file contents: the intact library with only those files replaced."""
    shutil.rmtree(scratch, ignore_errors=True)
    shutil.copytree(task.original, scratch)
    for rel in task.targets:
        if rel in files:
            (scratch / rel).write_text(files[rel])
        else:
            (scratch / rel).unlink()
    try:
        result = run_tests(scratch, task.tests)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    gained = result["passed"] - task.skeleton_passed
    return {**result, "score": max(0.0, min(1.0, gained / (task.reference_passed - task.skeleton_passed)))}


def build(lib: str) -> Task:
    revision, package, tests, lines = LIBS[lib]
    original = STATE / "ref" / lib / "original"
    source = STATE / "ref" / lib / "source"
    if not original.exists():
        original.mkdir(parents=True)
        archive = subprocess.check_output(["git", "archive", revision], cwd=REPOS / lib)
        subprocess.run(["tar", "-x", "-C", original], input=archive, check=True)
    targets = _targets(original, package, tests, lines)
    test_files = sorted((original / tests).glob("test_*.py"))
    visible = random.Random(SEED).sample(test_files, max(1, len(test_files) // 6))
    if not source.exists():
        source.mkdir(parents=True)
        shutil.copytree(original / package, source / package)
        if tests.startswith(package):
            shutil.rmtree(source / tests)
        shutil.copytree(original / tests, source / tests, ignore=shutil.ignore_patterns("__pycache__"))
        for t in test_files:
            if t not in visible:
                (source / tests / t.name).unlink()
        for name in ("README.rst", "README.md", "pyproject.toml", "setup.cfg", "pytest.ini", "tox.ini"):
            if (original / name).is_file():
                shutil.copyfile(original / name, source / name)
        for rel in targets:
            tree = _Skeleton().visit(ast.parse((source / rel).read_text()))
            (source / rel).write_text(ast.unparse(ast.fix_missing_locations(tree)) + "\n")
    goal = f"""Rebuild the missing parts of the Python library {lib} in the current directory.
Every function body in these files was replaced by `raise NotImplementedError`:
{chr(10).join('  ' + t for t in targets)}
Implement all of them. Keep signatures, public names and module layout. The rest of the package works
and is there as context. Python 3.10, no new dependencies, no network; there is no other copy of this
library on the machine.
A part of the library's tests is in {tests}/; run it with
  python -m pytest {tests} -q
The rest of the upstream tests are hidden and are what your work is graded on."""
    task = Task(lib, source, original, targets, tests, goal)
    marker = STATE / "ref" / lib / "reference_passed"
    if not marker.exists():
        intact = run_tests(original, tests)
        empty = evaluate(Task(lib, source, original, targets, tests, goal, max(1, intact["passed"])),
                         {t: (source / t).read_text() for t in targets}, STATE / "ref" / lib / "scratch")
        if intact["passed"] < 20 or empty["passed"] > intact["passed"] * 0.5:
            raise RuntimeError(f"{lib}: reference {intact}, skeleton {empty}")
        marker.write_text(f"{intact['passed']} {empty['passed']}\n")
    task.reference_passed, task.skeleton_passed = map(int, marker.read_text().split())
    return task


if __name__ == "__main__":
    for name in sys.argv[1:] or LIBS:
        t = build(name)
        size = sum(len((t.original / f).read_text().splitlines()) for f in t.targets)
        print(f"{name}: {len(t.targets)} files, {size} lines, reference {(STATE / 'ref' / name / 'reference_passed').read_text().strip()}")
        print("   ", ", ".join(t.targets))
