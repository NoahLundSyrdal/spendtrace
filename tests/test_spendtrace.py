import json

from spendtrace import detect, prices, readers, report
from spendtrace.cli import main
from spendtrace.model import READ, RUN, WRITE, Action, Session, Step


def step(i, *actions, usd=1.0, agent="main", done=False):
    return Step(index=i, agent=agent, model="m", usd=usd, actions=list(actions), done=done)


def w(path, body):
    return Action(WRITE, path, body)


def kinds(findings):
    return [(f.kind, f.first, f.last) for f in findings]


def test_dead_end_is_the_tail_after_the_last_new_write():
    steps = [step(0, w("a", "1")), step(1, w("a", "2"))] + [step(i, Action(RUN, "sh", f"c{i}")) for i in range(2, 8)]
    f = detect.analyse(Session("s", steps))
    assert kinds(f) == [("dead_end", 2, 7)]
    assert f[0].usd == 6.0


def test_short_tail_is_not_flagged():
    steps = [step(0, w("a", "1"))] + [step(i, Action(RUN, "sh", f"c{i}")) for i in range(1, 4)]
    assert detect.analyse(Session("s", steps)) == []


def test_rewriting_identical_content_is_not_progress():
    steps = [step(0, w("a", "1"))] + [step(i, w("a", "1")) for i in range(1, 7)]
    assert kinds(detect.analyse(Session("s", steps))) == [("dead_end", 1, 6)]


def test_loop_in_the_middle_and_steps_counted_once():
    steps = [step(0, w("a", "1"), Action(RUN, "sh", "test"))]
    steps += [step(i, Action(RUN, "sh", "test")) for i in range(1, 5)]
    steps += [step(5, w("a", "2"))]
    f = detect.analyse(Session("s", steps))
    assert kinds(f) == [("loop", 1, 4)]
    assert sum(x.steps for x in f) <= len(steps)


def test_exploration_before_the_first_write_is_not_flagged():
    steps = [step(i, Action(READ, f"f{i}", "")) for i in range(20)] + [step(20, w("a", "1"))]
    assert detect.analyse(Session("s", steps)) == []


def test_after_done_takes_priority():
    steps = [step(0, w("a", "1"), done=True)] + [step(i, Action(RUN, "sh", "x")) for i in range(1, 8)]
    assert kinds(detect.analyse(Session("s", steps))) == [("after_done", 1, 7)]


def test_stall_is_reported_but_not_counted_as_waste():
    steps = [step(0, w("a", "1"))] + [step(i, Action(READ, f"f{i}", "")) for i in range(1, 12)] + [step(12, w("a", "2"))]
    s = Session("s", steps)
    f = detect.analyse(s)
    assert kinds(f) == [("stall", 1, 11)]
    assert report.summarise(s, f, detect.profile(s, {}))["wasted_usd"] == 0


def test_agents_are_judged_separately():
    steps = [step(0, w("a", "1"), agent="x")] + [step(i, w(f"b{i}", "1"), agent="y") for i in range(1, 9)]
    assert detect.analyse(Session("s", steps)) == []


def test_unknown_model_has_no_price():
    assert prices.cost(prices.PRICES, "mystery", 10, 10) is None
    assert prices.cost(prices.PRICES, "gpt-6.2-sol", 1_000_000, 100_000) == 3.0


def claude_line(mid, block, usage, sidechain=False):
    return json.dumps({
        "type": "assistant", "sessionId": "s", "isSidechain": sidechain, "timestamp": "2026-01-01T00:00:00Z",
        "message": {"id": mid, "model": "claude-x", "usage": usage, "content": [block]},
    })


def test_claude_code_merges_lines_of_one_message(tmp_path):
    usage = {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 1000}
    lines = [
        json.dumps({"type": "user", "sessionId": "s", "message": {"role": "user", "content": "hi"}}),
        claude_line("m1", {"type": "text", "text": "ok"}, usage),
        claude_line("m1", {"type": "tool_use", "name": "Write", "input": {"file_path": "a.py", "content": "x"}}, usage),
        claude_line("m2", {"type": "tool_use", "name": "Bash", "input": {"command": "pytest"}}, usage),
    ]
    p = tmp_path / "session.jsonl"
    p.write_text("\n".join(lines) + "\n")
    table = {"claude-x": {"in": 1.0, "out": 1.0, "cache_read": 0.1}}
    s = readers.read(p, price_table=table)
    assert len(s.steps) == 2
    assert sum(x.in_tokens for x in s.steps) == 200
    assert [a.kind for a in s.steps[0].actions] == [WRITE]
    assert s.steps[1].actions[0].kind == RUN
    assert abs(s.steps[0].usd - (100 + 20 + 100) / 1e6) < 1e-12


def test_rounds_reader_prices_from_ledger(tmp_path):
    rows = [{"t": 10.0 + i, "prompt_head": "p", "prompt_chars": 400, "out_tokens": 5 + i,
             "response": json.dumps({"files": {"a.py": f"v{i}"} if i < 2 else {}, "check": "pytest", "done": False})}
            for i in range(8)]
    ledger = [{"t": 10.1 + i, "model": "gpt-6.2-sol", "in": 100, "out": 5 + i, "usd": 0.5} for i in range(8)]
    (tmp_path / "run.jsonl").write_text("\n".join(map(json.dumps, rows)))
    (tmp_path / "ledger.jsonl").write_text("\n".join(map(json.dumps, ledger)))
    s = readers.read(tmp_path / "run.jsonl", ledger=str(tmp_path / "ledger.jsonl"))
    assert s.usd == 4.0
    f = detect.analyse(s)
    assert kinds(f) == [("dead_end", 2, 7)] and f[0].usd == 3.0


def test_cli_convert_then_report_round_trips(tmp_path, capsys):
    rows = [{"t": float(i), "prompt_head": "p", "prompt_chars": 4000, "out_tokens": 10,
             "response": json.dumps({"files": {"a": str(i)} if i == 0 else {}, "check": f"c{i}"})} for i in range(7)]
    (tmp_path / "run.jsonl").write_text("\n".join(map(json.dumps, rows)))
    assert main(["convert", str(tmp_path / "run.jsonl"), "--model", "gpt-6.2-sol", "--out", str(tmp_path / "o")]) == 0
    assert main(["report", str(tmp_path / "o"), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out[0]["wasted_steps"] == 6 and out[0]["steps"] == 7
