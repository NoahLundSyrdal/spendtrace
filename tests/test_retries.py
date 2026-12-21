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


def test_failed_search_variants_and_resets():
    searches = ['grep -A 3 "^def total" a.py', 'grep -n "def total" a.py', 'grep -C2 "def total" a.py']
    steps = [call(i, cmd, failed=True) for i, cmd in enumerate(searches)]
    assert flagged(steps) == {1, 2}
    for cmd in ('grep -n "def total" b.py', 'grep -n "def other" a.py',
                'rg -n "def total" a.py', 'grep -n "def total" a.py | head'):
        assert not flagged([steps[0], call(1, cmd, failed=True), steps[2]])
    for boundary in (call(1, searches[1]), call(1, searches[1], failed=True, follow_up=True),
                     call(1, "echo fixed > a.py")):
        assert not flagged([steps[0], boundary, steps[2]])


def test_polls_and_validation_never_count_as_failed_searches():
    for cmd, kind in [("grep ready build.log", "monitoring"), ("rg -q valid a.py", "validation"),
                      ("timeout 10s python -m pytest", "validation")]:
        steps = [call(i, cmd, failed=True) for i in range(6)]
        assert all(s.activity == kind for s in steps)
        assert not flagged(steps)


def test_unavailable_tool_requires_corresponding_result_and_resets(tmp_path):
    path = tmp_path / "steps.jsonl"
    rows, steps = [], []
    for i in range(5):
        args = {"query": str(i)}
        action = Action(OTHER, "find_symbol", digest(json.dumps(args, sort_keys=True)))
        steps.append(Step(i, actions=[action]))
        rows.append({"index": i, "calls": [{"name": "find_symbol", "input": args}],
                     "results": ["error: unknown tool find_symbol"]})
    path.write_text("\n".join(s.to_json() for s in steps))
    assert not flagged(readers.read(path).steps)

    def read():
        path.with_name("transcript.jsonl").write_text("\n".join(map(json.dumps, rows)))
        return readers.read(path).steps

    assert flagged(read()) == {1, 2, 3, 4}
    for result in ("success", "error: unknown tool other", "example: unknown tool find_symbol"):
        rows[2]["results"] = [result]
        assert not flagged(read())
    rows[2]["results"] = ["error: unknown tool find_symbol"]
    rows[2]["calls"][0]["input"] = {"query": "different"}
    assert not flagged(read())


def test_unavailable_retries_skip_checks_and_stop_at_follow_up():
    def missing(i):
        return Step(i, actions=[Action(OTHER, "lookup", str(i))], failed=True, unavailable=True)

    steps = [missing(0), call(1, "sleep 5"), missing(2), call(3, "pytest"), missing(4)]
    assert flagged(steps) == {2, 4}
    steps[3].follow_up = True
    assert not flagged(steps)
    steps[3] = call(3, "echo x > out")
    assert not flagged(steps)


def test_native_readers_join_unavailable_tool_errors(tmp_path):
    codex = [{"type": "session_meta", "payload": {}}]
    claude = []
    for i in range(3):
        cid = str(i)
        args = {"term": cid}
        msg = "error: unknown tool lookup"
        codex.extend([
            {"type": "response_item", "payload": {"type": "function_call", "name": "lookup",
             "call_id": cid, "arguments": args}},
            {"type": "token_usage_record", "payload": {"usage": {"input_tokens": 1}}},
            {"type": "response_item", "payload": {"type": "function_call_output", "call_id": cid, "output": msg}},
        ])
        claude.extend([
            {"type": "assistant", "message": {"id": cid, "content": [
                {"type": "tool_use", "id": cid, "name": "lookup", "input": args}]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": cid, "content": msg, "is_error": True}]}},
        ])
    for rows in (codex, claude):
        path = tmp_path / "calls.jsonl"
        path.write_text("\n".join(map(json.dumps, rows)))
        assert flagged(readers.read(path).steps) == {1, 2}
