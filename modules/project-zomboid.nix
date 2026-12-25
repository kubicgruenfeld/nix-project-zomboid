{
  config,
  lib,
  pkgs,
  ...
}:

let
  cfg = config.services.project-zomboid;
  workshopAppId = "108600";
  enabledServers = lib.filterAttrs (_: s: s.enable) cfg.servers;
  defaultPzmonitorPkg = pkgs.callPackage ../packages/pzmonitor.nix { };

  scriptsPkg = pkgs.stdenvNoCC.mkDerivation {
    pname = "nix-project-zomboid-scripts";
    version = "0.1.0";
    src = ../scripts;
    dontBuild = true;
    installPhase = ''
      mkdir -p $out/lib/nix-project-zomboid $out/bin
      cp *.py $out/lib/nix-project-zomboid/

      for pair in \
        "pz-prestart:prestart.py" \
        "pz-start:start.py" \
        "pz-stop:stop.py" \
        "pz-update-check:update_check.py" \
        "pz-wipe-world:wipe_world.py" \
        "pz-rcon:rcon.py"; do
        bin_name="''${pair%%:*}"
        script_name="''${pair##*:}"
        cat > "$out/bin/$bin_name" <<EOF
      #!${pkgs.runtimeShell}
      export PYTHONPATH="$out/lib/nix-project-zomboid\''${PYTHONPATH:+:\$PYTHONPATH}"
      exec ${pkgs.python3}/bin/python3 "$out/lib/nix-project-zomboid/$script_name" "\$@"
      EOF
        chmod +x "$out/bin/$bin_name"
      done
    '';
  };

  formatIniValue =
    v:
    if builtins.isBool v then
      (if v then "true" else "false")
    else if builtins.isList v then
      lib.concatStringsSep ";" (map toString v)
    else
      toString v;

  portSubmodule = lib.types.submodule {
    options = {
      port = lib.mkOption {
        type = lib.types.port;
        description = "Port number.";
      };
      protocol = lib.mkOption {
        type = lib.types.enum [
          "tcp"
          "udp"
        ];
        default = "udp";
        description = "Transport protocol for this port.";
      };
    };
  };

  spawnRegionSubmodule = lib.types.submodule {
    options = {
      name = lib.mkOption {
        type = lib.types.str;
        description = "Display name of the spawn region (e.g. \"Muldraugh, KY\").";
      };
      file = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        description = "Relative map spawnpoints path (e.g. \"media/maps/Muldraugh, KY/spawnpoints.lua\").";
      };
      serverfile = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        description = "Server-side spawnpoints filename under Zomboid/Server/ (e.g. \"myserver_spawnpoints.lua\").";
      };
    };
  };

  extraFileSubmodule =
    { name, ... }:
    {
      options = {
        text = lib.mkOption {
          type = lib.types.nullOr lib.types.lines;
          default = null;
          description = "Inline text content to write to `<dataDir>/Zomboid/${name}`.";
        };
        source = lib.mkOption {
          type = lib.types.nullOr lib.types.path;
          default = null;
          description = "Source file path to copy to `<dataDir>/Zomboid/${name}`.";
        };
        mode = lib.mkOption {
          type = lib.types.str;
          default = "0644";
          description = "Octal file mode for the deployed file.";
        };
      };
    };

  iniValueType = lib.types.oneOf [
    lib.types.bool
    lib.types.int
    lib.types.float
    lib.types.str
    (lib.types.listOf (
      lib.types.oneOf [
        lib.types.str
        lib.types.int
      ]
    ))
  ];

  serverSubmodule =
    { name, ... }:
    {
      options = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Whether to enable this Project Zomboid server instance.";
        };

        serverName = lib.mkOption {
          type = lib.types.str;
          default = name;
          description = ''
            Server profile name passed to `-servername`. Determines config filenames under
            `<dataDir>/Zomboid/Server/` (`<serverName>.ini`, `<serverName>_SandboxVars.lua`, etc.).
          '';
        };

        appId = lib.mkOption {
          type = lib.types.str;
          default = "380870";
          description = "Steam App ID for the Project Zomboid Dedicated Server.";
        };

        beta = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "legacy41";
          description = ''
            Optional Steam beta branch passed to `steamcmd` via `-beta <branch>`.
            Leave `null` for the default stable branch (Build 42), set to `"unstable"` for the
            testing branch, or `"legacy41"` for Build 41.
          '';
        };

        betaPasswordFile = lib.mkOption {
          type = lib.types.nullOr lib.types.path;
          default = null;
          description = "Optional path to a file containing the Steam beta branch password (`-betapassword`).";
        };

        validate = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Whether to pass `validate` to `steamcmd +app_update`.";
        };

        autoUpdate = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = ''
            Whether to run SteamCMD to update the server and Workshop items on every service start.
            When `false`, SteamCMD still runs on initial installation or whenever `appId`/`beta` changes.
          '';
        };

        autoUpdateCheckTime = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "04:00";
          description = ''
            Optional systemd `OnCalendar` schedule to restart the server for updates (with RCON
            countdown warnings if `rconPasswordFile` is set). Only active when `autoUpdate = true`.
          '';
        };

        dataDir = lib.mkOption {
          type = lib.types.path;
          default = "/var/lib/project-zomboid/${name}";
          defaultText = lib.literalExpression ''"/var/lib/project-zomboid/''${name}"'';
          description = "Directory holding the server installation, `$HOME/Zomboid` profile, and saves.";
        };

        user = lib.mkOption {
          type = lib.types.str;
          default = "zomboid-${name}";
          defaultText = lib.literalExpression ''"zomboid-''${name}"'';
          description = "System user under which this server instance runs.";
        };

        group = lib.mkOption {
          type = lib.types.str;
          default = "zomboid-${name}";
          defaultText = lib.literalExpression ''"zomboid-''${name}"'';
          description = "System group under which this server instance runs (isolated per instance by default).";
        };

        openFirewall = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Whether to open the game, UDP, and extra ports in the NixOS firewall (RCON is never opened automatically).";
        };

        ports = {
          game = lib.mkOption {
            type = lib.types.port;
            default = 16261;
            description = "Primary game UDP port (`DefaultPort`).";
          };
          udp = lib.mkOption {
            type = lib.types.port;
            default = 16262;
            description = "Direct UDP port (`UDPPort`).";
          };
          rcon = lib.mkOption {
            type = lib.types.port;
            default = 27015;
            description = "Localhost Source RCON TCP port (`RCONPort`). Never opened in the firewall automatically.";
          };
          extra = lib.mkOption {
            type = lib.types.listOf portSubmodule;
            default = [ ];
            description = "Additional firewall ports to open when `openFirewall = true`.";
          };
        };

        jvm = {
          minMemory = lib.mkOption {
            type = lib.types.nullOr lib.types.str;
            default = null;
            example = "4g";
            description = "Initial JVM heap size (`-Xms`) patched into `ProjectZomboid64.json`.";
          };
          maxMemory = lib.mkOption {
            type = lib.types.nullOr lib.types.str;
            default = "8g";
            example = "8g";
            description = "Maximum JVM heap size (`-Xmx`) patched into `ProjectZomboid64.json`.";
          };
          extraVmArgs = lib.mkOption {
            type = lib.types.listOf lib.types.str;
            default = [ ];
            example = [ "-XX:+UseZGC" ];
            description = "Additional JVM arguments appended to `vmArgs` in `ProjectZomboid64.json`.";
          };
        };

        memoryLimit = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "10G";
          description = ''
            Optional systemd `MemoryMax` cgroup limit. Keep comfortably above `jvm.maxMemory`
            to account for off-heap JVM and native memory.
          '';
        };

        adminUsername = lib.mkOption {
          type = lib.types.str;
          default = "admin";
          description = "Built-in administrator username passed via `-adminusername`.";
        };

        adminPasswordFile = lib.mkOption {
          type = lib.types.path;
          description = ''
            Path to a file containing the built-in admin password (used to answer the first-run
            prompt on stdin). Must be readable by `user`.
          '';
        };

        joinPasswordFile = lib.mkOption {
          type = lib.types.nullOr lib.types.path;
          default = null;
          description = "Optional path to a file containing the server join password (`Password=` in `.ini`).";
        };

        rconPasswordFile = lib.mkOption {
          type = lib.types.nullOr lib.types.path;
          default = null;
          description = ''
            Optional path to a file containing the RCON password (`RCONPassword=` in `.ini`).
            Enables graceful RCON shutdown (`save` + `quit`) and scheduled update warnings.
          '';
        };

        gracefulStop = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "When `rconPasswordFile` is set, send RCON `save` and `quit` on `systemctl stop`.";
        };

        restartWarningTimes = lib.mkOption {
          type = lib.types.listOf lib.types.ints.unsigned;
          default = [
            300
            60
            10
          ];
          description = "Countdown offsets (in seconds) for RCON `servermsg` warnings before a scheduled update restart.";
        };

        restartWarningMessage = lib.mkOption {
          type = lib.types.str;
          default = "Server restarting for updates in %s - please find a safe spot!";
          description = "RCON broadcast template before scheduled restarts (`%s` is replaced with the remaining duration).";
        };

        settings = lib.mkOption {
          type = lib.types.attrsOf iniValueType;
          default = { };
          example = lib.literalExpression ''
            {
              Public = false;
              PublicName = "My NixOS Zomboid Server";
              MaxPlayers = 16;
              PVP = false;
              PauseEmpty = true;
              SaveWorldEveryMinutes = 15;
              SleepAllowed = true;
              SleepNeeded = false;
            }
          '';
          description = ''
            Declarative `<serverName>.ini` key-value pairs. Booleans, numbers, strings, and lists
            (joined with `;`) are serialized automatically. Keys removed from Nix are cleaned up
            on the next start while unmanaged PZ defaults are preserved.
          '';
        };

        sandboxVars = lib.mkOption {
          type = lib.types.attrsOf lib.types.anything;
          default = { };
          example = lib.literalExpression ''
            {
              Zombies = 3;
              DayLength = 4;
              ZombieLore = {
                Speed = 2;
                Strength = 2;
                Transmission = 1;
              };
              ZombieConfig = {
                PopulationMultiplier = 1.5;
                RespawnHours = 72.0;
              };
            }
          '';
          description = ''
            Declarative `<serverName>_SandboxVars.lua` settings as native Nix values, including
            nested attribute sets for sub-tables like `ZombieLore`, `ZombieConfig`, `Loot`, etc.
            Deep-merged into the existing file so unmanaged defaults are preserved.
          '';
        };

        maps = lib.mkOption {
          type = lib.types.nullOr (lib.types.listOf lib.types.str);
          default = null;
          example = [
            "RavenCreek"
            "Muldraugh, KY"
          ];
          description = "Optional ordered list of map names written to `Map=` in `<serverName>.ini`.";
        };

        spawnRegions = lib.mkOption {
          type = lib.types.nullOr (lib.types.listOf spawnRegionSubmodule);
          default = null;
          example = lib.literalExpression ''
            [
              { name = "Muldraugh, KY"; file = "media/maps/Muldraugh, KY/spawnpoints.lua"; }
              { name = "Riverside, KY"; file = "media/maps/Riverside, KY/spawnpoints.lua"; }
            ]
          '';
          description = "Optional declarative `<serverName>_spawnregions.lua` entries.";
        };

        spawnPoints = lib.mkOption {
          type = lib.types.nullOr lib.types.lines;
          default = null;
          description = "Optional raw Lua content for `<serverName>_spawnpoints.lua`.";
        };

        workshopItems = lib.mkOption {
          type = lib.types.listOf lib.types.str;
          default = [ ];
          description = "Steam Workshop item IDs to download via SteamCMD and add to `WorkshopItems=`.";
        };

        collectionIds = lib.mkOption {
          type = lib.types.listOf lib.types.str;
          default = [ ];
          description = "Public Steam Workshop Collection IDs resolved via the Steam Web API and merged with `workshopItems`.";
        };

        excludeWorkshopItems = lib.mkOption {
          type = lib.types.listOf lib.types.str;
          default = [ ];
          description = "Workshop item IDs to exclude before downloading (useful for broken/private collection entries).";
        };

        mods = lib.mkOption {
          type = lib.types.listOf lib.types.str;
          default = [ ];
          description = ''
            Explicit PZ Mod IDs (placed first in `Mods=` to control load order). Combined with
            auto-discovered Mod IDs when `autoDiscoverMods = true`.
          '';
        };

        excludeMods = lib.mkOption {
          type = lib.types.listOf lib.types.str;
          default = [ ];
          description = "Mod IDs to exclude from `Mods=` even when present in downloaded Workshop items.";
        };

        autoDiscoverMods = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = ''
            Automatically discover Mod IDs by reading `id=` from each downloaded Workshop item's
            `mod.info` (supports both Build 41 and Build 42 `42/` / `42.0/` layouts).
          '';
        };

        modIdPrefix = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "";
          description = ''
            Prefix prepended to each entry in `Mods=`. When `null` (default), automatically uses
            `""` for legacy Build 41 branches (`beta` containing `"41"` or `"legacy"`), and `"\\"`
            otherwise (Build 42 format).
          '';
        };

        extraFiles = lib.mkOption {
          type = lib.types.attrsOf (lib.types.submodule extraFileSubmodule);
          default = { };
          example = lib.literalExpression ''
            {
              "Lua/my_mod_config.ini".text = "enabled=true\n";
            }
          '';
          description = "Arbitrary files deployed under `<dataDir>/Zomboid/<relativePath>` (e.g. mod configs).";
        };

        extraArgs = lib.mkOption {
          type = lib.types.listOf lib.types.str;
          default = [ ];
          description = "Extra CLI arguments appended to `start-server.sh`.";
        };

        restartSec = lib.mkOption {
          type = lib.types.ints.unsigned;
          default = 10;
          description = "Seconds to wait before restarting the server after a failure.";
        };

        startTimeoutSec = lib.mkOption {
          type = lib.types.str;
          default = "30min";
          description = "Systemd `TimeoutStartSec` (must cover SteamCMD + Workshop downloads).";
        };

        stopTimeoutSec = lib.mkOption {
          type = lib.types.str;
          default = "2min";
          description = "Systemd `TimeoutStopSec` (allows graceful RCON `save` + `quit` to finish).";
        };

        monitoring = {
          prometheusPort = lib.mkOption {
            type = lib.types.nullOr lib.types.port;
            default = null;
            example = 9105;
            description = ''
              Optional port for Project Zomboid Build 42's built-in Prometheus endpoint
              (appends `-DprometheusPort=<port>` to `ProjectZomboid64.json`).
              Never opened in the firewall automatically.
            '';
          };

          pzmonitor = {
            enable = lib.mkOption {
              type = lib.types.bool;
              default = false;
              description = "Run pzmonitor (Prometheus exporter via RCON and optional players.db) for this instance.";
            };

            package = lib.mkOption {
              type = lib.types.package;
              default = defaultPzmonitorPkg;
              defaultText = lib.literalExpression "pkgs.callPackage ../packages/pzmonitor.nix { }";
              description = "The pzmonitor package to use.";
            };

            listenAddress = lib.mkOption {
              type = lib.types.str;
              default = "127.0.0.1:9101";
              example = "0.0.0.0:9101";
              description = "Listen address for pzmonitor's HTTP `/metrics` and `/healthz` endpoints.";
            };

            logLevel = lib.mkOption {
              type = lib.types.enum [
                "debug"
                "info"
                "warn"
                "error"
              ];
              default = "info";
              description = "Log level for pzmonitor.";
            };

            playersDb = lib.mkOption {
              type = lib.types.bool;
              default = true;
              description = "Point pzmonitor at `<dataDir>/Zomboid/Saves/Multiplayer/<serverName>/players.db` to export character metrics.";
            };
          };
        };
      };
    };

  mkServer =
    name: s:
    let
      unitName = "project-zomboid-${name}";
      serverDir = "${toString s.dataDir}/Zomboid/Server";

      baseIni = {
        DefaultPort = toString s.ports.game;
        UDPPort = toString s.ports.udp;
        RCONPort = toString s.ports.rcon;
      }
      // lib.optionalAttrs (s.maps != null) {
        Map = lib.concatStringsSep ";" s.maps;
      };

      userIni = lib.mapAttrs (_: formatIniValue) (
        builtins.removeAttrs s.settings [
          "Mods"
          "WorkshopItems"
          "Password"
          "RCONPassword"
        ]
      );

      iniSettings = baseIni // userIni;

      resolvedExtraFiles = lib.mapAttrs (
        relPath: spec:
        let
          src =
            if spec.source != null then
              spec.source
            else
              pkgs.writeText "pz-extra-${builtins.baseNameOf relPath}" spec.text;
        in
        {
          source = toString src;
          inherit (spec) mode;
        }
      ) s.extraFiles;

      maxWarningSec =
        if s.restartWarningTimes == [ ] then
          0
        else
          lib.foldl' (a: b: if b > a then b else a) 0 s.restartWarningTimes;

      jvmWithMonitoring = s.jvm // {
        extraVmArgs =
          s.jvm.extraVmArgs
          ++ lib.optional (
            s.monitoring.prometheusPort != null
          ) "-DprometheusPort=${toString s.monitoring.prometheusPort}";
      };

      configFile = pkgs.writeText "${unitName}-config.json" (
        builtins.toJSON {
          inherit unitName workshopAppId iniSettings;
          inherit (s)
            serverName
            appId
            beta
            validate
            autoUpdate
            adminUsername
            gracefulStop
            restartWarningTimes
            restartWarningMessage
            sandboxVars
            spawnRegions
            spawnPoints
            workshopItems
            collectionIds
            excludeWorkshopItems
            mods
            excludeMods
            autoDiscoverMods
            modIdPrefix
            extraArgs
            ;
          jvm = jvmWithMonitoring;
          rconPort = s.ports.rcon;
          dataDir = toString s.dataDir;
          steamcmdBin = "${pkgs.steamcmd}/bin/steamcmd";
          systemctlBin = "${pkgs.systemd}/bin/systemctl";
          adminPasswordFile = toString s.adminPasswordFile;
          betaPasswordFile = if s.betaPasswordFile == null then null else toString s.betaPasswordFile;
          joinPasswordFile = if s.joinPasswordFile == null then null else toString s.joinPasswordFile;
          rconPasswordFile = if s.rconPasswordFile == null then null else toString s.rconPasswordFile;
          extraFiles = resolvedExtraFiles;
          paths = {
            ini = "${serverDir}/${s.serverName}.ini";
            lua = "${serverDir}/${s.serverName}_SandboxVars.lua";
            spawnRegions = "${serverDir}/${s.serverName}_spawnregions.lua";
            spawnPoints = "${serverDir}/${s.serverName}_spawnpoints.lua";
            jvmJson = "${toString s.dataDir}/ProjectZomboid64.json";
            adminAnswers = "${toString s.dataDir}/.admin-answers";
            worldDb = "${toString s.dataDir}/Zomboid/db/${s.serverName}.db";
            savesDir = "${toString s.dataDir}/Zomboid/Saves/Multiplayer/${s.serverName}";
            workshopContentDir = "${toString s.dataDir}/steamapps/workshop/content/${workshopAppId}";
            installedStateFile = "${toString s.dataDir}/.installed-state.json";
            workshopIdsFile = "${toString s.dataDir}/.workshop-items.json";
            workshopTimesFile = "${toString s.dataDir}/.workshop-times.json";
            managedIniKeysFile = "${toString s.dataDir}/.managed-ini-keys.json";
            managedSandboxKeysFile = "${toString s.dataDir}/.managed-sandbox-keys.json";
          };
        }
      );
    in
    {
      inherit unitName;

      assertions =
        (lib.optionals (s.spawnRegions != null) (
          map (r: {
            assertion = (r.file != null) != (r.serverfile != null);
            message = "services.project-zomboid.servers.${name}.spawnRegions entry '${r.name}' must set exactly one of 'file' or 'serverfile'.";
          }) s.spawnRegions
        ))
        ++ (lib.mapAttrsToList (relPath: spec: {
          assertion = (spec.text != null) != (spec.source != null);
          message = "services.project-zomboid.servers.${name}.extraFiles.\"${relPath}\" must set exactly one of 'text' or 'source'.";
        }) s.extraFiles)
        ++ lib.optional s.monitoring.pzmonitor.enable {
          assertion = s.rconPasswordFile != null;
          message = "services.project-zomboid.servers.${name}.monitoring.pzmonitor.enable requires rconPasswordFile to be set.";
        };

      tmpfilesRules = [
        "d ${toString s.dataDir} 0750 ${s.user} ${s.group} -"
      ];

      unit = {
        description = "Project Zomboid Dedicated Server (${s.serverName})";
        after = [ "network-online.target" ];
        wants = [ "network-online.target" ];
        wantedBy = [ "multi-user.target" ];

        path = with pkgs; [
          coreutils
          gnutar
          gzip
        ];

        environment = {
          HOME = toString s.dataDir;
          PZ_CONFIG = "${configFile}";
        };

        serviceConfig = {
          Type = "simple";
          User = s.user;
          Group = s.group;
          WorkingDirectory = toString s.dataDir;

          ExecStartPre = "${scriptsPkg}/bin/pz-prestart";
          ExecStart = "${scriptsPkg}/bin/pz-start";
          ExecStop = lib.mkIf (s.gracefulStop && s.rconPasswordFile != null) "${scriptsPkg}/bin/pz-stop";

          Restart = "on-failure";
          RestartSec = s.restartSec;
          TimeoutStartSec = s.startTimeoutSec;
          TimeoutStopSec = s.stopTimeoutSec;

          StandardOutput = "journal";
          StandardError = "journal";

          MemoryMax = lib.mkIf (s.memoryLimit != null) s.memoryLimit;

          NoNewPrivileges = true;
          PrivateTmp = true;
          ProtectSystem = "strict";
          ProtectHome = true;
          ProtectKernelTunables = true;
          ProtectKernelModules = true;
          ProtectControlGroups = true;
          RestrictRealtime = true;
          RestrictSUIDSGID = true;
          LockPersonality = true;
          MemoryDenyWriteExecute = false;
          # pkgs.steamcmd uses bubblewrap (user namespaces) and 32-bit ldconfig
          RestrictNamespaces = false;
          SystemCallArchitectures = "native x86";
          ReadWritePaths = [ (toString s.dataDir) ];
        };
      };

      wipeWorldUnit = {
        description = "Wipe saved world data for Project Zomboid (${s.serverName}) - DESTRUCTIVE";
        conflicts = [ "${unitName}.service" ];
        after = [ "${unitName}.service" ];

        environment.PZ_CONFIG = "${configFile}";

        serviceConfig = {
          Type = "oneshot";
          User = s.user;
          Group = s.group;
          ExecStart = "${scriptsPkg}/bin/pz-wipe-world";

          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = true;
          ReadWritePaths = [ (toString s.dataDir) ];
        };
      };

      updateCheckTimer = {
        description = "Scheduled update check for Project Zomboid (${s.serverName})";
        wantedBy = [ "timers.target" ];
        timerConfig = {
          OnCalendar = s.autoUpdateCheckTime;
          Persistent = true;
          Unit = "${unitName}-update-check.service";
        };
      };

      updateCheckService = {
        description = "Check for updates and restart Project Zomboid (${s.serverName})";
        environment.PZ_CONFIG = "${configFile}";
        serviceConfig = {
          Type = "oneshot";
          ExecStart = "${scriptsPkg}/bin/pz-update-check";
          TimeoutStartSec = "${toString (maxWarningSec + 120)}s";
        };
      };

      pzmonitorService = {
        description = "pzmonitor Prometheus exporter for Project Zomboid (${s.serverName})";
        after = [
          "network-online.target"
          "${unitName}.service"
        ];
        wants = [ "network-online.target" ];
        wantedBy = [ "multi-user.target" ];

        environment = {
          PZMONITOR_RCON_HOST = "127.0.0.1";
          PZMONITOR_RCON_PORT = toString s.ports.rcon;
          PZMONITOR_LISTEN_ADDR = s.monitoring.pzmonitor.listenAddress;
          PZMONITOR_LOG_LEVEL = s.monitoring.pzmonitor.logLevel;
        }
        // lib.optionalAttrs s.monitoring.pzmonitor.playersDb {
          PZMONITOR_PLAYERS_DB = "${toString s.dataDir}/Zomboid/Saves/Multiplayer/${s.serverName}/players.db";
        };

        script = ''
          export PZMONITOR_RCON_PASSWORD="$(tr -d '\r\n' < ${lib.escapeShellArg (toString s.rconPasswordFile)})"
          exec ${lib.getExe s.monitoring.pzmonitor.package}
        '';

        serviceConfig = {
          Type = "simple";
          User = s.user;
          Group = s.group;
          Restart = "always";
          RestartSec = 5;

          NoNewPrivileges = true;
          PrivateTmp = true;
          ProtectSystem = "strict";
          ProtectHome = true;
          ProtectKernelTunables = true;
          ProtectKernelModules = true;
          ProtectControlGroups = true;
          RestrictRealtime = true;
          RestrictSUIDSGID = true;
          LockPersonality = true;
          ReadOnlyPaths = [ (toString s.dataDir) ];
        };
      };
    };

  builtServers = lib.mapAttrs mkServer enabledServers;
  updateCheckServers = lib.filterAttrs (
    _: s: s.autoUpdate && s.autoUpdateCheckTime != null
  ) enabledServers;
  pzmonitorServers = lib.filterAttrs (_: s: s.monitoring.pzmonitor.enable) enabledServers;
