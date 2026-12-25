"""Unit tests for the pure-Python Source RCON client."""

from __future__ import annotations

import socket
import threading
import unittest

import rcon


class TestRcon(unittest.TestCase):
    def test_encode_decode_roundtrip(self) -> None:
        client_sock, server_sock = socket.socketpair()
        try:
            packet = rcon.encode_packet(42, rcon.SERVERDATA_EXECCOMMAND, "players")
            client_sock.sendall(packet)
            req_id, pkt_type, body = rcon.decode_packet(server_sock)
            self.assertEqual(req_id, 42)
            self.assertEqual(pkt_type, rcon.SERVERDATA_EXECCOMMAND)
            self.assertEqual(body, "players")
        finally:
            client_sock.close()
            server_sock.close()

    def test_client_auth_and_command(self) -> None:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]

        def fake_server() -> None:
            conn, _ = listener.accept()
            with conn:
                req_id, pkt_type, body = rcon.decode_packet(conn)
                assert pkt_type == rcon.SERVERDATA_AUTH
                # Send empty response value then auth response (standard Source RCON)
                conn.sendall(rcon.encode_packet(req_id, rcon.SERVERDATA_RESPONSE_VALUE, ""))
                resp_id = req_id if body == "secret" else -1
                conn.sendall(rcon.encode_packet(resp_id, rcon.SERVERDATA_AUTH_RESPONSE, ""))
                if resp_id == -1:
                    return
                cmd_id, cmd_type, cmd = rcon.decode_packet(conn)
                assert cmd_type == rcon.SERVERDATA_EXECCOMMAND
                conn.sendall(rcon.encode_packet(cmd_id, rcon.SERVERDATA_RESPONSE_VALUE, f"ok:{cmd}"))

        thread = threading.Thread(target=fake_server, daemon=True)
        thread.start()
        try:
            with rcon.RconClient("127.0.0.1", port, "secret", timeout=5.0) as client:
                self.assertEqual(client.command("save"), "ok:save")
        finally:
            thread.join(timeout=2.0)
            listener.close()


if __name__ == "__main__":
    unittest.main()
