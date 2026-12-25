"""Pre-start hook for Project Zomboid server instances."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib import parse, request

GET_COLLECTION_DETAILS_URL = (
    "https://api.steampowered.com/ISteamRemoteStorage/GetCollectionDetails/v1/"
)
GET_PUBLISHED_FILE_DETAILS_URL = (
    "https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/"
)


def log(server_name: str, message: str) -> None:
    print(f"nix-project-zomboid ({server_name}): {message}", file=sys.stderr, flush=True)


def read_secret(path: str) -> str:
    return Path(path).read_text(encoding="utf-8").rstrip("\r\n")


def atomic_write(path: Path, content: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    if mode is not None:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
    else:
        tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)


def steam_api_post(url: str, fields: list[tuple[str, str]]) -> dict[str, Any]:
    data = parse.urlencode(fields).encode("utf-8")
    req = request.Request(url, data=data)
    with request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def resolve_collection(collection_id: str) -> list[str]:
    body = steam_api_post(
        GET_COLLECTION_DETAILS_URL,
        [("collectioncount", "1"), ("publishedfileids[0]", collection_id)],
    )
    details = body["response"]["collectiondetails"][0]
    if details.get("result") != 1:
        raise RuntimeError(
            f"Steam Workshop collection {collection_id} did not resolve "
            f"(result={details.get('result')})"
        )
    return [str(child["publishedfileid"]) for child in details.get("children", [])]


def fetch_time_updated(item_ids: list[str]) -> dict[str, int]:
    result: dict[str, int] = {}
    batch_size = 100
    for start in range(0, len(item_ids), batch_size):
        batch = item_ids[start : start + batch_size]
        fields: list[tuple[str, str]] = [("itemcount", str(len(batch)))]
        fields.extend((f"publishedfileids[{i}]", item_id) for i, item_id in enumerate(batch))
        body = steam_api_post(GET_PUBLISHED_FILE_DETAILS_URL, fields)
        for item in body["response"].get("publishedfiledetails", []):
            if item.get("result") == 1 and "time_updated" in item:
                result[str(item["publishedfileid"])] = int(item["time_updated"])
    return result


def prune_stale_workshop_content(content_dir: Path, keep_ids: set[str]) -> None:
    if not content_dir.is_dir():
        return
    for entry in content_dir.iterdir():
        if entry.is_dir() and entry.name.isdigit() and entry.name not in keep_ids:
            shutil.rmtree(entry)


def run_steamcmd(steamcmd_bin: str, args: list[str]) -> None:
    cmd = [steamcmd_bin, *args]
    subprocess.run(cmd, check=True)


def install_and_update(cfg: dict[str, Any]) -> None:
    server = cfg["serverName"]
    data_dir = Path(cfg["dataDir"])
    paths = cfg["paths"]
    state_file = Path(paths["installedStateFile"])
    start_script = data_dir / "start-server.sh"

    prev_state: dict[str, Any] = {}
    if state_file.exists():
        try:
            prev_state = json.loads(state_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            prev_state = {}

    desired_state = {
        "appId": cfg["appId"],
        "beta": cfg["beta"],
    }
    state_changed = prev_state != desired_state
    needs_game_update = cfg["autoUpdate"] or not start_script.exists() or state_changed

    if needs_game_update:
        log(
            server,
            f"installing/updating app {cfg['appId']}"
            + (f" (beta={cfg['beta']})" if cfg["beta"] else " (stable)"),
        )
        app_update_parts = ["+app_update", str(cfg["appId"])]
        if cfg["beta"]:
            app_update_parts.extend(["-beta", str(cfg["beta"])])
            if cfg.get("betaPasswordFile"):
                app_update_parts.extend(["-betapassword", read_secret(cfg["betaPasswordFile"])])
        if cfg.get("validate", True):
            app_update_parts.append("validate")

        steam_args = [
            "+force_install_dir",
            str(data_dir),
            "+login",
            "anonymous",
            *app_update_parts,
            "+quit",
        ]
        run_steamcmd(cfg["steamcmdBin"], steam_args)
        atomic_write(state_file, json.dumps(desired_state, indent=2) + "\n")

    resolve_and_download_workshop(cfg, force_check=cfg["autoUpdate"] or state_changed)


def resolve_and_download_workshop(cfg: dict[str, Any], force_check: bool) -> None:
    server = cfg["serverName"]
    paths = cfg["paths"]
    ids_path = Path(paths["workshopIdsFile"])
    times_path = Path(paths["workshopTimesFile"])
    content_dir = Path(paths["workshopContentDir"])

    has_workshop_cfg = bool(cfg["workshopItems"] or cfg["collectionIds"])
    if not has_workshop_cfg:
        prune_stale_workshop_content(content_dir, set())
        atomic_write(ids_path, "[]\n")
        if times_path.exists():
            times_path.unlink()
        return

    if not force_check and ids_path.exists():
        # Still check if configured workshopItems/collectionIds changed? Only skip if autoUpdate=false
        # and every previously resolved item is already present on disk.
        existing_ids = json.loads(ids_path.read_text(encoding="utf-8"))
        if existing_ids and all((content_dir / item_id).is_dir() for item_id in existing_ids):
            return

    resolved_ids: list[str] = []
    seen: set[str] = set()
    excluded = set(cfg["excludeWorkshopItems"])

    for item_id in cfg["workshopItems"]:
        if item_id not in excluded and item_id not in seen:
            resolved_ids.append(item_id)
            seen.add(item_id)

    for cid in cfg["collectionIds"]:
        for item_id in resolve_collection(cid):
            if item_id not in excluded and item_id not in seen:
                resolved_ids.append(item_id)
                seen.add(item_id)

    prune_stale_workshop_content(content_dir, seen)

    old_times: dict[str, int] = {}
    if times_path.exists():
        try:
            old_times = json.loads(times_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            old_times = {}

    new_times = fetch_time_updated(resolved_ids)
    to_download: list[str] = []
    for item_id in resolved_ids:
        item_dir = content_dir / item_id
        upstream_time = new_times.get(item_id)
        if not item_dir.is_dir() or upstream_time is None or old_times.get(item_id) != upstream_time:
            to_download.append(item_id)

    if to_download:
        log(server, f"downloading {len(to_download)} Steam Workshop item(s)")
        steam_args = [
            "+force_install_dir",
            str(cfg["dataDir"]),
            "+login",
            "anonymous",
        ]
        for item_id in to_download:
            steam_args.extend(["+workshop_download_item", str(cfg["workshopAppId"]), item_id])
        steam_args.append("+quit")
        run_steamcmd(cfg["steamcmdBin"], steam_args)

        missing = [item_id for item_id in to_download if not (content_dir / item_id).is_dir()]
        if missing:
            raise RuntimeError(
                f"SteamCMD did not download Workshop item(s): {', '.join(missing)}. "
                "Verify they are public or add them to excludeWorkshopItems."
            )

    confirmed_times = {
        item_id: new_times[item_id] for item_id in resolved_ids if item_id in new_times
    }
    atomic_write(ids_path, json.dumps(resolved_ids, indent=2) + "\n")
    atomic_write(times_path, json.dumps(confirmed_times, indent=2) + "\n")


def placate_advanced_animator(cfg: dict[str, Any]) -> None:
    if not (cfg["mods"] or cfg["workshopItems"] or cfg["collectionIds"]):
        return
    scan_dirs = [
        Path(cfg["paths"]["workshopContentDir"]),
        Path(cfg["dataDir"]) / "Zomboid" / "mods",
    ]
    for scan_dir in scan_dirs:
        if not scan_dir.is_dir():
            continue
        for media_dir in scan_dir.rglob("media"):
            if not media_dir.is_dir():
                continue
            for sub in ("AnimSets", "actiongroups"):
                target = media_dir / sub
                if not target.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    (target / "_nix_pz_placeholder.txt").touch()


def parse_mod_info_id(mod_info_path: Path) -> str | None:
    try:
        content = mod_info_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        if "=" in line:
            key, val = line.split("=", 1)
            if key.strip().lower() == "id":
                mod_id = val.strip()
                if mod_id:
                    return mod_id
    return None


def discover_mod_ids_in_dir(mods_dir: Path, prefer_b42: bool = False) -> list[str]:
    """Read Mod IDs from mod.info files under a Workshop item's mods/ directory.

    Supports both Build 41 (`mods/<mod>/mod.info`) and Build 42
    (`mods/<mod>/42/mod.info`, `mods/<mod>/42.0/mod.info`, `mods/<mod>/common/mod.info`).
    """
    if not mods_dir.is_dir():
        return []

    found: list[str] = []
    seen: set[str] = set()
    for mod_folder in sorted(p for p in mods_dir.iterdir() if p.is_dir()):
        candidates: list[Path] = []
        version_dirs = sorted(
            (p for p in mod_folder.iterdir() if p.is_dir() and re.match(r"^42(\.\d+)*$", p.name)),
            reverse=True,
        )
        b42_candidates = [d / "mod.info" for d in version_dirs] + [mod_folder / "common" / "mod.info"]
        b41_candidate = [mod_folder / "mod.info"]

        if prefer_b42:
            candidates = b42_candidates + b41_candidate
        else:
            candidates = b41_candidate + b42_candidates

        for info_file in candidates:
            if info_file.is_file():
                mod_id = parse_mod_info_id(info_file)
                if mod_id and mod_id not in seen:
                    found.append(mod_id)
                    seen.add(mod_id)
                break
    return found


def resolve_mod_id_prefix(cfg: dict[str, Any]) -> str:
    explicit = cfg.get("modIdPrefix")
    if explicit is not None:
        return str(explicit)
    beta = (cfg.get("beta") or "").lower()
    if "41" in beta or "legacy" in beta:
        return ""
    return "\\"


def derive_mods(cfg: dict[str, Any]) -> list[str]:
    exclude = set(cfg["excludeMods"])
    prefix = resolve_mod_id_prefix(cfg)
    prefer_b42 = prefix == "\\"

    ordered: list[str] = []
    seen: set[str] = set()

    # Explicit mods come first so users can control load order.
    for mod_id in cfg["mods"]:
        clean = mod_id.lstrip("\\")
        if clean not in exclude and clean not in seen:
            ordered.append(clean)
            seen.add(clean)

    if cfg.get("autoDiscoverMods", True):
        ids_path = Path(cfg["paths"]["workshopIdsFile"])
        workshop_ids = json.loads(ids_path.read_text(encoding="utf-8")) if ids_path.exists() else []
        content_dir = Path(cfg["paths"]["workshopContentDir"])
        for item_id in workshop_ids:
            for mod_id in discover_mod_ids_in_dir(content_dir / item_id / "mods", prefer_b42=prefer_b42):
                if mod_id not in exclude and mod_id not in seen:
                    ordered.append(mod_id)
                    seen.add(mod_id)

    if prefix:
        return [f"{prefix}{m}" for m in ordered]
    return ordered


def patch_jvm_config(cfg: dict[str, Any]) -> None:
    jvm = cfg.get("jvm") or {}
    min_mem = jvm.get("minMemory")
    max_mem = jvm.get("maxMemory")
    extra_args = jvm.get("extraVmArgs") or []

    json_path = Path(cfg["paths"]["jvmJson"])
    if not json_path.is_file():
        return

    data = json.loads(json_path.read_text(encoding="utf-8"))
    vm_args = list(data.get("vmArgs", []))

    if min_mem:
        vm_args = [arg for arg in vm_args if not str(arg).startswith("-Xms")]
        vm_args.append(f"-Xms{min_mem}")
    if max_mem:
        vm_args = [arg for arg in vm_args if not str(arg).startswith("-Xmx")]
        vm_args.append(f"-Xmx{max_mem}")

    for extra in extra_args:
        if extra not in vm_args:
            vm_args.append(extra)

    data["vmArgs"] = vm_args
    atomic_write(json_path, json.dumps(data, indent=4) + "\n")


def write_ini(cfg: dict[str, Any]) -> None:
    paths = cfg["paths"]
    ini_path = Path(paths["ini"])
    managed_file = Path(paths["managedIniKeysFile"])
    ini_path.parent.mkdir(parents=True, exist_ok=True)

    prev_managed: set[str] = set()
    if managed_file.exists():
        try:
            prev_managed = set(json.loads(managed_file.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            prev_managed = set()

    ids_path = Path(paths["workshopIdsFile"])
    workshop_ids = json.loads(ids_path.read_text(encoding="utf-8")) if ids_path.exists() else []

    managed_values: dict[str, str] = {}
    for key, value in cfg["iniSettings"].items():
        managed_values[key] = str(value)

    if cfg.get("joinPasswordFile"):
        managed_values["Password"] = read_secret(cfg["joinPasswordFile"])
    elif "Password" in prev_managed:
        managed_values["Password"] = ""

    if cfg.get("rconPasswordFile"):
        managed_values["RCONPassword"] = read_secret(cfg["rconPasswordFile"])
    elif "RCONPassword" in prev_managed:
        managed_values["RCONPassword"] = ""

    managed_values["Mods"] = ";".join(derive_mods(cfg))
    managed_values["WorkshopItems"] = ";".join(workshop_ids)

    all_strip_keys = prev_managed | set(managed_values.keys())
    kept_lines: list[str] = []
    if ini_path.exists():
        for line in ini_path.read_text(encoding="utf-8").splitlines():
            key = line.split("=", 1)[0].strip() if "=" in line else ""
            if key and key in all_strip_keys:
                continue
            kept_lines.append(line)

    out_lines = list(kept_lines)
    for key in sorted(managed_values.keys()):
        out_lines.append(f"{key}={managed_values[key]}")

    atomic_write(ini_path, "\n".join(out_lines) + "\n", mode=0o600)
    atomic_write(managed_file, json.dumps(sorted(managed_values.keys()), indent=2) + "\n")


# Lua table parser and serializer for <serverName>_SandboxVars.lua

_TOKEN_RE = re.compile(
    r"""
    (?P<ws>\s+)
    | (?P<comment>--[^\n]*)
    | (?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')
    | (?P<number>-?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?)
    | (?P<ident>[A-Za-z_][A-Za-z0-9_]*)
    | (?P<punct>[{}\[\]=,;])
    """,
    re.VERBOSE,
)


def _tokenize_lua(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    while pos < len(text):
        match = _TOKEN_RE.match(text, pos)
        if not match:
            raise ValueError(f"Unexpected character in Lua at offset {pos}: {text[pos : pos + 20]!r}")
        pos = match.end()
        kind = match.lastgroup
        assert kind is not None
        if kind in ("ws", "comment"):
            continue
        tokens.append((kind, match.group()))
    return tokens


class _LuaParser:
    def __init__(self, tokens: list[tuple[str, str]]) -> None:
        self.tokens = tokens
        self.pos = 0

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def pop(self) -> tuple[str, str]:
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def expect(self, value: str) -> None:
        tok = self.pop()
        if tok[1] != value:
            raise ValueError(f"Expected {value!r}, got {tok!r}")

    def parse_sandbox_vars(self) -> dict[str, Any]:
        # Accept optional `SandboxVars = { ... }` or `return { ... }`
        tok = self.peek()
        if tok is None:
            return {}
        if tok[0] == "ident" and tok[1] == "return":
            self.pop()
            return self.parse_table()
        if tok[0] == "ident":
            self.pop()
            self.expect("=")
            return self.parse_table()
        return self.parse_table()

    def parse_table(self) -> Any:
        self.expect("{")
        mapping: dict[str, Any] = {}
        items: list[Any] = []
        is_dict = False

        while True:
            tok = self.peek()
            if tok is None:
                raise ValueError("Unterminated Lua table")
            if tok == ("punct", "}"):
                self.pop()
                break

            # Key-value form: ident = val OR [key] = val
            if (
                tok[0] == "ident"
                and self.pos + 1 < len(self.tokens)
                and self.tokens[self.pos + 1] == ("punct", "=")
            ):
                is_dict = True
                key = self.pop()[1]
                self.expect("=")
                mapping[key] = self.parse_value()
            elif tok == ("punct", "["):
                is_dict = True
                self.pop()
                key_val = self.parse_value()
                self.expect("]")
                self.expect("=")
                mapping[str(key_val)] = self.parse_value()
            else:
                items.append(self.parse_value())

            nxt = self.peek()
            if nxt in (("punct", ","), ("punct", ";")):
                self.pop()

        if is_dict:
            return mapping
        if items:
            return items
        return {}

    def parse_value(self) -> Any:
        tok = self.peek()
        if tok is None:
            raise ValueError("Unexpected EOF while parsing Lua value")
        kind, raw = tok
        if tok == ("punct", "{"):
            return self.parse_table()
        self.pop()
        if kind == "string":
            inner = raw[1:-1]
            return bytes(inner, "utf-8").decode("unicode_escape")
        if kind == "number":
            return float(raw) if ("." in raw or "e" in raw or "E" in raw) else int(raw)
        if kind == "ident":
            if raw == "true":
                return True
            if raw == "false":
                return False
            if raw == "nil":
                return None
            return raw
        raise ValueError(f"Unexpected token {tok!r}")


def parse_sandbox_lua(text: str) -> dict[str, Any]:
    tokens = _tokenize_lua(text)
    if not tokens:
        return {}
    result = _LuaParser(tokens).parse_sandbox_vars()
    if not isinstance(result, dict):
        raise ValueError("Top-level SandboxVars must be a Lua table")
    return result


def _lua_key(key: str) -> str:
    if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
        return key
    escaped = key.replace("\\", "\\\\").replace('"', '\\"')
    return f'["{escaped}"]'


def format_lua_value(value: Any, indent: int = 0) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "nil"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        escaped = (
            value.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\r", "\\r")
        )
        return f'"{escaped}"'
    if isinstance(value, list):
        if not value:
            return "{}"
        pad = " " * (indent + 4)
        close_pad = " " * indent
        entries = [f"{pad}{format_lua_value(item, indent + 4)}," for item in value]
        return "{\n" + "\n".join(entries) + f"\n{close_pad}}}"
    if isinstance(value, dict):
        if not value:
            return "{}"
        pad = " " * (indent + 4)
        close_pad = " " * indent
        entries = [
            f"{pad}{_lua_key(k)} = {format_lua_value(v, indent + 4)},"
            for k, v in value.items()
        ]
        return "{\n" + "\n".join(entries) + f"\n{close_pad}}}"
    raise TypeError(f"Unsupported Lua value type: {type(value).__name__}")


def _remove_managed_tree(target: dict[str, Any], prev_tree: dict[str, Any], new_tree: dict[str, Any]) -> None:
    for key, prev_val in prev_tree.items():
        if key not in new_tree:
            target.pop(key, None)
        elif isinstance(prev_val, dict) and isinstance(new_tree.get(key), dict) and isinstance(target.get(key), dict):
            _remove_managed_tree(target[key], prev_val, new_tree[key])


def _deep_merge(target: dict[str, Any], updates: dict[str, Any]) -> dict[str, Any]:
    for key, val in updates.items():
        if isinstance(val, dict) and isinstance(target.get(key), dict):
            _deep_merge(target[key], val)
        else:
            target[key] = val
    return target


def _managed_shape(data: dict[str, Any]) -> dict[str, Any]:
    return {
        k: (_managed_shape(v) if isinstance(v, dict) else True)
        for k, v in data.items()
    }


def write_sandbox_lua(cfg: dict[str, Any]) -> None:
    sandbox = cfg.get("sandboxVars") or {}
    paths = cfg["paths"]
    lua_path = Path(paths["lua"])
    managed_file = Path(paths["managedSandboxKeysFile"])

    prev_managed: dict[str, Any] = {}
    if managed_file.exists():
        try:
            prev_managed = json.loads(managed_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            prev_managed = {}

    if not sandbox and not prev_managed:
        return

    existing: dict[str, Any] = {}
    if lua_path.exists():
        existing = parse_sandbox_lua(lua_path.read_text(encoding="utf-8"))

    new_shape = _managed_shape(sandbox)
    _remove_managed_tree(existing, prev_managed, new_shape)
    _deep_merge(existing, sandbox)

    rendered = f"SandboxVars = {format_lua_value(existing, indent=0)}\n"
    atomic_write(lua_path, rendered)
    atomic_write(managed_file, json.dumps(new_shape, indent=2) + "\n")


def write_spawn_files(cfg: dict[str, Any]) -> None:
    paths = cfg["paths"]
    regions = cfg.get("spawnRegions")
    if regions is not None:
        lines = ["function SpawnRegions()", "    return {"]
        for region in regions:
            name = format_lua_value(region["name"])
            if region.get("file"):
                target = f"file = {format_lua_value(region['file'])}"
            elif region.get("serverfile"):
                target = f"serverfile = {format_lua_value(region['serverfile'])}"
            else:
                raise ValueError(f"Spawn region {region['name']!r} requires 'file' or 'serverfile'")
            lines.append(f"        {{ name = {name}, {target} }},")
        lines.extend(["    }", "end", ""])
        atomic_write(Path(paths["spawnRegions"]), "\n".join(lines))

    spawn_points = cfg.get("spawnPoints")
    if spawn_points is not None:
        atomic_write(Path(paths["spawnPoints"]), str(spawn_points))


def deploy_extra_files(cfg: dict[str, Any]) -> None:
    extra_files = cfg.get("extraFiles") or {}
    if not extra_files:
        return
    base_dir = (Path(cfg["dataDir"]) / "Zomboid").resolve()
    base_dir.mkdir(parents=True, exist_ok=True)
    for rel_path, spec in extra_files.items():
        target = (base_dir / rel_path).resolve()
        if base_dir not in target.parents:
            raise ValueError(f"extraFiles path {rel_path!r} escapes {base_dir}")
        target.parent.mkdir(parents=True, exist_ok=True)
        src = Path(spec["source"])
        shutil.copyfile(src, target)
        mode = int(spec.get("mode", "0644"), 8)
        os.chmod(target, mode)


def write_admin_answers(cfg: dict[str, Any]) -> None:
    admin_pw = read_secret(cfg["adminPasswordFile"])
    answers_path = Path(cfg["paths"]["adminAnswers"])
    atomic_write(answers_path, f"{admin_pw}\n{admin_pw}\n", mode=0o600)


def main() -> None:
    cfg = json.loads(Path(os.environ["PZ_CONFIG"]).read_text(encoding="utf-8"))
    install_and_update(cfg)
    patch_jvm_config(cfg)
    placate_advanced_animator(cfg)
    write_ini(cfg)
    write_sandbox_lua(cfg)
    write_spawn_files(cfg)
    deploy_extra_files(cfg)
    write_admin_answers(cfg)


if __name__ == "__main__":
    main()