in
{
  options.services.project-zomboid.servers = lib.mkOption {
    type = lib.types.attrsOf (lib.types.submodule serverSubmodule);
    default = { };
    description = "Project Zomboid dedicated server instances managed by NixOS.";
  };

  config = lib.mkIf (enabledServers != { }) {
    assertions = lib.concatLists (lib.mapAttrsToList (_: built: built.assertions) builtServers);

    systemd.tmpfiles.rules =
      (lib.concatLists (lib.mapAttrsToList (_: built: built.tmpfilesRules) builtServers))
      ++ [
        # PZ's start-server.sh hardcodes #!/bin/bash
        "L+ /bin/bash - - - - ${pkgs.bash}/bin/bash"
      ];

    users.users = lib.mapAttrs' (
      _: s:
      lib.nameValuePair s.user {
        isSystemUser = true;
        group = s.group;
        home = toString s.dataDir;
        createHome = true;
        description = "Project Zomboid dedicated server (${s.serverName})";
      }
    ) enabledServers;

    users.groups = lib.mapAttrs' (_: s: lib.nameValuePair s.group { }) enabledServers;

    # PZ ships a dynamically linked JRE (jre64/bin/java)
    programs.nix-ld = {
      enable = true;
      libraries = with pkgs; [
        stdenv.cc.cc.lib
        zlib
      ];
    };

    networking.firewall = {
      allowedUDPPorts = lib.concatMap (
        s:
        if s.openFirewall then
          [
            s.ports.game
            s.ports.udp
          ]
          ++ (map (p: p.port) (lib.filter (p: p.protocol == "udp") s.ports.extra))
        else
          [ ]
      ) (lib.attrValues enabledServers);

      allowedTCPPorts = lib.concatMap (
        s:
        if s.openFirewall then map (p: p.port) (lib.filter (p: p.protocol == "tcp") s.ports.extra) else [ ]
      ) (lib.attrValues enabledServers);
    };

    systemd.services =
      (lib.mapAttrs' (name: built: lib.nameValuePair "project-zomboid-${name}" built.unit) builtServers)
      // (lib.mapAttrs' (
        name: built: lib.nameValuePair "project-zomboid-${name}-wipe-world" built.wipeWorldUnit
      ) builtServers)
      // (lib.mapAttrs' (
        name: _:
        lib.nameValuePair "project-zomboid-${name}-update-check" builtServers.${name}.updateCheckService
      ) updateCheckServers)
      // (lib.mapAttrs' (
        name: _: lib.nameValuePair "project-zomboid-${name}-pzmonitor" builtServers.${name}.pzmonitorService
      ) pzmonitorServers);

    systemd.timers = lib.mapAttrs' (
      name: _:
      lib.nameValuePair "project-zomboid-${name}-update-check" builtServers.${name}.updateCheckTimer
    ) updateCheckServers;
  };
}
