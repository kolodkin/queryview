"""One-off: rewrite the dashboards stored before `sql` became `query` (and
`options_sql` became `options_query`) under the new keys, pushing each rewrite
in a synced workspace. Run it with QueryView stopped, from the folder (and
DATA_DIR) the server uses: `python -m queryview.migrations.upgrade_query_keys`.
Docs: docs/user_guide/gitsync.md, "Upgrading dashboards to the query key"."""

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
