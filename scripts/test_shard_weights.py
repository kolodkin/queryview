"""Tests for shard_weights, on small blob reports written the way Playwright writes them."""

import json
import zipfile
from pathlib import Path

import pytest
from shard_weights import main, shard_sizes, split


def report(root: Path, run: int, shard: int, times: dict[str, int], total: int = 2, leg: str = "py3.11") -> None:
    """One shard's blob report; a test named `skip*` is a skipped one."""
    tests = [{"testId": t, "title": t} for t in times]
    events = [
        {"method": "onBlobReportMetadata", "params": {"shard": {"current": shard, "total": total}}},
        {"method": "onProject", "params": {"project": {"suites": [{"title": "a.spec.ts", "entries": tests}]}}},
    ]
    for t, ms in reversed(times.items()):  # tests end in any order
        status = "skipped" if t.startswith("skip") else "passed"
        result = {"status": status, "duration": ms}
        events.append(
            {"method": "onTestEnd", "params": {"test": {"testId": t, "expectedStatus": status}, "result": result}}
        )
    path = root / str(run) / f"blob-report-{leg}-{shard}" / f"report-{shard}.zip"
    path.parent.mkdir(parents=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("report.jsonl", "\n".join(map(json.dumps, events)))


def weights(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "weights.txt"
    path.write_text(text)
    return path


def test_split_minimizes_the_longest_shard():
    assert split([9, 1, 1, 1, 9], 3) == [1, 3, 1]


def test_shard_sizes_match_playwright():
    # Rounded down, the remainder going to the first shards.
    assert shard_sizes([59, 64, 81], 204) == [59, 64, 81]
    assert shard_sizes([1, 1, 1], 11) == [4, 4, 3]


def test_drifted_weights_are_rewritten(tmp_path):
    for run in (8, 9, 10):
        report(tmp_path / "r", run, 1, {"a": 90, "b": 10, "skip": 0})
        report(tmp_path / "r", run, 2, {"c": 10, "d": 10})
    path = weights(tmp_path, "2:2\n")
    main([str(tmp_path / "r"), str(path)])
    assert path.read_text() == "1:3\n"


def test_one_slow_runner_changes_nothing(tmp_path):
    for run in (8, 9, 10):
        slow = 5 if run == 10 else 1
        report(tmp_path / "r", run, 1, {"a": 10 * slow, "b": 10 * slow})
        report(tmp_path / "r", run, 2, {"c": 10, "d": 10})
    path = weights(tmp_path, "2:2\n")
    main([str(tmp_path / "r"), str(path)])
    assert path.read_text() == "2:2\n"


def test_small_gain_changes_nothing(tmp_path):
    for run in (8, 9, 10):
        report(tmp_path / "r", run, 1, {"a": 52, "b": 50})
        report(tmp_path / "r", run, 2, {"c": 2, "d": 96})
    path = weights(tmp_path, "3:1\n")
    main([str(tmp_path / "r"), str(path)])
    assert path.read_text() == "3:1\n"


def test_too_few_runs_change_nothing(tmp_path):
    report(tmp_path / "r", 9, 1, {"a": 90, "b": 10})
    report(tmp_path / "r", 9, 2, {"c": 10, "d": 10})
    path = weights(tmp_path, "2:2\n")
    main([str(tmp_path / "r"), str(path)])
    assert path.read_text() == "2:2\n"


def test_a_missing_shard_in_the_newest_run_fails(tmp_path):
    for run in (8, 9):
        report(tmp_path / "r", run, 1, {"a": 90})
        report(tmp_path / "r", run, 2, {"b": 10})
    report(tmp_path / "r", 10, 1, {"a": 90})
    with pytest.raises(SystemExit, match="shard"):
        main([str(tmp_path / "r"), str(weights(tmp_path, "1:1\n"))])
