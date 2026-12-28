#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pyarrow==27.0.0"]
# ///
"""Let several processes write to one Delta table, stop some of them halfway, and check that no commit is lost,
doubled or half there."""

import argparse
import collections
import json
import pathlib
import random
import subprocess
import tempfile
import time

import pyarrow.parquet as pq

ROOT = pathlib.Path(__file__).resolve().parents[2]
PROGRAM = ROOT / "build/delta-rows"
APPENDERS, OVERWRITERS, COMMITS = 6, 2, 25


def new_table(folder: pathlib.Path) -> None:
    schema = {"type": "struct", "fields": [{"name": n, "type": "long", "nullable": True, "metadata": {}} for n in ("writer", "number")]}
    actions = [
        {"commitInfo": {"timestamp": 0, "inCommitTimestamp": 1}},
        {"protocol": {"minReaderVersion": 1, "minWriterVersion": 7, "writerFeatures": ["inCommitTimestamp"]}},
        {
            "metaData": {
                "id": "t",
                "format": {"provider": "parquet", "options": {}},
                "schemaString": json.dumps(schema),
                "partitionColumns": [],
                "configuration": {"delta.enableInCommitTimestamps": "true", "delta.checkpointInterval": "7"},
            }
        },
    ]
    log = folder / "_delta_log"
    log.mkdir()
    (log / f"{0:020}.json").write_text("".join(json.dumps(a) + "\n" for a in actions))


def check(folder: pathlib.Path, reported: dict[int, tuple[int, int]]) -> str:
    """Replays the log without Plasma and compares it with what the writers reported and what Plasma reads."""
    log = folder / "_delta_log"
    commits = sorted(log.glob("*[0-9].json"))
    assert [int(c.stem) for c in commits] == list(range(len(commits))), "a version is missing"
    active: dict[str, tuple[int, int]] = {}
    written, transactions, before = set(), set(), 0
    states = [frozenset(active)]
    for commit in commits:
        actions = [json.loads(line) for line in commit.read_text().splitlines()]
        info = actions[0]["commitInfo"]
        assert info["inCommitTimestamp"] > before, f"{commit.name} is not later than the commit before it"
        before = info["inCommitTimestamp"]
        if commit is commits[0]:
            continue
        assert info["txnId"] not in transactions, "a commit is there twice"
        transactions.add(info["txnId"])
        removed = [a["remove"]["path"] for a in actions if "remove" in a]
        added = [a["add"] for a in actions if "add" in a]
        for path in removed:
            del active[path]
        if info["operationParameters"]["mode"] == "Overwrite":
            assert not active, f"{commit.name} left files that it did not know about"
        assert len(added) == 1, f"{commit.name} adds {len(added)} files"
        file = folder / added[0]["path"]
        assert file.stat().st_size == added[0]["size"], f"{file.name} is not complete"
        [row] = pq.read_table(file).to_pylist()
        row = (row["writer"], row["number"])
        assert row not in written, f"the row {row} is there twice"
        written.add(row)
        active[added[0]["path"]] = row
        version = int(commit.stem)
        assert reported.pop(version, row) == row, f"version {version} is of another writer than it was told"
        states.append(frozenset(active))
    assert not reported, f"the versions {sorted(reported)} were reported and are not in the log"
    for checkpoint in log.glob("*.checkpoint.parquet"):
        paths = [a["path"] for a in pq.read_table(checkpoint)["add"].to_pylist() if a]
        assert sorted(paths) == sorted(states[int(checkpoint.name[:20])]), f"{checkpoint.name} has other files than the log"
    output = subprocess.run([PROGRAM, "read", folder], capture_output=True, text=True, check=True).stdout
    rows = [tuple(json.loads(line)) for line in output.splitlines()[1:]]
    assert collections.Counter(rows) == collections.Counter(active.values()), "Plasma reads other rows than the log has"
    return f"{len(commits)} versions, {len(active)} files"


def race(seed: int, stops: bool) -> str:
    choose = random.Random(seed)
    with tempfile.TemporaryDirectory() as name:
        folder = pathlib.Path(name)
        new_table(folder)
        writers = [("append" if i < APPENDERS else "overwrite", i) for i in range(APPENDERS + OVERWRITERS)]
        running = [subprocess.Popen([PROGRAM, mode, folder, str(i), str(COMMITS)], stdout=subprocess.PIPE, text=True) for mode, i in writers]
        killed = choose.sample(running, len(running) // 2) if stops else []
        for process in killed:
            time.sleep(choose.random() * 0.02)
            process.kill()
        reported = {}
        for process in running:
            for line in process.communicate(timeout=300)[0].splitlines():
                version, writer, number = map(int, line.split())
                assert version not in reported, f"two writers got version {version}"
                reported[version] = (writer, number)
            assert process in killed or process.returncode == 0, f"a writer ended with {process.returncode}"
        if not stops:
            assert len(reported) == len(writers) * COMMITS
        return check(folder, reported)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=10)
    rounds = parser.parse_args().rounds
    PROGRAM.parent.mkdir(exist_ok=True)
    subprocess.run(["blood", "build", "plasma.tests.delta.main", "-o", PROGRAM], cwd=ROOT, check=True)
    for seed in range(rounds):
        stops = seed % 2 == 1
        print(f"round {seed}, {'some writers are killed' if stops else 'all writers finish'}: {race(seed, stops)}", flush=True)


if __name__ == "__main__":
    main()
