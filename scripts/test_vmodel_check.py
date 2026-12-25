"""Tests for vmodel_check: each rule is exercised on a throwaway repo tree."""

from collections.abc import Mapping
from pathlib import Path

from vmodel_check import check, main, named_id, statement_ids

PAGE = "- A param change re-runs. <!-- req: dash, rerun -->\n"
SPEC = "// req: dash, rerun\ntest('x', () => {})\n"


def repo(tmp_path: Path, files: Mapping[str, str | bytes]) -> Path:
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
    return tmp_path


def test_named_id():
    assert named_id("  // req: a, next tick") == "a, next tick"
    assert named_id("# req: b, z") == "b, z"
    assert named_id("<!-- req: a, x -->") is None
    assert named_id("# required: nothing") is None


def test_tied_repo_is_clean(tmp_path):
    r = check(repo(tmp_path, {"docs/user_guide/dash.md": PAGE, "e2e/dash.spec.ts": SPEC}))
    assert r.errors == [] and r.matrix["user_guide"] == {"dash, rerun": ["e2e/dash.spec.ts"]}


def test_duplicate_id(tmp_path):
    r = check(repo(tmp_path, {"docs/user_guide/dash.md": PAGE + PAGE, "e2e/dash.spec.ts": SPEC}))
    assert any("defined twice" in e for e in r.errors)


def test_unknown_id_in_test(tmp_path):
    r = check(repo(tmp_path, {"e2e/dash.spec.ts": SPEC}))
    assert any("no doc defines" in e for e in r.errors)


def test_a_marker_with_one_tag_is_malformed(tmp_path):
    for tags in ("rerun", "Dash, Rerun"):
        r = check(repo(tmp_path, {"docs/user_guide/dash.md": f"A param change re-runs. <!-- req: {tags} -->\n"}))
        assert r.matrix["user_guide"] == {} and any(f"malformed tags '{tags}'" in e for e in r.errors)


def test_malformed_marker(tmp_path):
    r = check(
        repo(
            tmp_path,
            {"e2e/a.spec.ts": "// req: Dashboard Params\n", "backend/queryview/test_a.py": "# req: dashboard, x\n"},
        )
    )
    assert len(r.errors) == 2


def test_the_slash_spelling_is_malformed(tmp_path):
    files = {"docs/user_guide/dash.md": PAGE, "e2e/dash.spec.ts": "// req: dash/rerun\n"}
    assert any("malformed tags 'dash/rerun'" in e for e in check(repo(tmp_path, files)).errors)


def test_two_statements_take_two_lines(tmp_path):
    page = PAGE + "- Kept. <!-- req: dash, save -->\n"
    files = {"docs/user_guide/dash.md": page, "e2e/dash.spec.ts": "// req: dash, save\n" + SPEC}
    assert check(repo(tmp_path, files)).errors == []


def test_fenced_marker_defines_nothing(tmp_path):
    r = check(repo(tmp_path, {"docs/user_guide/dash.md": f"```\n{PAGE}```\n"}))
    assert r.errors == [] and r.matrix["user_guide"] == {}


def test_non_utf8_file_does_not_crash(tmp_path):
    assert check(repo(tmp_path, {"e2e/bad.spec.ts": b"\xff\xfe"})).errors == []


def test_user_guide_id_needs_a_browser_test(tmp_path):
    r = check(
        repo(
            tmp_path,
            {
                "docs/user_guide/dash.md": PAGE,
                "backend/queryview/dash.py": '"""Doc."""\n',
                "backend/queryview/test_dash.py": "# req: dash, rerun\n",
            },
        )
    )
    assert any("no test in e2e/" in e for e in r.errors)


