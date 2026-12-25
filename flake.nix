{
  description = "Declarative NixOS flake for running Project Zomboid dedicated servers";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";
  };

  outputs =
    {
      self,
      nixpkgs,
    }:
    let
      supportedSystems = [ "x86_64-linux" ];
      forAllSystems = nixpkgs.lib.genAttrs supportedSystems;
    in
    {
      nixosModules = {
        project-zomboid = import ./modules/project-zomboid.nix;
        default = self.nixosModules.project-zomboid;
      };

      packages = forAllSystems (
        system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in
        {
          pz-rcon = pkgs.writeShellApplication {
            name = "pz-rcon";
            runtimeInputs = [ pkgs.python3 ];
            text = ''
              exec python3 ${./scripts/rcon.py} "$@"
            '';
          };
          pzmonitor = pkgs.callPackage ./packages/pzmonitor.nix { };
          default = self.packages.${system}.pz-rcon;
        }
      );

      checks = forAllSystems (
        system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
          testSystem = nixpkgs.lib.nixosSystem {
            inherit system;
            modules = [
              self.nixosModules.default
              {
                nixpkgs.config.allowUnfree = true;
                system.stateVersion = "26.11";
                fileSystems."/" = {
                  device = "/dev/null";
                  fsType = "ext4";
                };
                boot.loader.grub.enable = false;

                services.project-zomboid.servers = {
                  main = {
                    adminPasswordFile = "/run/secrets/pz-admin";
                    joinPasswordFile = "/run/secrets/pz-join";
                    rconPasswordFile = "/run/secrets/pz-rcon";
                    beta = null;
                    jvm = {
                      minMemory = "4g";
                      maxMemory = "8g";
                    };
                    memoryLimit = "10G";
                    settings = {
                      Public = false;
                      PublicName = "Test Zomboid Server";
                      MaxPlayers = 16;
                      PVP = false;
                      PauseEmpty = true;
                    };
                    sandboxVars = {
                      Zombies = 3;
                      DayLength = 4;
                      ZombieLore = {
                        Speed = 2;
                        Strength = 2;
                      };
                      ZombieConfig = {
                        PopulationMultiplier = 1.5;
                      };
                    };
                    maps = [
                      "Muldraugh, KY"
                    ];
                    spawnRegions = [
                      {
                        name = "Muldraugh, KY";
                        file = "media/maps/Muldraugh, KY/spawnpoints.lua";
                      }
                    ];
                    workshopItems = [ "2169435993" ];
                    autoUpdateCheckTime = "04:00";
                    extraFiles."Lua/custom.ini".text = "enabled=true\n";
                    monitoring = {
                      prometheusPort = 9105;
                      pzmonitor.enable = true;
                    };
                  };
                };
              }
            ];
          };
        in
        {
          python-tests =
            pkgs.runCommand "nix-project-zomboid-python-tests"
              {
                nativeBuildInputs = [ pkgs.python3 ];
              }
              ''
                export PYTHONPATH="${./scripts}"
                python3 -m unittest discover -s ${./tests} -v
                touch $out
              '';

          nixos-module-eval = pkgs.runCommand "nix-project-zomboid-module-eval" { } ''
            test -n "${testSystem.config.systemd.services.project-zomboid-main.environment.PZ_CONFIG}"
            test -f "${testSystem.config.systemd.services.project-zomboid-main.environment.PZ_CONFIG}"
            echo "Evaluated config: ${testSystem.config.systemd.services.project-zomboid-main.environment.PZ_CONFIG}" > $out
          '';
        }
      );

      devShells = forAllSystems (
        system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in
        {
          default = pkgs.mkShell {
            packages = with pkgs; [
              python3
              nixfmt
              deadnix
              ruff
            ];
          };
        }
      );

      formatter = forAllSystems (system: nixpkgs.legacyPackages.${system}.nixfmt-tree);
    };
}
