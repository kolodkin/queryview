"""Tie every test to the doc statement it proves by the statement's tags.

A doc marks a statement with a hidden `<!-- req: tag 1, tag 2 -->`, optionally with
`: short description` after the tags; the tags are its ID. A test names them as written, `// req: tag 1, tag 2` or `# req: tag 1, tag 2`, one statement a line. A
statement whose tags start another's needs no test of its own.
The rules live in the `devpowers:vmodel` skill and its project extension,
`.claude/skills/vmodel/SKILL.md`. Errors (bad, duplicate,
unknown or unproven IDs; undocumented unit modules) always fail; gaps (untagged
docs and tests) fail only with `--strict`, which the pre-commit hook passes.
Standard library only.
"""

import argparse
import ast
import re
import sys
from dataclasses import dataclass
from pathlib import Path

# Architecture and design share a page per topic and one test location.
LAYERS = {"user_guide": "acceptance", "spec": "system/integration"}
PAGES = {"user_guide": "user_guide/**/*.md", "spec": "*_spec.md"}  # under docs/
# Two tags or more; the marker sits anywhere in its bullet, paragraph or table row.
TAGS = r"[a-z0-9][a-z0-9 -]*(?:, [a-z0-9][a-z0-9 -]*)+"
ID_RE = re.compile(TAGS)
STATEMENT_RE = re.compile(r"<!--\s*req:\s*(.*?)\s*-->")
MARKER_RE = re.compile(r"^\s*(?://|#)\s*req:\s*(.*?)\s*$")
# Guide pages no test here can prove (running the image); exempt from the untagged-page gap.
UNTESTED = {"user_guide/docker.md", "user_guide/viewer_server_docker.md"}


@dataclass
class Report:
    errors: list[str]
    gaps: list[str]
    matrix: dict[str, dict[str, list[str]]]  # layer -> ID -> test files naming it


def named_id(line: str) -> str | None:
    m = MARKER_RE.match(line)
    return m.group(1) if m else None


def statement_ids(line: str) -> list[str]:
    """The tags of each marker on a doc's line, without its description."""
    return [m.split(":")[0].rstrip() for m in STATEMENT_RE.findall(line)]


def _read(path: Path) -> str:
    return path.read_text(errors="replace")


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _has_leading_doc(module: Path) -> bool:
    text = _read(module)
    if module.suffix == ".py":
        try:
            return bool(ast.get_docstring(ast.parse(text)))
        except SyntaxError:
            return False
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    return first.startswith(("//", "/*"))


def _paired_module(test: Path) -> Path | None:
    if test.suffix == ".py":
        stem = test.stem.removeprefix("test_")
        names = [stem + ".py", f"__{stem}__.py"]  # test_main.py also proves __main__.py
    else:
        stem = test.name.split(".test.")[0]
        names = [stem + ".ts", stem + ".tsx"]
    return next((m for n in names if (m := test.with_name(n)).is_file()), None)


# Per layer: whether a test file proves its IDs, and where the error says to look.
PROOF = {
    "user_guide": (lambda t: t.startswith("e2e/"), "e2e/"),
    "spec": (lambda t: not t.startswith("e2e/"), "backend/ or frontend/"),
}


def _definitions(root: Path, report: Report) -> tuple[dict[str, str], set[str]]:
    """The page of each ID, and the IDs with others below them."""
    defined: dict[str, str] = {}
    for layer, pages in PAGES.items():
        for page in sorted((root / "docs").glob(pages)):
            rel = _rel(root, page)
            fenced, tagged = False, False
            for n, line in enumerate(_read(page).splitlines(), 1):
                if line.lstrip().startswith("```"):
                    fenced = not fenced
                if fenced:
                    continue
                for id_ in statement_ids(line):
                    tagged = True
                    if not ID_RE.fullmatch(id_):
                        report.errors.append(f"{rel}:{n}: malformed tags {id_!r}, two or more in lowercase")
                    elif id_ in defined:
                        report.errors.append(f"{rel}:{n}: {id_!r} defined twice (first in {defined[id_]})")
                    else:
                        defined[id_] = rel
                        report.matrix[layer][id_] = []
            if not tagged and _rel(root / "docs", page) not in UNTESTED:
                report.gaps.append(f"{rel}: no tagged statement")
    parents = {i for i in defined if any(j.startswith(i + ", ") for j in defined)}
    return defined, parents


def _test_files(root: Path) -> list[Path]:
    found = list((root / "e2e").rglob("*.spec.ts"))
    for base in ("backend/queryview", "scripts"):
        found += (root / base).rglob("test_*.py")
    found += (p for p in (root / "frontend/src").rglob("*.test.ts*") if p.suffix in (".ts", ".tsx"))
    return sorted(found)


def check(root: Path) -> Report:
    report = Report([], [], {layer: {} for layer in LAYERS})
    defined, parents = _definitions(root, report)
    layer_of = {id_: layer for layer, ids in report.matrix.items() for id_ in ids}
    for path in _test_files(root):
        rel = _rel(root, path)
        ids, marked = [], False
        for n, line in enumerate(_read(path).splitlines(), 1):
            if (id_ := named_id(line)) is None:
                continue
            marked = True
            if not ID_RE.fullmatch(id_):
                report.errors.append(f"{rel}:{n}: malformed tags {id_!r}, write them as the doc does")
            elif id_ not in defined:
                report.errors.append(f"{rel}:{n}: no doc defines {id_!r}")
            else:
                ids.append(id_)
                files = report.matrix[layer_of[id_]][id_]
                if rel not in files:
                    files.append(rel)
        if rel.startswith("e2e/"):
            if not marked:
                report.gaps.append(f"{rel}: no `req:` line")
        elif not any(layer_of[i] == "spec" for i in ids):
            module = _paired_module(path)
            if module is None:
                report.gaps.append(f"{rel}: unit test with no module of the same name beside it")
            elif not _has_leading_doc(module):
                report.errors.append(f"{_rel(root, module)}: module has no docstring or leading comment")
    for layer, ids in report.matrix.items():
        for id_, tests in ids.items():
            proves, where = PROOF[layer]
            if id_ not in parents and not any(proves(t) for t in tests):
                report.errors.append(f"{defined[id_]}: {id_!r} has no test in {where}")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Tie tests to doc statements by their tags.")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--strict", action="store_true", help="fail on gaps too")
    args = ap.parse_args(argv)
    if not (args.root / "docs").is_dir():
        print(f"error: {args.root} has no docs/ directory", file=sys.stderr)
        return 2
    report = check(args.root)
    for layer, ids in report.matrix.items():
        print(f"{layer} ({LAYERS[layer]}): {len(ids)} IDs")
        for id_, tests in ids.items():
            print(f"  {id_}: {', '.join(tests) or '-'}")
    for g in report.gaps:
        print(f"gap: {g}")
    for e in report.errors:  # last, so a failing hook ends on them
        print(f"error: {e}")
    return 1 if report.errors or (args.strict and report.gaps) else 0


if __name__ == "__main__":
    sys.exit(main())
