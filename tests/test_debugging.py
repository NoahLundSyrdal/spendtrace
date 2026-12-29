import pytest

from spendtrace import detect, guard
from spendtrace.model import Session, Step
from spendtrace.readers import shell


def run(commands):
    return Session("debug", [Step(i, actions=shell.actions(cmd), usd=1) for i, cmd in enumerate(commands)])


@pytest.mark.parametrize("cmd", [
    "cd repo && python tests/runtests.py module.TestCase 2>&1 | tail -10",
    "python3 /tmp/test_regression.py", "uv run python3.13 client_test.py",
    "python test.py", "python run_tests.py",
])
def test_direct_test_scripts_are_validation(cmd):
    session = run(["echo edit > src.py"] + [cmd] * 6)
    assert [(f.kind, f.steps) for f in detect.analyse(session)] == [("validation", 6)]
    assert guard.replay(session, idle=2, repeats=2)["stop_step"] is None


@pytest.mark.parametrize("cmd", [
    "cat test_api.py", "python test_data.py && git push", "python contest.py",
    "python test_tool.py > tracked.txt", "python -c 'print(1)'",
])
def test_incidental_test_names_and_mixed_work(cmd):
    assert not run([cmd]).steps[0].activity


def test_rechecking_a_reverted_configuration_is_not_a_loop():
    checks = ["grep link index.html", "cat output", "sed -n '1,10p' module.py"]
    commands = []
    for mode in ("a", "b", "a"):
        commands += [f"echo {mode} > config"] + checks
    session = run(commands)
    assert not detect.analyse(session)
    assert guard.replay(session, repeats=2, idle=None)["stop_step"] is None
    findings = detect.analyse(run(commands + checks))
    assert [(f.kind, f.indexes) for f in findings] == [("loop", [12, 13, 14])]


def test_failed_edit_cannot_erase_loop_evidence():
    session = run(["cat file", "echo x > file"] + ["cat file"] * 3)
    session.steps[1].failed = True
    assert detect.analyse(session)[0].indexes == [2, 3, 4]


def test_public_adapter_keeps_costs_and_matches_out_of_order_results():
    measure = pytest.importorskip("bench.swebench.measure")
    usage = dict(prompt_tokens=100, completion_tokens=5, cache_read_input_tokens=60,
                 cache_creation_input_tokens=10)
    messages = []
    for cid in ("one", "two"):
        messages.append(dict(role="assistant", extra=dict(
            cost=0.25, response=dict(model="example", usage=usage),
            actions=[dict(command="cat src", tool_call_id=cid)])))
    for cid, rc in [("two", 1), ("one", 0)]:
        messages.append(dict(role="tool", tool_call_id=cid, extra=dict(returncode=rc, raw_output="data")))
    s = measure.convert(dict(messages=messages, instance_id="sample"))
    assert s.usd == 0.5
    assert s.steps[0].in_tokens == 30
    assert [x.failed for x in s.steps] == [False, True]
    assert s.steps[0].repeat_key != s.steps[1].repeat_key


def test_opaque_poll_after_wait_preserves_explicit_failure_detection():
    from spendtrace.model import Action, OTHER
    session = run(["echo x > file"] + ["sleep 60", "placeholder"] * 5)
    for step in session.steps[2::2]:
        step.actions = [Action(OTHER, "exec", "query")]
        step.repeat_key = "unchanged"
    assert not [f for f in detect.analyse(session) if f.kind in detect.CONFIRMED]
    for step in session.steps[2::2]:
        step.failed = True
    assert [f.first for f in detect.analyse(session) if f.kind == "retry"] == [4, 6, 8, 10]
