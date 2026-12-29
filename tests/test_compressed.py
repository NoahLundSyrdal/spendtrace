import json
import os
from pathlib import Path

import pytest

from spendtrace import readers
from spendtrace.cli import main
from spendtrace.readers.streams import zstd


def archive(path, rows):
    data = "\n".join(map(json.dumps, rows)).encode()
    path.write_bytes(zstd.compress(data))
    return path


def usage(stamp=None):
    return {"type": "token_usage_record", "timestamp": stamp,
            "payload": {"model": "gpt-4.1-mini", "usage": {"input_tokens": 200, "output_tokens": 10}}}


META = {"type": "session_meta", "payload": {}}


def test_codex_fixture_parity_and_concatenated_frames(tmp_path, capsys):
    plain = tmp_path / "rollout.jsonl"
    plain.write_bytes((Path(__file__).parent / "fixtures/codex-rollout.jsonl").read_bytes())
    compressed = tmp_path / "rollout.jsonl.zst"
    raw = plain.read_bytes()
    compressed.write_bytes(zstd.compress(raw[:100]) + zstd.compress(raw[100:]))
    assert readers.sniff(compressed) == "codex"
    assert readers.read(plain) == readers.read(compressed)
    for cmd in ("report", "replay"):
        assert main([cmd, str(plain), "--json"]) == 0
        expected = json.loads(capsys.readouterr().out)
        for paths in ([compressed], [tmp_path], [compressed, plain], [plain, compressed]):
            assert main([cmd, *map(str, paths), "--json"]) == 0
            assert json.loads(capsys.readouterr().out) == expected
    assert main(["convert", str(compressed), "--out", str(tmp_path / "out")]) == 0
    assert readers.read(tmp_path / "out/rollout.steps.jsonl").steps == readers.read(plain).steps


def test_plain_copy_preferred_even_if_archive_is_stale(tmp_path, capsys):
    archive(tmp_path / "log.jsonl.zst", [META, usage()])
    (tmp_path / "log.jsonl").write_text("\n".join(map(json.dumps, [META, usage(), usage()])))
    assert main([str(tmp_path), "--json"]) == 0
    assert [s["steps"] for s in json.loads(capsys.readouterr().out)] == [2]


def test_default_discovery_and_call_window(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr("spendtrace.cli.time.time", lambda: 1738281600)
    for i, folder in enumerate(("sessions/2025/01", "archived_sessions")):
        d = tmp_path / folder
        d.mkdir(parents=True)
        p = archive(d / f"log{i}.jsonl.zst", [META, usage("2024-12-01T00:00:00Z"),
                    usage("2025-01-01T00:00:00Z"), usage("2025-02-01T00:00:00Z")])
        os.utime(p, (1, 1))
    assert main(["--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert sorted((s["session"], s["steps"]) for s in rows) == [("log0", 1), ("log1", 1)]


def test_malformed_archive_warns_in_scan_and_fails_explicitly(tmp_path, capsys):
    archive(tmp_path / "valid.jsonl.zst", [META, usage()])
    bad = tmp_path / "broken.jsonl.zst"
    bad.write_bytes(b"bad frame")
    assert main([str(tmp_path), "--json"]) == 0
    out = capsys.readouterr()
    assert "broken.jsonl.zst" in out.err and len(json.loads(out.out)) == 1
    with pytest.raises(SystemExit) as exc:
        main([str(bad)])
    assert exc.value.code == 2


def test_compressed_aws_poll_and_followup(tmp_path, capsys):
    rows = [META]
    def add(name, args, output):
        cid = str(len(rows))
        rows.extend([{"type": "response_item", "payload": {"type": "function_call", "name": name,
                     "call_id": cid, "arguments": json.dumps(args)}}, usage(),
                     {"type": "response_item", "payload": {"type": "function_call_output",
                      "call_id": cid, "output": output}}])
    add("exec_command", {"cmd": "echo start > state"}, "ok")
    for _ in range(5):
        add("sleep", {"duration_ms": 60000}, "ok")
        add("exec", {"code": "await eval(load('checkauth'))()"}, "waiting for AWS login")
    rows.append({"type": "event_msg", "payload": {"type": "user_message"}})
    add("exec", {"code": "await eval(load('checkauth'))()"}, "signed in")
    p = archive(tmp_path / "aws.jsonl.zst", rows)
    assert main([str(p), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)[0]
    assert report["wasted_usd"] == 0 and report["monitoring_usd"] > 0
    assert report["follow_up_count"] == 1
