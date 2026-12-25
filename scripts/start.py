"""Launch the Project Zomboid dedicated server.

On the very first start (when Zomboid/db/<serverName>.db does not exist yet),
PZ prompts twice on stdin for the built-in admin account password. We pipe the
0600 answers file prepared by prestart.py into stdin only on that first run,
then exec start-server.sh directly so systemd supervises the server process.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def main() -> None:
    cfg = json.loads(Path(os.environ["PZ_CONFIG"]).read_text(encoding="utf-8"))
    data_dir = Path(cfg["dataDir"])
    start_script = data_dir / "start-server.sh"
    if not start_script.exists():
        raise FileNotFoundError(f"start-server.sh not found at {start_script}")

    argv = [
        str(start_script),
        "-servername",
        cfg["serverName"],
        "-adminusername",
        cfg["adminUsername"],
        *cfg["extraArgs"],
    ]

    world_db = Path(cfg["paths"]["worldDb"])
    admin_answers = Path(cfg["paths"]["adminAnswers"])

    if not world_db.exists() and admin_answers.exists():
        print(
            f"nix-project-zomboid ({cfg['serverName']}): first start detected; "
            f"bootstrapping admin user '{cfg['adminUsername']}' via stdin",
            file=sys.stderr,
            flush=True,
        )
        fd = os.open(admin_answers, os.O_RDONLY)
        os.dup2(fd, 0)
        os.close(fd)

    os.chdir(data_dir)
    os.execv(str(start_script), argv)


if __name__ == "__main__":
    main()
