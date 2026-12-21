import json

import pytest

from spendtrace import detect, guard, html, readers, report
from spendtrace.model import Action, Session, Step, WRITE
from spendtrace.readers import shell


def summary(steps):
    s = Session("sample", steps)
    findings = detect.analyse(s)
    return report.summarise(s, findings, detect.profile(s, {}))


def call(i, cmd, **kwargs):
    return Step(index=i, usd=1, actions=shell.actions(cmd), **kwargs)


@pytest.mark.parametrize("command,kind", [
    ("cd repo && uv run python -m pytest -q", "validation"),
    ("npm run lint && npm test", "validation"),
    ("cargo test", "validation"), ("go test ./...", "validation"),
    ("gh pr checks 1", "validation"), ("git diff --check", "validation"),
    ("gh run watch 123", "monitoring"), ("git status --short", "monitoring"),
    ("tail -f train.log", "monitoring"), ("sleep 30", "monitoring"),
])
def test_checks_and_polls_are_disjoint_from_flags(command, kind):
    steps = [call(0, "echo a > file")] + [call(i, command) for i in range(1, 16)]
    row = summary(steps)
    assert row[kind + "_usd"] == 15
    assert row["wasted_usd"] == row["review_usd"] == 0
    assert guard.replay(Session("s", steps), repeats=2, idle=2)["stop_step"] is None


def test_command_arguments_and_mutations_are_not_checks():
    for cmd in ["echo pytest", "cat test.py", "sleep 2 && git push", "echo data > log && pytest"]:
        assert not call(0, cmd).activity
    assert call(0, "pytest > result.txt").actions[0].kind == WRITE


def test_request_resets_done_repeats_and_idle_but_new_loops_still_count():
    steps = [call(0, "cat a", done=True), call(1, "cat a", follow_up=True),
             call(2, "cat a"), call(3, "cat a"), call(4, "cat a")]
    s = Session("s", steps)
    assert [(f.kind, f.indexes) for f in detect.analyse(s)] == [("loop", [2, 3, 4]), ("follow_up", [1])]
    assert guard.replay(s, repeats=2)["stop_step"] == 3
    steps = [call(0, "cat a", done=True), call(1, "ls"), call(2, "ls", follow_up=True)]
    assert guard.replay(Session("s", steps))["saved_usd"] == 1
    assert summary(steps)["wasted_usd"] == 1


def test_mixed_timeline_has_no_double_counting():
    steps = [call(0, "echo x > out"), call(1, "pytest"), call(2, "sleep 5"),
             call(3, "npm test", follow_up=True), call(4, "echo y > out", follow_up=True)]
    steps.extend(call(i, f"cat f{i}") for i in range(5, 10))
    row = summary(steps)
    assert row["follow_up_count"] == 2
    assert [row[k + "_usd"] for k in ("monitoring","validation","follow_up","review","wasted")] == [1,2,1,5,0]
    assert "Monitoring $1.00" in report.markdown([row])
    row["timeline"] = report.timeline(Session("s", steps), detect.analyse(Session("s", steps)))
    assert "Validation $2.00" in html.render([row])


def test_codex_boundary_and_wait_tools(tmp_path):
    rows = [{"type":"session_meta","payload":{}}]
    def event(kind, **p):
        rows.append({"type":kind,"payload":p})
    for n, (tool, data) in enumerate([
        ("sleep",{}), ("wait_agent",{}), ("write_stdin",{"chars":""}),
        ("write_stdin",{"chars":"yes"}), ("exec",{"code":'await tools.write_stdin({session_id:1, chars:""})'}),
        ("exec",{"cmd":"pytest -q"}), ("exec",{"cmd":"cat f"}),
    ]):
        if n in (0, 3):
            event("response_item", type="message", role="user")
            event("event_msg", type="user_message")
        event("response_item", type="function_call", name=tool, arguments=json.dumps(data))
        event("token_usage_record", model="gpt-6.2-sol", turn_id=str(n//3), usage={"input_tokens": 100})
    path = tmp_path / "log.jsonl"
    path.write_text("\n".join(map(json.dumps,rows)))
    steps = readers.read(path).steps
    assert [s.follow_up for s in steps] == [False,False,False,True,False,False,True]
    assert [s.activity for s in steps] == ["monitoring"]*3 + ["follow_up","monitoring","validation","follow_up"]
    assert Step.from_dict(json.loads(steps[-1].to_json())).follow_up


def test_claude_tool_results_are_not_new_requests(tmp_path):
    path = tmp_path / "log.jsonl"
    rows = []
    for i, content in enumerate(["initial", [{"type":"tool_result","content":"ok"}], "follow-up"]):
        rows.extend([{"type":"user","message":{"content":content}},
                     {"type":"assistant","message":{"id":str(i),"content":[]}}])
    path.write_text("\n".join(map(json.dumps,rows)))
    assert [s.follow_up for s in readers.read(path).steps] == [False, False, True]


def test_codex_repeat_requires_same_result_and_arguments(tmp_path):
    def check(commands, outputs):
        rows = [{"type":"session_meta","payload":{}}]
        for i, (cmd, result) in enumerate(zip(commands, outputs)):
            rows.extend([
                {"type":"response_item","payload":{"type":"custom_tool_call","name":"exec",
                 "call_id":str(i),"input":cmd}},
                {"type":"token_usage_record","payload":{"usage":{"input_tokens":10}}},
                {"type":"response_item","payload":{"type":"custom_tool_call_output",
                 "call_id":str(i),"output":f"Wall time: {i}.2 seconds\n{result}"}},
            ])
        f = tmp_path / "calls.jsonl"
        f.write_text("\n".join(map(json.dumps,rows)))
        return detect.analyse(readers.read(f))
    cmd = 'await tools.exec_command({cmd:"cat file"})'
    assert check([cmd]*4, ["a","b","c","d"]) == []
    assert check([cmd]*4, ["a"]*4)[0].kind == "loop"
    assert check([cmd + f"; extra({i})" for i in range(4)], ["a"]*4) == []
    assert check(["source env/bin/activate && pytest"]*4, ["4 passed"]*4)[0].kind == "validation"


def test_saved_poll_helper_only_marks_invocation():
    from spendtrace.readers import wrappers
    helpers = {}
    assert not wrappers.actions("""store('p', 'id=>tools.write_stdin({session_id:id,chars:""})')""", helpers)
    assert wrappers.actions("await eval(load('p'))(123)", helpers)[0].target == "monitoring"
