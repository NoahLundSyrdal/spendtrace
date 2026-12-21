"""Recognize literal tool arguments in Codex JavaScript. Never run logged code."""
from __future__ import annotations

import re

from ..model import READ, RUN, WRITE, Action, digest
from . import shell

# Skip quoted examples and comments. Retain the source offsets of literal arguments.
_LITERAL = re.compile(r"""//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`""")
_CMD = re.compile(r"""(?:\b(?:cmd|command)|["'](?:cmd|command)["'])\s*:\s*$""")
_FILE = re.compile(r"\b(writeFile|appendFile|readFile)(?:Sync)?\s*\(\s*$")
_STORE = re.compile(r"\bstore\s*\(\s*$")
_HELPER = re.compile(r"\beval\s*\(\s*load\s*\(\s*$")
_CALL = re.compile(r"\b(exec_command|apply_patch|execSync|exec)\s*\(\s*$")
_POLL = re.compile(r"""\btools\.write_stdin\(\s*\{[^{}]*\bchars\s*:\s*(?:""|'')[^{}]*\}\s*\)""")
_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", '"': '"', "'": "'", "`": "`"}


def _value(literal: str) -> str:
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m[1], m[0]), literal[1:-1])


def actions(code: str, helpers: dict[str, str]) -> list[Action]:
    """Handle inline calls and named shell/patch helpers stored earlier in this session."""
    out = []
    last = None
    for match in _LITERAL.finditer(code):
        if match[0].startswith("/"):
            continue
        before = code[max(0, match.start() - 120):match.start()]
        value = _value(match[0])
        kind = None
        if last:
            between = code[last.end():match.start()].strip()
            prefix = code[max(0, last.start() - 60):last.start()]
            name = _value(last[0])
            if between == "," and _STORE.search(prefix):
                helpers.pop(name, None)
                if _POLL.search(value) and value.count("tools.") == 1:
                    helpers[name] = "monitoring"
                elif "tools.exec_command(" in value:
                    helpers[name] = "exec_command"
                elif "tools.apply_patch(" in value:
                    helpers[name] = "apply_patch"
            elif re.fullmatch(r"\)\s*\)\s*\(", between) and _HELPER.search(prefix):
                kind = helpers.get(name)
        if _HELPER.search(before) and helpers.get(value) == "monitoring":
            out.append(Action(RUN, "monitoring", digest(code)))
        last = match
        file_call = _FILE.search(before)
        call = _CALL.search(before)
        if kind == "monitoring":
            continue
        if file_call:
            op = READ if file_call[1] == "readFile" else WRITE
            out.append(Action(op, value, digest(code) if op == WRITE else digest(value)))
        elif _CMD.search(before) or call or kind:
            if kind == "apply_patch" or (call and call[1] == "apply_patch"):
                value = "*** Begin Patch\n" + value
            out.extend(shell.actions(value))
    if not out and _POLL.search(code) and code.count("tools.") == 1 and "store(" not in code:
        out.append(Action(RUN, "monitoring", digest(code)))
    return out
