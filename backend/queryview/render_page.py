"""The HTML page `queryview render` writes: sections of results around the
dashboard's widget bundle (docs/specs/render.md, "The page")."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path
from typing import NamedTuple

from .drivers.base import QueryRows
from .serving import static_root

_HOST = Path(__file__).with_name("render_host.js")
_POLICY = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:"
)
_STYLE = """
body{background:#0b1220;color:#e2e8f0;font:14px system-ui,sans-serif;margin:16px;color-scheme:dark}
h2{font:600 13px ui-monospace,monospace;white-space:pre-wrap;overflow-wrap:anywhere;margin:24px 0 8px}
p{margin:8px 0;color:#94a3b8;white-space:pre-wrap;overflow-wrap:anywhere}
p.error{color:#fca5a5}
"""


class Section(NamedTuple):
    """One statement or table: its heading, then whichever of these it has."""

    title: str
    rows: QueryRows | None = None
    note: str | None = None
    error: str | None = None


def page(title: str, sections: list[Section]) -> str:
    """The document. FileNotFoundError when the frontend was not built."""
    bundle = (static_root() / "widgets.js").read_text(encoding="utf-8")
    grids = {
        f"q{i}": {"meta": [c._asdict() for c in s.rows.meta], "data": s.rows.data}
        for i, s in enumerate(sections)
        if s.rows is not None
    }
    # No `<` at all in the JSON, so no cell can close its script.
    data = json.dumps(grids).replace("<", "\\u003c")
    # The same two strings cut the bundle short; in its JavaScript they sit in string literals.
    bundle = bundle.replace("</script", "<\\/script").replace("<!--", "<\\!--")
    body = "\n".join(_section(f"q{i}", s) for i, s in enumerate(sections))
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{_POLICY}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<style>{_STYLE}</style>
</head>
<body>
<script type="application/json" id="qv-data">{data}</script>
<script>{_HOST.read_text(encoding="utf-8")}</script>
{body}
<script>{bundle}</script>
</body>
</html>
"""


def _section(query: str, s: Section) -> str:
    parts = [f"<h2>{escape(s.title)}</h2>"]
    if s.error is not None:
        parts.append(f'<p class="error">{escape(s.error)}</p>')
    if s.note is not None:
        parts.append(f"<p>{escape(s.note)}</p>")
    if s.rows is not None:
        parts.append(f'<qv-select-view query="{query}" limit="100"></qv-select-view>')
    return "\n".join(parts)
