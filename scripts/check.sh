#!/usr/bin/env bash
# Release check: run the tests, build the wheel, install it in a fresh environment outside the
# checkout and run the installed command on a sample log. Needs python3 with venv; no credentials.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
stage() { echo "== $1"; }

stage "build wheel"
python3 -m venv "$tmp/build"
"$tmp/build/bin/pip" install -q build pytest
(cd "$root" && "$tmp/build/bin/python" -m build -q --wheel --outdir "$tmp/dist" .)

stage "tests"
(cd "$root" && "$tmp/build/bin/pip" install -q "$tmp"/dist/*.whl && "$tmp/build/bin/python" -m pytest -q)

stage "install wheel in a fresh environment"
python3 -m venv "$tmp/use"
"$tmp/use/bin/pip" install -q "$tmp"/dist/*.whl

stage "run the installed command outside the checkout"
mkdir -p "$tmp/home/.codex/sessions"
cp "$root/tests/fixtures/codex-rollout.jsonl" "$tmp/home/.codex/sessions/rollout-sample.jsonl"
cd "$tmp"
HOME="$tmp/home" CODEX_HOME= "$tmp/use/bin/spendtrace" --days 0 --html "$tmp/report.html" > "$tmp/report.md"
grep -q "27 model calls" "$tmp/report.md"
test -s "$tmp/report.html"
"$tmp/use/bin/python" -c "import spendtrace, sys; sys.exit('source checkout imported' if '$root' in spendtrace.__file__ else 0)"
echo "ok: spendtrace $("$tmp/use/bin/spendtrace" --version)"
