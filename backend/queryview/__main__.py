"""The entry point: the `queryview` command and `python -m queryview`."""

from __future__ import annotations

import os
import sys

import uvicorn
from dotenv import load_dotenv

from . import export_env, render
from .env_connections import EnvConnectionError, read
from .serving import port_of, port_parser


def run(argv: list[str] | None = None) -> None:
    """Serve the app: with the built frontend, or the API alone beside a
    frontend dev server. A `.env` in the working folder fills in variables the
    shell left unset; a reloading server's workers inherit them.
    `queryview export-env <file>` writes the saved connections out instead, and
    `queryview render` a query's results."""
    argv = sys.argv[1:] if argv is None else argv
    load_dotenv(".env")
    if argv[:1] == ["export-env"]:
        sys.exit(export_env.main(argv[1:]))
    if argv[:1] == ["render"]:
        sys.exit(render.main(argv[1:]))
    parser = port_parser("queryview")
    parser.epilog = (
        "`queryview export-env FILE` writes the saved connections out as QV_CONNECTION_ variables. "
        "`queryview render --help`: query results as one HTML file."
    )
    parser.add_argument("--host", default="0.0.0.0", help="listen address (default: every interface)")
    parser.add_argument("--api-only", action="store_true", help="serve the API without the built frontend")
    parser.add_argument("--reload", action="store_true", help="restart on code changes (development)")
    args = parser.parse_args(argv)
    try:
        read(os.environ)  # the app registers them; a fault is reported here, before it serves
    except EnvConnectionError as e:
        parser.error(str(e))
    # Named, not built here: a reloading server re-imports its app by name.
    factory = "queryview.app:create_api_app" if args.api_only else "queryview.app:create_app"
    uvicorn.run(factory, factory=True, host=args.host, port=port_of(args), reload=args.reload)


if __name__ == "__main__":
    run()
