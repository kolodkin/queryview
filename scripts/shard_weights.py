"""Refit the e2e shard weights to how long the tests take.

Reads Playwright blob reports from `<reports>/<run id>/**/*.zip` and rewrites the
weights file (`59:64:81`, a test count per shard) when that shortens the longest
shard by more than a tenth. A test's time is its median over all the runs, since a
slow CI runner slows every test in its shard. Test order comes from the newest run:
Playwright cuts its ordered test list into shards. Standard library only.
"""

import json
import sys
import zipfile
from collections import defaultdict
from collections.abc import Iterator
from itertools import accumulate, combinations, pairwise
from pathlib import Path
from statistics import median

MIN_RUNS = 3
MIN_GAIN = 1.1


def split(times: list[float], shards: int) -> list[int]:
    """Test counts per shard that make the longest shard shortest."""
    # shortcut: tries every cut, slow from 5 shards on; use dynamic programming then.
    cuts = combinations(range(1, len(times)), shards - 1)
    total = list(accumulate(times, initial=0))
    ends = min(((0, *c, len(times)) for c in cuts), key=lambda e: max(total[b] - total[a] for a, b in pairwise(e)))
    return [b - a for a, b in pairwise(ends)]


def shard_sizes(weights: list[int], tests: int) -> list[int]:
    """Test counts Playwright gives each shard (its `filterForShard`)."""
    sizes = [w * tests // sum(weights) for w in weights]
    left = tests - sum(sizes)
    return [s + (i < left) for i, s in enumerate(sizes)]


def shard_times(times: list[float], sizes: list[int]) -> list[float]:
    return [sum(times[a:b]) for a, b in pairwise(accumulate(sizes, initial=0))]


def _test_ids(suite: dict) -> Iterator[str]:
    for entry in suite["entries"]:
        if "testId" in entry:
            yield entry["testId"]
        else:
            yield from _test_ids(entry)


def _events(path: Path) -> list[dict]:
    with zipfile.ZipFile(path) as z:
        return [json.loads(line) for line in z.read("report.jsonl").splitlines()]


def main(argv: list[str]) -> None:
    reports, weights_file = Path(argv[0]), Path(argv[1])
    runs = sorted((d for d in reports.iterdir() if any(d.rglob("*.zip"))), key=lambda d: int(d.name))
    if len(runs) < MIN_RUNS:
        print(f"Weights kept: {len(runs)} runs with timings, {MIN_RUNS} needed.")
        return

    durations: dict[str, list[int]] = defaultdict(list)
    newest: dict[int, list[str]] = {}  # shard -> its test IDs in order
    total = 0
    for run in runs:
        for path in run.rglob("*.zip"):
            ids: list[str] = []
            shard = 0
            for event in _events(path):
                params = event.get("params", {})
                if event["method"] == "onBlobReportMetadata":
                    shard, total = params["shard"]["current"], params["shard"]["total"]
                elif event["method"] == "onProject":
                    ids += [i for suite in params["project"]["suites"] for i in _test_ids(suite)]
                elif event["method"] == "onTestEnd":
                    test, result = params["test"], params["result"]
                    if result["status"] == test["expectedStatus"] != "skipped":
                        durations[test["testId"]].append(result["duration"])
            if run == runs[-1]:
                newest[shard] = ids
    if sorted(newest) != list(range(1, total + 1)):
        sys.exit(f"run {runs[-1].name} has reports for shards {sorted(newest)} of {total}")

    # Skipped tests have no time, and Playwright does not count them.
    times = [median(durations[i]) for shard in sorted(newest) for i in newest[shard] if i in durations]
    old = [int(w) for w in weights_file.read_text().split(":")]
    new = split(times, len(old))
    old_times, new_times = (shard_times(times, shard_sizes(w, len(times))) for w in (old, new))

    def show(weights: list[int], ms: list[float]) -> str:
        return f"`{':'.join(map(str, weights))}` ({', '.join(f'{t / 1000:.0f}s' for t in ms)})"

    comparison = f"now {show(old, old_times)}, best {show(new, new_times)}"
    note = f"Test time per shard, summed over its workers, median of {len(runs)} runs: {comparison}."
    if max(old_times) <= MIN_GAIN * max(new_times):
        print(f"Weights kept. {note}")
        return
    weights_file.write_text(":".join(map(str, new)) + "\n")
    print(f"Weights changed. {note}")


if __name__ == "__main__":
    main(sys.argv[1:])
