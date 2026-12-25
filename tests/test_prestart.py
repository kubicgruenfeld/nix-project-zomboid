"""Unit tests for prestart.py."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import prestart


class TestPrestart(unittest.TestCase):
    def test_parse_and_deep_merge_sandbox_lua(self) -> None:
        initial = """
        SandboxVars = {
            -- Default comment
            VERSION = 5,
            Zombies = 4,
            DayLength = 3,
            ZombieLore = {
                Speed = 2,
                Strength = 2,
                Toughness = 2,
            },
            ZombieConfig = {
                PopulationMultiplier = 1.0,
                RespawnHours = 72.0,
            },
        }
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lua_path = root / "test_SandboxVars.lua"
            managed_path = root / ".managed-sandbox-keys.json"
            lua_path.write_text(initial, encoding="utf-8")

            cfg = {
                "sandboxVars": {
                    "Zombies": 3,
                    "ZombieLore": {
                        "Speed": 3,
                        "Transmission": 1,
                    },
                    "ZombieConfig": {
                        "PopulationMultiplier": 1.5,
                    },
                },
                "paths": {
                    "lua": str(lua_path),
                    "managedSandboxKeysFile": str(managed_path),
                },
            }
            prestart.write_sandbox_lua(cfg)

            parsed = prestart.parse_sandbox_lua(lua_path.read_text(encoding="utf-8"))
            self.assertEqual(parsed["VERSION"], 5)
            self.assertEqual(parsed["DayLength"], 3)
            self.assertEqual(parsed["Zombies"], 3)
            self.assertEqual(parsed["ZombieLore"]["Speed"], 3)
            self.assertEqual(parsed["ZombieLore"]["Strength"], 2)
            self.assertEqual(parsed["ZombieLore"]["Transmission"], 1)
            self.assertEqual(parsed["ZombieConfig"]["PopulationMultiplier"], 1.5)
            self.assertEqual(parsed["ZombieConfig"]["RespawnHours"], 72.0)

            # Removing a previously managed key should clean it up while keeping unmanaged ones.
            cfg["sandboxVars"] = {
                "Zombies": 2,
                "ZombieLore": {"Speed": 3},
            }
            prestart.write_sandbox_lua(cfg)
            parsed2 = prestart.parse_sandbox_lua(lua_path.read_text(encoding="utf-8"))
            self.assertEqual(parsed2["Zombies"], 2)
            self.assertNotIn("Transmission", parsed2["ZombieLore"])
            self.assertEqual(parsed2["ZombieLore"]["Strength"], 2)
            self.assertNotIn("ZombieConfig", parsed2)

    def test_discover_mods_b41_and_b42_crlf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mods_dir = Path(tmp) / "mods"
            # Build 41 mod where folder name != mod id
            b41 = mods_dir / "BetterSorting"
            b41.mkdir(parents=True)
            (b41 / "mod.info").write_bytes(b"name=Better Sorting\r\nid=BetterSortCC\r\n")

            # Build 42 mod with 42.0 subfolder
            b42 = mods_dir / "ImmersiveSuicide" / "42.0"
            b42.mkdir(parents=True)
            (b42 / "mod.info").write_bytes(b"name=Immersive Suicide\r\nid=stanks_suicide\r\n")

            # Folder with no mod.info should be ignored
            (mods_dir / "EmptyDir").mkdir()

            found = prestart.discover_mod_ids_in_dir(mods_dir, prefer_b42=True)
            self.assertEqual(found, ["BetterSortCC", "stanks_suicide"])

    def test_derive_mods_order_and_b42_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            content_dir = root / "workshop"
            mod_dir = content_dir / "12345" / "mods" / "FolderA"
            mod_dir.mkdir(parents=True)
            (mod_dir / "mod.info").write_text("id=ModA\n", encoding="utf-8")

            ids_file = root / "ids.json"
            ids_file.write_text('["12345"]', encoding="utf-8")

            cfg = {
                "beta": None,
                "modIdPrefix": None,
                "autoDiscoverMods": True,
                "mods": ["FirstMod"],
                "excludeMods": [],
                "paths": {
                    "workshopIdsFile": str(ids_file),
                    "workshopContentDir": str(content_dir),
                },
            }
            # Default stable branch is Build 42 -> backslash prefix
            self.assertEqual(prestart.derive_mods(cfg), ["\\FirstMod", "\\ModA"])

            # Legacy Build 41 branch has no prefix
            cfg["beta"] = "legacy41"
            self.assertEqual(prestart.derive_mods(cfg), ["FirstMod", "ModA"])

    def test_patch_jvm_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jvm_json = Path(tmp) / "ProjectZomboid64.json"
            jvm_json.write_text(
                json.dumps(
                    {
                        "mainClass": "zombie/network/GameServer",
                        "vmArgs": [
                            "-Djava.awt.headless=true",
                            "-Xms2g",
                            "-Xmx4g",
                            "-Dzomboid.steam=1",
                        ],
                    }
                ),
                encoding="utf-8",
            )
            cfg = {
                "jvm": {
                    "minMemory": "6g",
                    "maxMemory": "12g",
                    "extraVmArgs": ["-XX:+UseZGC"],
                },
                "paths": {"jvmJson": str(jvm_json)},
            }
            prestart.patch_jvm_config(cfg)
            data = json.loads(jvm_json.read_text(encoding="utf-8"))
            self.assertIn("-Xms6g", data["vmArgs"])
            self.assertIn("-Xmx12g", data["vmArgs"])
            self.assertIn("-XX:+UseZGC", data["vmArgs"])
            self.assertNotIn("-Xms2g", data["vmArgs"])
            self.assertNotIn("-Xmx4g", data["vmArgs"])

    def test_write_ini_merges_and_cleans_removed_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ini_path = root / "srv.ini"
            managed_path = root / ".managed-ini.json"
            ids_path = root / ".ids.json"
            pw_path = root / "join.pw"
            pw_path.write_text("supersecret\n", encoding="utf-8")
            ids_path.write_text('["111", "222"]', encoding="utf-8")
            ini_path.write_text("UnmanagedKey=keepme\nPVP=true\n", encoding="utf-8")

            cfg = {
                "beta": None,
                "modIdPrefix": "",
                "autoDiscoverMods": False,
                "mods": ["ModOne"],
                "excludeMods": [],
                "iniSettings": {
                    "PVP": "false",
                    "MaxPlayers": "16",
                },
                "joinPasswordFile": str(pw_path),
                "rconPasswordFile": None,
                "paths": {
                    "ini": str(ini_path),
                    "managedIniKeysFile": str(managed_path),
                    "workshopIdsFile": str(ids_path),
                    "workshopContentDir": str(root / "ws"),
                },
            }
            prestart.write_ini(cfg)
            text = ini_path.read_text(encoding="utf-8")
            self.assertIn("UnmanagedKey=keepme", text)
            self.assertIn("PVP=false", text)
            self.assertIn("MaxPlayers=16", text)
            self.assertIn("Password=supersecret", text)
            self.assertIn("Mods=ModOne", text)
            self.assertIn("WorkshopItems=111;222", text)

            # Remove MaxPlayers and joinPasswordFile -> should be stripped / cleared
            cfg["iniSettings"] = {"PVP": "false"}
            cfg["joinPasswordFile"] = None
            prestart.write_ini(cfg)
            text2 = ini_path.read_text(encoding="utf-8")
            self.assertIn("UnmanagedKey=keepme", text2)
            self.assertNotIn("MaxPlayers=", text2)
            self.assertIn("Password=\n", text2)

    def test_write_spawn_regions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            regions_path = root / "srv_spawnregions.lua"
            points_path = root / "srv_spawnpoints.lua"
            cfg = {
                "spawnRegions": [
                    {"name": "Muldraugh, KY", "file": "media/maps/Muldraugh, KY/spawnpoints.lua"},
                    {"name": "Custom", "serverfile": "srv_spawnpoints.lua"},
                ],
                "spawnPoints": "function SpawnPoints() return {} end\n",
                "paths": {
                    "spawnRegions": str(regions_path),
                    "spawnPoints": str(points_path),
                },
            }
            prestart.write_spawn_files(cfg)
            content = regions_path.read_text(encoding="utf-8")
            self.assertIn("function SpawnRegions()", content)
            self.assertIn('name = "Muldraugh, KY", file = "media/maps/Muldraugh, KY/spawnpoints.lua"', content)
            self.assertIn('name = "Custom", serverfile = "srv_spawnpoints.lua"', content)
            self.assertEqual(points_path.read_text(encoding="utf-8"), "function SpawnPoints() return {} end\n")


if __name__ == "__main__":
    unittest.main()
