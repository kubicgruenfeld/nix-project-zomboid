"""Minimal pure-Python Source RCON client for Project Zomboid."""

from __future__ import annotations

import argparse
import socket
import struct
import sys
from pathlib import Path

SERVERDATA_AUTH = 3
SERVERDATA_AUTH_RESPONSE = 2
SERVERDATA_EXECCOMMAND = 2
SERVERDATA_RESPONSE_VALUE = 0


class RconError(RuntimeError):
    """Raised when an RCON connection, authentication, or command fails."""


def encode_packet(request_id: int, packet_type: int, body: str) -> bytes:
    payload = body.encode("utf-8")
    # length = 4 (id) + 4 (type) + len(payload) + 2 (null terminators)
    length = 4 + 4 + len(payload) + 2
    return struct.pack("<iii", length, request_id, packet_type) + payload + b"\x00\x00"


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    chunks: list[bytes] = []
    remaining = size
    while remaining > 0:
        chunk = sock.recv(remaining)
        if not chunk:
            raise RconError("RCON connection closed unexpectedly")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def decode_packet(sock: socket.socket) -> tuple[int, int, str]:
    header = _recv_exact(sock, 4)
    (length,) = struct.unpack("<i", header)
    if length < 10 or length > 1024 * 1024:
        raise RconError(f"Invalid RCON packet length: {length}")
    data = _recv_exact(sock, length)
    request_id, packet_type = struct.unpack("<ii", data[:8])
    body = data[8:-2].decode("utf-8", errors="replace")
    return request_id, packet_type, body


class RconClient:
    """Context-managed Source RCON client."""

    def __init__(self, host: str, port: int, password: str, timeout: float = 10.0) -> None:
        self.host = host
        self.port = port
        self.password = password
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._next_id = 1

    def __enter__(self) -> RconClient:
        self.connect()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def connect(self) -> None:
        sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        sock.settimeout(self.timeout)
        self._sock = sock

        auth_id = self._alloc_id()
        sock.sendall(encode_packet(auth_id, SERVERDATA_AUTH, self.password))

        # Source RCON may send an empty SERVERDATA_RESPONSE_VALUE before AUTH_RESPONSE.
        for _ in range(3):
            resp_id, resp_type, _ = decode_packet(sock)
            if resp_type == SERVERDATA_AUTH_RESPONSE:
                if resp_id == -1 or resp_id != auth_id:
                    self.close()
                    raise RconError("RCON authentication failed")
                return
        self.close()
        raise RconError("Did not receive RCON authentication response")

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock = None

    def _alloc_id(self) -> int:
        req_id = self._next_id
        self._next_id += 1
        return req_id

    def command(self, cmd: str) -> str:
        if self._sock is None:
            raise RconError("RCON client is not connected")
        req_id = self._alloc_id()
        self._sock.sendall(encode_packet(req_id, SERVERDATA_EXECCOMMAND, cmd))
        resp_id, _, body = decode_packet(self._sock)
        if resp_id != req_id:
            raise RconError(f"Unexpected RCON response ID {resp_id} (expected {req_id})")
        return body


def read_secret(path: str) -> str:
    return Path(path).read_text(encoding="utf-8").rstrip("\r\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Send a Source RCON command to Project Zomboid")
    parser.add_argument("--host", default="127.0.0.1", help="RCON host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=27015, help="RCON port (default: 27015)")
    pw_group = parser.add_mutually_exclusive_group(required=True)
    pw_group.add_argument("--password", help="RCON password")
    pw_group.add_argument("--password-file", help="Path to file containing the RCON password")
    parser.add_argument("--timeout", type=float, default=10.0, help="Socket timeout in seconds")
    parser.add_argument("command", nargs="+", help="Command to execute")
    args = parser.parse_args(argv)

    password = args.password if args.password is not None else read_secret(args.password_file)
    cmd = " ".join(args.command)
    try:
        with RconClient(args.host, args.port, password, timeout=args.timeout) as client:
            output = client.command(cmd)
            if output:
                print(output)
        return 0
    except (OSError, RconError) as exc:
        print(f"pz-rcon: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
