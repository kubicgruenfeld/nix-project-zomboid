"""Destructively wipe saved world data and world DB for an instance.

Invoked only manually via `systemctl start project-zomboid-<name>-wipe-world`.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path


def main() -> None:
    cfg = json.loads(Path(os.environ["PZ_CONFIG"]).read_text(encoding="utf-8"))
    server = cfg["serverName"]
    saves_dir = Path(cfg["paths"]["savesDir"])
    world_db = Path(cfg["paths"]["worldDb"])

    if saves_dir.exists():
        print(f"nix-project-zomboid ({server}): removing {saves_dir}", file=sys.stderr)
        shutil.rmtree(saves_dir)

    if world_db.exists():
        print(f"nix-project-zomboid ({server}): removing {world_db}", file=sys.stderr)
        world_db.unlink()

    print(f"nix-project-zomboid ({server}): world wipe complete", file=sys.stderr)


if __name__ == "__main__":
    main()
