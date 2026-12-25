"""Gracefully stop a Project Zomboid dedicated server via localhost RCON."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from rcon import RconClient, RconError, read_secret


def main() -> None:
    cfg = json.loads(Path(os.environ["PZ_CONFIG"]).read_text(encoding="utf-8"))
    server = cfg["serverName"]
    rcon_pw_file = cfg.get("rconPasswordFile")
    if not cfg.get("gracefulStop", True) or not rcon_pw_file:
        return

    try:
        password = read_secret(rcon_pw_file)
    except OSError as exc:
        print(f"nix-project-zomboid ({server}): cannot read RCON password: {exc}", file=sys.stderr)
        return

    port = int(cfg["rconPort"])
    try:
        with RconClient("127.0.0.1", port, password, timeout=15.0) as client:
            print(f"nix-project-zomboid ({server}): sending RCON save", file=sys.stderr, flush=True)
            client.command("save")
            print(f"nix-project-zomboid ({server}): sending RCON quit", file=sys.stderr, flush=True)
            try:
                client.command("quit")
            except RconError:
                # Server may close the socket immediately upon receiving quit.
                pass
    except (OSError, RconError) as exc:
        print(
            f"nix-project-zomboid ({server}): RCON graceful stop skipped ({exc}); "
            "falling back to systemd signal",
            file=sys.stderr,
            flush=True,
        )


if __name__ == "__main__":
    main()
