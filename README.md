# nix-project-zomboid

NixOS module for running Project Zomboid dedicated servers via SteamCMD.

It handles installing and updating the server (Build 42 default, `unstable`, or `legacy41`), downloading Steam Workshop items and collections, patching `ProjectZomboid64.json` for JVM memory settings, and generating `<name>.ini`, `<name>_SandboxVars.lua`, and spawn files from your NixOS config.

## Setup

Add the flake to your inputs and import `nixosModules.default`. `pkgs.steamcmd` is unfree, so `nixpkgs.config.allowUnfree = true` is required.

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";
    nix-project-zomboid = {
      url = "github:kubicgruenfeld/nix-project-zomboid";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { nixpkgs, nix-project-zomboid, ... }: {
    nixosConfigurations.zomboid = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        nix-project-zomboid.nixosModules.default
        ./configuration.nix
      ];
    };
  };
}
```

## Configuration

Each attribute under `services.project-zomboid.servers` gets its own system user, group, data directory (`/var/lib/project-zomboid/<name>`), and systemd unit (`project-zomboid-<name>`).

```nix
{ config, ... }:
{
  nixpkgs.config.allowUnfree = true;

  services.project-zomboid.servers.main = {
    # null = stable (Build 42), "unstable" = testing, "legacy41" = Build 41
    beta = null;

    # Must be readable by `zomboid-main` (e.g. via sops-nix or agenix)
    adminPasswordFile = config.sops.secrets."zomboid/admin-password".path;
    joinPasswordFile = config.sops.secrets."zomboid/join-password".path;
    rconPasswordFile = config.sops.secrets."zomboid/rcon-password".path;

    ports = {
      game = 16261;
      udp = 16262;
      rcon = 27015; # localhost only, not opened in the firewall
    };

    jvm = {
      minMemory = "4g";
      maxMemory = "8g";
    };
    memoryLimit = "10G";

    # Written into <serverName>.ini; unmanaged keys keep PZ's defaults
    settings = {
      Public = false;
      PublicName = "My Zomboid Server";
      MaxPlayers = 16;
      PVP = false;
      PauseEmpty = true;
      SaveWorldEveryMinutes = 15;
      SleepAllowed = true;
      SleepNeeded = false;
    };

    # Deep-merged into <serverName>_SandboxVars.lua
    sandboxVars = {
      Zombies = 3;
      DayLength = 4;
      ZombieLore = {
        Speed = 2;
        Strength = 2;
        Toughness = 2;
        Transmission = 1;
      };
      ZombieConfig = {
        PopulationMultiplier = 1.5;
        RespawnHours = 72.0;
      };
    };

    workshopItems = [ "2169435993" ];
    collectionIds = [ ];
    excludeWorkshopItems = [ ];
    mods = [ ];
    excludeMods = [ ];

    # Optional scheduled restart for updates (broadcasts RCON warnings if rconPasswordFile is set)
    autoUpdateCheckTime = "04:00";

    # Optional extra files deployed under <dataDir>/Zomboid/
    extraFiles."Lua/example_mod.ini".text = ''
      enabled=true
    '';

    # Optional Prometheus metrics (pzmonitor via RCON/players.db + Build 42's built-in endpoint)
    monitoring = {
      prometheusPort = 9105;
      pzmonitor = {
        enable = true;
        listenAddress = "127.0.0.1:9101";
      };
    };
  };
}
```

## Notes

- **Mods & Build 42:** Mod IDs are read from `id=` in each downloaded mod's `mod.info` (checking both `42/` / `42.0/` and root layouts). For Build 42, entries in `Mods=` are automatically prefixed with `\`; for `legacy41` they are not. Override with `modIdPrefix` if needed.
- **Custom maps & spawns:** Set `maps`, `spawnRegions`, and/or `spawnPoints` to manage `Map=` and `<serverName>_spawnregions.lua` / `<serverName>_spawnpoints.lua`.
- **Graceful shutdown:** When `rconPasswordFile` is set, `systemctl stop` sends `save` and `quit` over localhost RCON before waiting for the server to exit.
- **JVM memory:** `jvm.minMemory` / `jvm.maxMemory` are patched into `ProjectZomboid64.json` after every SteamCMD run so updates don't reset them. Keep `memoryLimit` (systemd `MemoryMax`) above `jvm.maxMemory`.

## Useful commands

```bash
# Follow server logs
journalctl -u project-zomboid-main -f

# Run an RCON command (also exposed as packages.<system>.pz-rcon)
pz-rcon --port 27015 --password-file /run/secrets/zomboid-rcon players

# Wipe world save + db (stops the server first)
systemctl start project-zomboid-main-wipe-world
```

## Checks

```bash
nix flake check
nix fmt
```
