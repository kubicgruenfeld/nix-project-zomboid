"""Scheduled update check with optional RCON countdown warnings."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from rcon import RconClient, RconError, read_secret


def format_duration(seconds: int) -> str:
    if seconds >= 60 and seconds % 60 == 0:
        minutes = seconds // 60
        return f"{minutes} minute" if minutes == 1 else f"{minutes} minutes"
    return f"{seconds} second" if seconds == 1 else f"{seconds} seconds"


def is_active(systemctl_bin: str, unit_name: str) -> bool:
    result = subprocess.run(
        [systemctl_bin, "is-active", "--quiet", f"{unit_name}.service"],
        check=False,
    )
    return result.returncode == 0


def broadcast_warnings(cfg: dict) -> None:
    rcon_pw_file = cfg.get("rconPasswordFile")
    warning_times = sorted({int(t) for t in cfg.get("restartWarningTimes", []) if int(t) > 0}, reverse=True)
    if not rcon_pw_file or not warning_times:
        return

    server = cfg["serverName"]
    port = int(cfg["rconPort"])
    template = cfg.get("restartWarningMessage", "Server restarting for updates in %s")
    password = read_secret(rcon_pw_file)

    for idx, remaining in enumerate(warning_times):
        msg = template.replace("%s", format_duration(remaining))
        safe_msg = msg.replace('"', "'")
        try:
            with RconClient("127.0.0.1", port, password, timeout=10.0) as client:
                client.command(f'servermsg "{safe_msg}"')
        except (OSError, RconError) as exc:
            print(
                f"nix-project-zomboid ({server}): failed to send RCON warning: {exc}",
                file=sys.stderr,
                flush=True,
            )
            return

        next_remaining = warning_times[idx + 1] if idx + 1 < len(warning_times) else 0
        sleep_sec = remaining - next_remaining
        if sleep_sec > 0:
            time.sleep(sleep_sec)


def main() -> None:
    cfg = json.loads(Path(os.environ["PZ_CONFIG"]).read_text(encoding="utf-8"))
    systemctl_bin = cfg["systemctlBin"]
    unit_name = cfg["unitName"]

    if not is_active(systemctl_bin, unit_name):
        return

    broadcast_warnings(cfg)
    subprocess.run([systemctl_bin, "try-restart", f"{unit_name}.service"], check=True)


if __name__ == "__main__":
    main()
