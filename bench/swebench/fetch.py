"""Download public SWE-bench Verified data into the current directory."""

import concurrent.futures
import json
import re
import subprocess
from pathlib import Path

RUN = "20260217_mini-v2.0.0_claude-4-5-sonnet-high"
REV = "40f164d5b8f1d249bf95a6df8b74b577fd8e519d"


def download(url, path):
    if path.is_file():
        return
    temp = path.with_suffix(".part")
    subprocess.run(
        ["curl", "-fsS", "--retry", "3", "--max-time", "90", url, "-o", str(temp)],
        check=True,
    )
    json.loads(temp.read_bytes())
    temp.replace(path)


def fetch(key):
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", key):
        raise ValueError(key)
    url = f"https://swe-bench-submissions.s3.amazonaws.com/bash-only/{RUN}/trajs/{key}/{key}.traj.json"
    download(url, Path("raw", key + ".json"))


if __name__ == "__main__":
    Path("raw").mkdir(exist_ok=True)
    scores = Path("scores.json")
    download(
        f"https://raw.githubusercontent.com/SWE-bench/experiments/{REV}/evaluation/verified/{RUN}/per_instance_details.json",
        scores,
    )
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        list(pool.map(fetch, json.loads(scores.read_bytes())))