def test_a_spec_in_a_subfolder_of_e2e_is_seen(tmp_path):
    r = check(repo(tmp_path, {"docs/user_guide/dash.md": PAGE, "e2e/dash/params.spec.ts": SPEC}))
    assert r.errors == []
    assert r.matrix["user_guide"] == {"dash, rerun": ["e2e/dash/params.spec.ts"]}
    r = check(repo(tmp_path, {"e2e/dash/untagged.spec.ts": "test('x', () => {})\n"}))
    assert any("e2e/dash/untagged.spec.ts" in g for g in r.gaps)


def test_layer_proof_locations(tmp_path):
    assert check(repo(tmp_path / "g", {"docs/user_guide/dash.md": PAGE, "e2e/dash.spec.ts": SPEC})).errors == []
    page = "- A pool. <!-- req: db, pool -->\n"
    files = {"docs/architecture/db.md": page, "e2e/dash.spec.ts": "// req: db, pool\n"}
    r = check(repo(tmp_path / "e2e", files))
    assert any("has no test in backend/ or frontend/" in e for e in r.errors)
    files = {"docs/architecture/db.md": page, "backend/queryview/test_api_db.py": "# req: db, pool\n"}
    r = check(repo(tmp_path / "py", files))
    assert r.errors == [] and not any("test_api_db" in g for g in r.gaps)
    files = {"docs/architecture/db.md": page, "frontend/src/core/x.test.ts": "// req: db, pool\n"}
    assert check(repo(tmp_path / "ts", files)).errors == []


def test_a_retired_designs_id_is_unknown(tmp_path):
    files = {"backend/queryview/test_x.py": "# req: designs, db, pool\n"}
    assert any("no doc defines 'designs, db, pool'" in e for e in check(repo(tmp_path, files)).errors)


def test_deployment_pages_need_no_id(tmp_path):
    files = {"docs/user_guide/docker.md": "Run it.\n", "docs/user_guide/viewer_server_docker.md": "Run it.\n"}
    assert check(repo(tmp_path, files)).gaps == []


def test_unit_file_pairs_by_name(tmp_path):
    r = check(
        repo(tmp_path, {"backend/queryview/test_sessions.py": "", "backend/queryview/sessions.py": '"""Doc."""\n'})
    )
    assert r.errors == [] and r.gaps == []
    r = check(repo(tmp_path, {"backend/queryview/sessions.py": "x = 1\n"}))
    assert any("sessions.py" in e for e in r.errors)
    files = {"frontend/src/core/rows.test.ts": "", "frontend/src/core/rows.tsx": "\n// Rows.\nexport {}\n"}
    assert not any("rows" in e for e in check(repo(tmp_path, files)).errors)
    files = {"frontend/src/core/rows.tsx": "export {}\n"}
    assert any("rows.tsx" in e for e in check(repo(tmp_path, files)).errors)
    r = check(repo(tmp_path, {"backend/queryview/test_api_db.py": ""}))
    assert any("test_api_db.py" in g for g in r.gaps) and not any("test_api_db.py" in e for e in r.errors)


def test_gaps(tmp_path):
    files = {
        "docs/user_guide/empty.md": "text\n",
        "e2e/x.spec.ts": "test('x', () => {})\n",
        "docs/future.md": "- Later. <!-- req: b, c -->\n",
        "docs/superpowers/specs/x.md": "- A plan. <!-- req: b, d -->\n",
    }
    r = check(repo(tmp_path, files))
    assert r.errors == []
    assert len(r.gaps) == 2 and any("empty.md" in g for g in r.gaps) and any("x.spec.ts" in g for g in r.gaps)


def test_untagged_repo_exits_zero(tmp_path):
    root = repo(tmp_path, {"docs/dashboard.md": "text\n", "e2e/app.spec.ts": "test('x', () => {})\n"})
    assert main(["--root", str(root)]) == 0
    assert main(["--root", str(root), "--strict"]) == 1


def test_an_error_fails_without_strict(tmp_path):
    assert main(["--root", str(repo(tmp_path, {"docs/user_guide/dash.md": "text\n", "e2e/dash.spec.ts": SPEC}))]) == 1


