import json

from spendtrace import detect, guard, outcomes, prices, readers, report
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
    assert kinds(detect.analyse(Session("s", steps))) == [("loop", 1, 6)]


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
    assert prices.cost(prices.PRICES, "gpt-6.2-sol", 1_000_000, 100_000) == 5.5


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
    assert kinds(f) == [("validation", 2, 7)] and f[0].usd == 3.0


def test_cli_convert_then_report_round_trips(tmp_path, capsys):
    rows = [{"t": float(i), "prompt_head": "p", "prompt_chars": 4000, "out_tokens": 10,
             "response": json.dumps({"files": {"a": str(i)} if i == 0 else {}, "check": f"c{i}"})} for i in range(7)]
    (tmp_path / "run.jsonl").write_text("\n".join(map(json.dumps, rows)))
    assert main(["convert", str(tmp_path / "run.jsonl"), "--model", "gpt-6.2-sol", "--out", str(tmp_path / "o")]) == 0
    assert main(["report", str(tmp_path / "o"), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out[0]["wasted_steps"] == 0 and out[0]["steps"] == 7
    assert out[0]["review_usd"] > 0 and out[0]["findings"][0]["steps"] == 6


def test_bedrock_names_are_priced_and_near_names_are_not():
    cost = lambda m: prices.cost(prices.PRICES, m, 1_000_000, 0)  # noqa: E731
    assert cost("us.amazon.nova-pro-v1:0") == 0.8
    assert cost("gpt-4.1-mini-2025-04-14") == 0.4
    assert cost("zai.glm-4.7-flash") is None


def scored_session():
    # Writes on every step, so the log findings see nothing; the score peaks at step 2 and falls.
    steps = [step(i, w("a", str(i))) for i in range(6)]
    o = outcomes.Outcome(score=0.5, checkpoints=[(0, 0.0), (1, 0.4), (2, 0.9), (3, 0.9), (4, 0.5), (5, 0.5)])
    return Session("s", steps), o


def test_outcome_view_prices_spend_after_the_best_score():
    s, o = scored_session()
    assert detect.analyse(s) == []
    v = outcomes.view(s, o)
    assert (v["best_score"], v["best_step"], v["after_best_usd"], v["after_best_steps"]) == (0.9, 2, 3.0, 3)
    assert v["lost_score"] == 0.4 and not v["passed"] and v["failed_usd"] == 6.0


def test_session_that_never_scores_counts_in_full():
    s = Session("s", [step(i, w("a", str(i))) for i in range(4)])
    v = outcomes.view(s, outcomes.Outcome(score=0.0, checkpoints=[(i, 0.0) for i in range(4)]))
    assert v["after_best_usd"] == 4.0 and v["best_step"] is None


def test_outcomes_file_with_final_and_checkpoint_rows(tmp_path):
    p = tmp_path / "outcomes.jsonl"
    p.write_text('{"session": "a", "step": 1, "score": 0.2}\n{"session": "a", "step": 0, "score": 0.1}\n'
                 '{"session": "b", "passed": true}\n')
    known = outcomes.load([tmp_path])
    assert known["a"].checkpoints == [(0, 0.1), (1, 0.2)] and known["a"].score == 0.2
    assert known["b"].passed is True and known["b"].score is None
    assert outcomes.view(Session("b", [step(0)]), known["b"])["failed_usd"] == 0.0


def test_guard_stops_on_idle_steps_and_replay_prices_it():
    steps = [step(0, w("a", "1"))] + [step(i, Action(RUN, "sh", f"c{i}")) for i in range(1, 10)]
    r = guard.replay(Session("s", steps), [(i, 0.5) for i in range(10)], idle=3, repeats=None)
    assert (r["stop_step"], r["usd"], r["saved_usd"], r["score"]) == (3, 4.0, 6.0, 0.5)


def test_guard_does_not_stop_before_the_first_write_or_while_writing():
    steps = [step(i, Action(READ, f"f{i}", "")) for i in range(20)] + [step(i, w("a", str(i))) for i in range(20, 30)]
    assert guard.replay(Session("s", steps), idle=3, repeats=3)["stop_step"] is None


def test_guard_stops_on_repeats_and_after_done():
    steps = [step(i, Action(RUN, "sh", "t")) for i in range(6)]
    assert guard.replay(Session("s", steps), idle=None, repeats=2)["stop_step"] == 2
    steps = [step(0, w("a", "1"), done=True), step(1, w("a", "2")), step(2, w("a", "3"))]
    r = guard.replay(Session("s", steps), [(0, 1.0), (1, 0.0), (2, 0.0)])
    assert (r["stop_step"], r["saved_usd"], r["score"], r["final_score"]) == (0, 2.0, 1.0, 0.0)


def test_cli_report_with_outcomes_html_and_replay(tmp_path, capsys):
    s, o = scored_session()
    for name in ("one", "two"):  # same file name in two folders: sessions are named by folder
        (tmp_path / name).mkdir()
        (tmp_path / name / "steps.jsonl").write_text("\n".join(x.to_json() for x in s.steps) + "\n")
        (tmp_path / name / "outcomes.jsonl").write_text(
            "\n".join(json.dumps({"session": name, "step": i, "score": v}) for i, v in o.checkpoints) + "\n")
    page = tmp_path / "r.html"
    assert main(["report", str(tmp_path), "--outcomes", str(tmp_path), "--html", str(page), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert sorted(x["session"] for x in out) == ["one", "two"]
    assert out[0]["outcome"]["after_best_usd"] == 3.0 and out[0]["wasted_usd"] == 0
    assert "<svg" in page.read_text() and "one" in page.read_text()
    assert main(["report", str(tmp_path), "--outcomes", str(tmp_path)]) == 0
    assert "$6.00 of $12.00 (50%) was spent after the best score was reached" in capsys.readouterr().out
    assert main(["replay", str(tmp_path), "--outcomes", str(tmp_path), "--idle", "2"]) == 0
    assert "stopped 0 of 2" in capsys.readouterr().out


FIXTURES = __import__("pathlib").Path(__file__).parent / "fixtures"


def test_codex_rollout_is_read_one_step_per_model_response():
    path = FIXTURES / "codex-rollout.jsonl"
    assert readers.sniff(path) == "codex"
    s = readers.read(path)
    assert len(s.steps) == 27 and s.steps[0].model == "openai.gpt-oss-120b"
    # input_tokens in the log includes cached tokens; they are split out, not counted twice
    assert s.steps[0].in_tokens == 5421 and s.steps[0].cache_read_tokens == 0
    assert all(st.in_tokens >= 0 for st in s.steps) and s.usd > 0
    kinds_seen = {a.kind for st in s.steps for a in st.actions}
    assert WRITE in kinds_seen and RUN in kinds_seen  # apply_patch through the shell is a write


def test_codex_older_logs_use_token_count_events(tmp_path):
    rows = [json.loads(line) for line in open(FIXTURES / "codex-rollout.jsonl")]
    old = tmp_path / "rollout-old.jsonl"
    old.write_text("\n".join(json.dumps(r) for r in rows if r["type"] != "token_usage_record"))
    assert len(readers.read(old).steps) == 27


def test_shell_commands_that_change_files_are_writes():
    from spendtrace.readers import shell
    patch = "apply_patch <<'P'\n*** Begin Patch\n*** Update File: a.py\n@@\n-x\n+y\n*** End Patch\nP"
    assert [(a.kind, a.target) for a in shell.actions(patch)] == [(WRITE, "a.py")]
    assert shell.actions("echo hi > out.txt")[0].kind == WRITE
    assert shell.actions("sed -i s/a/b/ f.py")[0].kind == WRITE
    assert [a.target for a in shell.actions("cat > f.py <<'EOF'\nx = 1 > 0\nEOF")] == ["f.py"]
    for cmd in ("pytest -q 2>&1 | tail", "ls > /dev/null", "python -c 'print(1 > 0)' 2>/dev/null", "grep -n '->' f.py",
                "python - <<'PY'\nprint(1 > 0)\nPY"):
        assert shell.actions(cmd)[0].kind == RUN, cmd


def test_claude_code_client_error_rows_are_not_model_calls():
    assert readers.read(FIXTURES / "claude-code-api-error.jsonl").steps == []


def test_claude_code_one_hour_cache_writes_cost_twice_the_input_price(tmp_path):
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_creation_input_tokens": 1_000_000,
             "cache_creation": {"ephemeral_1h_input_tokens": 400_000, "ephemeral_5m_input_tokens": 600_000}}
    f = tmp_path / "s.jsonl"
    f.write_text(json.dumps({"type": "assistant", "sessionId": "s", "message": {"id": "m", "model": "claude-sonnet-4-5", "usage": usage, "content": []}}))
    assert abs(readers.read(f).usd - (0.6 * 3.75 + 0.4 * 6.0)) < 1e-9


def test_listed_prices_cover_current_models_and_provider_prefixes():
    for name in ("claude-sonnet-4-5-20250929", "us.anthropic.claude-sonnet-4-5-20250929-v1:0", "gpt-5.1-codex", "claude-opus-4-6"):
        assert prices.lookup(prices.PRICES, name), name
    assert prices.lookup(prices.PRICES, "claude-sonnet-99") is None


def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.delenv("CODEX_HOME", raising=False)


def test_bare_command_reports_on_this_machines_sessions(tmp_path, monkeypatch, capsys):
    _home(tmp_path, monkeypatch)
    monkeypatch.setattr("spendtrace.cli.time.time", lambda: 1797897600)  # 2026-12-22 UTC
    day = tmp_path / ".codex" / "sessions" / "2026" / "12" / "20"
    day.mkdir(parents=True)
    (day / "rollout-a.jsonl").write_text((FIXTURES / "codex-rollout.jsonl").read_text())
    project = tmp_path / ".claude" / "projects" / "p"
    project.mkdir(parents=True)
    (project / "e.jsonl").write_text((FIXTURES / "claude-code-api-error.jsonl").read_text())
    (project / "notes.jsonl").write_text("not json\n")
    assert main([]) == 0
    out = capsys.readouterr()
    assert "27 model calls" in out.out and ".codex" in out.err
    assert main(["--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["steps"] == 27


def test_bare_command_skips_old_logs_unless_asked(tmp_path, monkeypatch, capsys):
    import os
    monkeypatch.setattr("spendtrace.cli.time.time", lambda: 1801440000)  # February 2027
    _home(tmp_path, monkeypatch)
    day = tmp_path / ".codex" / "sessions"
    day.mkdir(parents=True)
    log = day / "rollout-a.jsonl"
    log.write_text((FIXTURES / "codex-rollout.jsonl").read_text())
    os.utime(log, (0, 0))
    assert main([]) == 1 and "--days" in capsys.readouterr().err
    assert main(["--days", "100000"]) == 0


def test_bare_command_without_any_logs_says_what_to_do(tmp_path, monkeypatch, capsys):
    _home(tmp_path, monkeypatch)
    assert main([]) == 1
    assert "path/to/logs" in capsys.readouterr().err


def test_unknown_model_is_named_and_top_limits_the_list(tmp_path, capsys):
    for i in range(3):
        (tmp_path / f"s{i}.jsonl").write_text(json.dumps({"index": 0, "model": "mystery-1", "in_tokens": 5, "out_tokens": 5, "actions": []}))
    assert main(["report", str(tmp_path), "--top", "2"]) == 0
    out = capsys.readouterr().out
    assert "mystery-1" in out and "1 more session" in out and out.count("\n## ") == 2


def test_bedrock_regional_and_global_haiku_rates():
    dated = "anthropic.claude-haiku-4-5-20251001-v1:0"
    for prefix in ("us.", "eu.", "apac.", "au.", "jp."):
        assert prices.lookup(prices.PRICES, prefix + dated) == {
            "in": 1.1, "out": 5.5, "cache_read": 0.11, "cache_write": 1.375,
        }
    for model in ("global." + dated, dated, "claude-haiku-4-5"):
        assert prices.lookup(prices.PRICES, model) == {
            "in": 1, "out": 5, "cache_read": 0.1, "cache_write": 1.25,
        }
    assert prices.lookup(prices.PRICES, "us.anthropic.claude-haiku-5-5") == {
        "in": 0.11, "out": 0.55, "cache_read": 0.011, "cache_write": 0.1375,
    }
    assert prices.lookup(prices.PRICES, "us.anthropic.claude-sonnet-4-5-20250929-v1:0")["in"] == 3.3
    assert prices.lookup(prices.PRICES, "us.anthropic.claude-opus-5-5")["cache_read"] == 0.22
    assert prices.lookup(prices.PRICES, "us.anthropic.claude-haiku-99") is None


def test_bedrock_price_overrides_take_precedence(tmp_path):
    model = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
    path = tmp_path / "prices.json"
    for key in (model, "us.anthropic.claude-haiku-4-5", model[3:], "claude-haiku-4-5"):
        path.write_text(json.dumps({key: {"in": 7, "out": 8}}))
        assert prices.cost(prices.load(str(path)), model, 1_000_000, 0) == 7


def test_claude_regional_cache_pricing(tmp_path):
    usage = {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 3000,
             "cache_creation_input_tokens": 1500, "cache_creation": {"ephemeral_1h_input_tokens": 500}}
    row = json.loads(claude_line("m", {"type": "text", "text": "ok"}, usage))
    row["message"]["model"] = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
    path = tmp_path / "session.jsonl"
    path.write_text(json.dumps(row))
    # $1.10 input + $1.10 output + $0.33 reads + $1.375 short writes + $1.10 hour writes per 1000 such calls.
    assert round(readers.read(path).steps[0].usd, 9) == 0.005005
