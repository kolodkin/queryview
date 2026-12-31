"""One-off: rewrite the dashboard files written before `sql` became `query`
(and `options_sql` became `options_query`) under the new keys, without a
commit: the next Save commits them. Run it with QueryView stopped, from the folder (and
DATA_DIR) the server uses: `python -m queryview.migrations.upgrade_query_keys`.
Docs: docs/specs/storage.md, "Renamed keys"."""

from __future__ import annotations

import asyncio

from dotenv import load_dotenv

from ..gitsync import upgrade_all_legacy


def main() -> None:
    load_dotenv(".env")
    for workspace, outcome in asyncio.run(upgrade_all_legacy()).items():
        for name, result in outcome.items():
            print(f"{workspace}: {name}: {result}")


if __name__ == "__main__":
    main()
