"""What a shell command does to files, as far as its text shows.

Agents without an edit tool change files through the shell: `apply_patch`, a redirect, `sed -i`,
`tee`. Those count as writes so that such sessions are not reported as making no progress. A
command that changes files some other way (a script, a formatter) is still seen as a plain run.
"""
from __future__ import annotations

import re
import shlex

from ..model import RUN, WRITE, Action, digest

_PATCH_FILE = re.compile(r"^\*\*\* (?:Update|Add|Delete) File: (.+)$", re.M)
_REDIRECT = re.compile(r"(?<![0-9&>])>>?\s*(?![&>])[\"']?([\w./~+-]+)")
_IN_PLACE = re.compile(r"\b(?:sed|perl)\s+(?:-\w+\s+)*-\w*i\b")
_HEREDOC = re.compile(r"(<<-?\s*['\"]?(\w+)['\"]?[^\n]*)\n.*?\n\2\b", re.S)  # keep the line that opens it, drop the body
_QUOTED_CODE = re.compile(r"'[^']*\s[^']*'|\"[^\"]*\s[^\"]*\"")  # a quoted string with spaces is text, not a target
_PATH_WRITE = re.compile(r"""\bPath\(\s*(['"])([^'"\n]+)\1\s*\)\.write_(?:text|bytes)\s*\(""")
_TEE = re.compile(r"\btee\s+(?:-a\s+)?[\"']?([\w./~+-]+)")


# Anchor patterns at the start of a command, so "echo pytest" remains ordinary work.
_VALIDATE = re.compile(
    r"^(?:grep|rg) (?:-q|--quiet)\b|^(?:timeout \d+[smhd]?\s+)?"
    r"(?:(?:uv run|poetry run|npx|python[\d.]* -m)\s+)*(?:pytest|unittest|jest|vitest|"
    r"mypy|pyright|ruff check|eslint|tsc --noEmit|go (?:test|vet)|cargo (?:test|check|clippy)|"
    r"(?:npm|pnpm|bun|yarn)(?: run)? (?:test|lint|typecheck|check|build)|make (?:test|check)|"
    r"git diff --check|gh pr checks|(?:\./)?scripts/check\.sh)\b")
_PYTHON_CHECK = re.compile(
    r"^(?:(?:uv run|poetry run|timeout \d+[smhd]?)\s+)*(?:[\w./-]+/)?python[\d.]*\s+"
    r"(?:[\w./-]+/)?(?:runtests|run_tests|test|test_[\w.-]+|[\w.-]+_test)\.py(?=\s|$)"
)
_MONITOR = re.compile(
    r"^(?:sleep|wait|watch|tail|ps|pgrep|squeue|nvidia-smi|gh run (?:list|view|watch)|"
    r"kubectl (?:get|logs|rollout status)|docker (?:ps|logs)|git status)\b")


def _purpose(text: str) -> str:
    kinds = set()
    for part in re.split(r"&&|\|\||[;\n]", text):
        cmd = re.sub(r"^(?:[A-Za-z_]\w*=\S+\s+)+", "", part.strip())
        if not cmd or cmd.startswith(("cd ", "export ", "set -", "#")):
            continue
        if _VALIDATE.match(cmd) or _PYTHON_CHECK.match(cmd):
            kinds.add("validation")
        elif _MONITOR.match(cmd):
            kinds.add("monitoring")
        else:
            return "shell"
    return "validation" if "validation" in kinds else "monitoring" if kinds else "shell"


def _search_target(command: str) -> str:
    """Group plain searches differing only in context, line numbers or anchors."""
    if not command.startswith(("grep ", "rg ")) or any(c in command for c in "|;&$<>\n`"):
        return ""
    try:
        args = shlex.split(command)
    except ValueError:
        return ""
    tool, *args = args
    pos = 0
    while pos < len(args) and args[pos].startswith("-"):
        flag = args[pos]
        pos += 1
        if flag in ("-A", "-B", "-C") and pos < len(args) and args[pos].isdigit():
            pos += 1
        elif not re.fullmatch(r"-n|-[ABC]\d+", flag):
            return ""
    args = args[pos:]
    if len(args) != 2 or not re.fullmatch(r"[\w./-]+", args[1]):
        return ""
    if args[1].endswith((".log", ".out", ".jsonl")):
        return "monitoring"  # May be polling a growing log.
    pattern = args[0].removeprefix("^")
    if not pattern:
        return ""
    return "search:" + digest("\0".join([tool, pattern, args[1]]))


def actions(command: str) -> list[Action]:
    body = digest(command)
    if "*** Begin Patch" in command:
        return [Action(WRITE, target.strip(), body) for target in _PATCH_FILE.findall(command)] or [Action(WRITE, "patch", body)]
    # Python snippets in shell heredocs can write files without redirection.
    paths = [path for _, path in _PATH_WRITE.findall(command)]
    text = _QUOTED_CODE.sub("''", _HEREDOC.sub(r"\1", command))
    targets = [t for t in paths + _REDIRECT.findall(text) + _TEE.findall(text) if not t.startswith("/dev/")]
    if targets:
        return [Action(WRITE, t, body) for t in dict.fromkeys(targets)]
    if _IN_PLACE.search(text):
        return [Action(WRITE, "in-place edit", body)]
    return [Action(RUN, _search_target(command) or _purpose(text), body)]
