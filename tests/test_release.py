import json
import os

import pytest

from spendtrace import detect, prices, readers
from spendtrace.cli import main


def rollout(path, calls):
    rows = [{"type": "session_meta", "payload": {}}]
    for stamp, tool in calls:
        if tool:
            rows.append({"type": "response_item", "payload": tool})
        rows.append({"type": "token_usage_record", "timestamp": stamp,
                     "payload": {"model": "gpt-6.3-astra", "usage": {
                         "input_tokens": 272001, "cached_input_tokens": 270000, "output_tokens": 1000}}})
    path.write_text("\n".join(map(json.dumps, rows)))
    return readers.read(path)


def js(code, title="run"):
    return {"name": "js", "type": "function_call", "arguments": json.dumps({"code": code, "title": title})}


def wrapped(code):
    return {"type": "custom_tool_call", "name": "exec", "input": code}


def test_codex_wrappers(tmp_path):
    tools = [
        wrapped('await tools.exec_command({cmd: "echo hi > a.txt"})'),
        js('await fs.promises.writeFile("b.txt", "x"); await fs.readFile("a.txt")'),
        wrapped('await tools.apply_patch("*** Begin Patch\\n*** Update File: c.py\\n*** End Patch")'),
        wrapped('store("run", "cmd => tools.exec_command({cmd})")'),
        wrapped('await eval(load("run"))("echo hi > d.txt")'),
        js('console.log(\'fs.writeFile("not-a-write", data)\')'),
        {"type": "function_call", "name": "exec", "arguments": {"command": ["bash", "-lc", "echo hi > e"]}},
        js('await tools.exec_command({cmd:"pwd"}); await tools.exec_command({cmd:"echo hi > f"})'),
    ]
    s = rollout(tmp_path / "wrap.jsonl", [(None, t) for t in tools])
    assert [[(a.kind, a.target) for a in st.actions] for st in s.steps] == [
        [("write", "a.txt")], [("write", "b.txt"), ("read", "a.txt")], [("write", "c.py")],
        [("other", "exec")], [("write", "d.txt")], [("other", "js")], [("write", "e")],
        [("run", "shell"), ("write", "f")],
    ]


def test_codex_repeated_wrapped_commands_ignore_display_titles(tmp_path):
    calls = [(None, js('await tools.exec_command({cmd: "cat README.md"})', str(n))) for n in range(4)]
    assert detect.analyse(rollout(tmp_path / "repeat.jsonl", calls))[0].indexes == [1, 2, 3]


def test_long_pricing_for_entire_request(tmp_path):
    model = "gpt-6.3-astra"
    assert prices.cost(prices.PRICES, model, 2000, 1000, 270000) == pytest.approx(0.164)
    s = rollout(tmp_path / "long.jsonl", [(None, None)])
    assert s.usd == pytest.approx(0.308016)
    assert detect.profile(s, prices.PRICES)["input_share"] == pytest.approx(0.248016 / 0.308016)
    assert prices.cost(prices.PRICES, model, 2000, 1000, 270000, 1) == pytest.approx(0.30802)
    assert prices.cost({model: {"in": 1, "out": 2}}, model, 1000000, 0) == 1
    assert prices.cost(prices.PRICES, "gpt-4.1-mini", 1000000, 0) == 0.4


def test_window_uses_each_call_even_for_named_file_and_archive(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr("spendtrace.cli.time.time", lambda: 1738281600)  # 2025-01-31 UTC
    archive = tmp_path / "archived_sessions"
    archive.mkdir()
    path = archive / "rollout.jsonl"
    rollout(path, [(t, None) for t in ("2024-12-31T23:59:59Z", "2025-01-01T00:00:00Z",
                                     "2025-01-30T23:00:00Z", "2025-02-01T00:00:00Z")])
    os.utime(path, (1, 1))
    for args, steps in [([], 2), ([str(path), "--days", "1"], 1), (["--days", "0"], 4)]:
        assert main(["report", "--json", *args]) == 0
        assert json.loads(capsys.readouterr().out)[0]["steps"] == steps


def test_recent_file_cannot_revive_old_loop(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("spendtrace.cli.time.time", lambda: 1738281600)
    path = tmp_path / "recent.jsonl"
    rollout(path, [("2024-12-01T00:00:00Z", wrapped("pwd"))] * 6 + [("2025-01-30T00:00:00Z", None)])
    os.utime(path, (1738281600, 1738281600))
    assert main(["report", str(tmp_path), "--days", "30", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)[0]
    assert result["steps"] == 1 and not result["findings"]


def test_undated_steps_fall_back_to_file_time(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("spendtrace.cli.time.time", lambda: 1738281600)
    path = tmp_path / "steps.jsonl"
    path.write_text(json.dumps({"index": 0, "actions": [], "usd": 0.25}))
    os.utime(path, (1, 1))
    assert main(["report", str(path), "--days", "30"]) == 1
    os.utime(path, (1738281600, 1738281600))
    assert main(["report", str(path), "--days", "30"]) == 0


def test_codex_shell_heredoc_and_patch(tmp_path):
    command = """python3 - <<'PY'
Path('result.txt').write_text('ok')
PY"""
    calls = [(None, wrapped("await tools.exec_command({cmd:" + json.dumps(command) + "})")),
             (None, {"type": "custom_tool_call", "name": "apply_patch",
                     "input": "*** Add File: output.py\n+x = 1\n*** End Patch"})]
    s = rollout(tmp_path / "writes.jsonl", calls)
    assert [step.actions[0].target for step in s.steps] == ["result.txt", "output.py"]


@pytest.mark.parametrize("model,expected", [
    ("gpt-6.3-astra", 22), ("gpt-6.2-astra", 22), ("gpt-6.2-sol", 5.5),
    ("gpt-6.1-terra", 2.75), ("gpt-6-luna", 0.275),
])
def test_openai_standard_long_rates(model, expected):
    assert prices.cost(prices.PRICES, model, 1_000_000, 100_000) == pytest.approx(expected)
