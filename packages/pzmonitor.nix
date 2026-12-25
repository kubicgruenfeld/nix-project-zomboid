{
  lib,
  buildGoModule,
  fetchFromGitHub,
}:

buildGoModule rec {
  pname = "pzmonitor";
  version = "0.2.0";

  src = fetchFromGitHub {
    owner = "MarioMoura";
    repo = "pzmonitor";
    rev = "v${version}";
    hash = "sha256-L+S7lUr2VWbzmNONqm+U9yOAw+7fdO/h316uk+rR4G8=";
  };

  vendorHash = "sha256-m+eu2FAdBRexAVjwiMR07wLHvzWrPCKUQbaY0g6rguk=";

  ldflags = [
    "-s"
    "-w"
  ];

  meta = {
    description = "Prometheus exporter for Project Zomboid dedicated servers";
    homepage = "https://github.com/MarioMoura/pzmonitor";
    license = lib.licenses.mit;
    mainProgram = "pzmonitor";
  };
}
