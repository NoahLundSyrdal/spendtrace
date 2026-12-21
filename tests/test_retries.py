import json

from spendtrace import detect, readers, report
from spendtrace.model import OTHER, RUN, Action, Session, Step, digest
from spendtrace.readers import shell


def call(i, cmd, **kwargs):
    return Step(i, usd=1, actions=shell.actions(cmd), **kwargs)


def flagged(steps):
    return {i for f in detect.analyse(Session("sample", steps)) if f.kind in detect.CONFIRMED for i in f.indexes}


def test_interrupted_loop_counts_only_repeats_and_keeps_checks_separate():
    commands = ["echo x > file", "cat a", "pytest", "cat a", "cat b", "cat a", "sleep 5", "cat a"]
    steps = [call(i, cmd) for i, cmd in enumerate(commands)]
    assert flagged(steps) == {3, 5, 7}
    s = Session("sample", steps)
    row = report.summarise(s, detect.analyse(s), detect.profile(s, {}))
    assert row["wasted_usd"] == 3
    assert row["monitoring_usd"] == row["validation_usd"] == 1
    for boundary in (call(4, "echo y > file"), call(4, "cat b", follow_up=True)):
        assert not flagged(steps[:4] + [boundary] + steps[5:])


def test_failed_attempts_without_a_write_and_across_requests():
    steps = [Step(i, actions=[Action(OTHER, "edit_file_failed", str(i))]) for i in range(4)]
    assert flagged(steps) == {1, 2, 3}
    steps[2].follow_up = True
    assert not flagged(steps)
    steps[2].follow_up = False
    steps[2].agent = steps[3].agent = "worker"
    assert not flagged(steps)


def test_failures_need_same_command_and_exclude_failed_validation():
    for cmd in ("pytest", "gh run watch 42", "cat different-{}"):
        assert not flagged([call(i, cmd.format(i), failed=True) for i in range(6)])
    steps = [call(i, "cat missing", failed=True) for i in range(3)]
    assert flagged(steps) == {1, 2}
    assert Step.from_dict(json.loads(steps[0].to_json())).failed


def test_results_and_edits_break_retry_inference():
    steps = [call(0, "echo x > file")] + [call(i, "cat a", repeat_key=str(i)) for i in range(1, 8)]
    assert not flagged(steps)
    steps = [call(0, "cat missing", failed=True), call(1, "cat missing", failed=True),
             call(2, "echo x > file"), call(3, "cat missing", failed=True)]
    assert not flagged(steps)


def test_only_matching_transcript_can_restore_opaque_shell_actions(tmp_path):
    path = tmp_path / "steps.jsonl"
    cmds = ["pytest", "sleep 5", "cat a", "cat a"]
    path.write_text("\n".join(Step(i, actions=[Action(RUN, "bash", digest(cmd))]).to_json()
                              for i, cmd in enumerate(cmds)))
    assert all(s.actions[0].target == "bash" for s in readers.read(path).steps)
    (tmp_path / "transcript.jsonl").write_text("\n".join(json.dumps({
        "index": i, "calls": [{"name": "bash", "input": {"command": cmd}}],
        "results": ["error\n[exit 1]"],
    }) for i, cmd in enumerate(cmds[:3] + ["pytest"])))
    steps = readers.read(path).steps
    assert [s.activity for s in steps] == ["validation", "monitoring", "", ""]
    assert steps[2].failed and not steps[3].failed
    assert steps[3].actions[0].target == "bash"


def test_codex_nonzero_exit_joined_by_id(tmp_path):
    rows = [{"type": "session_meta", "payload": {}}]
    for i in range(3):
        rows.extend([
            {"type": "response_item", "payload": {"type": "function_call", "name": "exec_command",
             "call_id": str(i), "arguments": {"cmd": "cat missing"}}},
            {"type": "token_usage_record", "payload": {"usage": {"input_tokens": 1}}},
        ])
    for i in reversed(range(3)):
        rows.append({"type": "response_item", "payload": {"type": "function_call_output",
                     "call_id": str(i), "output": "Process exited with code 1\nOutput:\nmissing"}})
    path = tmp_path / "codex.jsonl"
    path.write_text("\n".join(map(json.dumps, rows)))
    assert flagged(readers.read(path).steps) == {1, 2}


def test_claude_changed_results_and_failed_retries(tmp_path):
    rows = []
    for i in range(4):
        rows.extend([
            {"type": "assistant", "message": {"id": str(i), "content": [
                {"type": "tool_use", "id": str(i), "name": "Bash", "input": {"command": "cat file"}}]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": str(i), "content": str(i)}]}},
        ])
    path = tmp_path / "claude.jsonl"
    path.write_text("\n".join(map(json.dumps, rows)))
    assert not flagged(readers.read(path).steps)
    for row in rows[1::2]:
        row["message"]["content"][0]["is_error"] = True
    path.write_text("\n".join(map(json.dumps, rows)))
    assert flagged(readers.read(path).steps) == {1, 2, 3}


def test_success_clears_failed_command_history_and_failed_write_is_not_progress():
    from spendtrace.guard import Marker
    steps = [call(i, "cat file", failed=i != 2, repeat_key=str(i)) for i in range(5)]
    assert not flagged(steps)
    marker = Marker()
    assert marker.mark(call(0, "echo a > file", failed=True)) == (False, False)
    assert marker.mark(call(1, "echo a > file")) == (True, False)