def test_errors_print_after_gaps(tmp_path, capsys):
    root = repo(tmp_path, {"docs/user_guide/empty.md": "text\n", "e2e/dash.spec.ts": SPEC})
    main(["--root", str(root)])
    lines = capsys.readouterr().out.splitlines()
    kinds = [ln.split(":")[0] for ln in lines if ln.startswith(("gap:", "error:"))]
    assert kinds == sorted(kinds, key=lambda k: k == "error") and "gap" in kinds and "error" in kinds


def test_a_root_without_docs_fails_with_one_line(tmp_path, capsys):
    assert main(["--root", str(tmp_path)]) != 0
    out = capsys.readouterr()
    assert out.out == "" and out.err.strip() == f"error: {tmp_path} has no docs/ directory"


def test_test_main_pairs_with_dunder_main(tmp_path):
    files = {"backend/queryview/test_main.py": "", "backend/queryview/__main__.py": '"""Doc."""\n'}
    r = check(repo(tmp_path, files))
    assert r.errors == [] and r.gaps == []


def test_a_decisions_page_is_an_untagged_page(tmp_path):
    gaps = check(repo(tmp_path, {"docs/architecture/decisions.md": "Why.\n"})).gaps
    assert gaps == ["docs/architecture/decisions.md: no tagged statement"]


def test_statement_ids():
    assert statement_ids("- It runs again. <!-- req: run, next tick -->") == ["run, next tick"]
    assert statement_ids("| CPU | 10 s <!-- req: run, cpu: 10 s of CPU --> |") == ["run, cpu"]
    assert statement_ids("One <!-- req: a, b --> and two. <!-- req: a, c -->") == ["a, b", "a, c"]
    assert statement_ids("- **run, next tick:** the older bold form.") == []


def test_a_tagged_statement_is_proved_by_its_layers_test(tmp_path):
    guide = {"docs/user_guide/run.md": "- It is kept. <!-- req: run, save -->\n"}
    spec, unit = "// req: run, save\n", "# req: run, save\n"
    r = check(repo(tmp_path / "e2e", {**guide, "e2e/run.spec.ts": spec}))
    assert r.errors == r.gaps == [] and r.matrix["user_guide"] == {"run, save": ["e2e/run.spec.ts"]}
    r = check(repo(tmp_path / "py", {**guide, "backend/queryview/test_api_run.py": unit}))
    assert any("'run, save' has no test in e2e/" in e for e in r.errors)
    arch = {"docs/architecture/run.md": "- It is kept. <!-- req: run, save -->\n"}
    r = check(repo(tmp_path / "arch", {**arch, "backend/queryview/test_api_run.py": unit}))
    assert r.errors == r.gaps == []


def test_a_statement_with_others_below_it_needs_no_test_of_its_own(tmp_path):
    files = {
        "docs/user_guide/run.md": "- It is kept. <!-- req: run, save -->\n- Not above it. <!-- req: run, saved -->\n",
        "docs/architecture/run.md": "- One row. <!-- req: run, save, row -->\n- In UTC. <!-- req: run, save, time -->\n",
        "backend/queryview/test_api_run.py": "# req: run, save, row\n",
    }
    errors = check(repo(tmp_path, files)).errors
    assert len(errors) == 2 and "'run, saved' has" in errors[0] and "'run, save, time' has" in errors[1]


def test_a_statement_stated_on_two_pages_is_defined_twice(tmp_path):
    files = {
        "docs/user_guide/run.md": "- A. <!-- req: run, next tick -->\n",
        "docs/architecture/run.md": "- B. <!-- req: run, next tick -->\n",
    }
    assert any("'run, next tick' defined twice" in e for e in check(repo(tmp_path, files)).errors)


def test_a_fenced_statement_defines_nothing(tmp_path):
    r = check(repo(tmp_path, {"docs/user_guide/run.md": "```\n- A. <!-- req: run, save -->\n```\n"}))
    assert r.matrix["user_guide"] == {}
