"""Unit tests for the companion Workshop Coffee MCP server."""

from __future__ import annotations

import asyncio
import importlib
import os
from pathlib import Path
import stat
import sys
import tempfile
import types
import unittest
from typing import Any


def _install_mcp_stubs() -> None:
    def mod(name: str) -> types.ModuleType:
        if name not in sys.modules:
            m = types.ModuleType(name)
            sys.modules[name] = m
        return sys.modules[name]

    httpx = mod("httpx")
    httpx.AsyncClient = object

    fastmcp = mod("mcp.server.fastmcp")

    class _FakeFastMCP:
        def __init__(self, name: str, **kw: Any) -> None:
            self.name = name
            self.settings = types.SimpleNamespace(host="0.0.0.0", port=8105, log_level="info")

        def tool(self):
            return lambda fn: fn

        def custom_route(self, path: str, methods: list[str] | None = None):
            return lambda fn: fn

    fastmcp.FastMCP = _FakeFastMCP
    ts = mod("mcp.server.transport_security")
    ts.TransportSecuritySettings = lambda **kw: kw

    req_mod = mod("starlette.requests")
    req_mod.Request = object
    resp_mod = mod("starlette.responses")

    class _JSONResponse:
        def __init__(self, content: Any, status_code: int = 200) -> None:
            self.content = content
            self.status_code = status_code

        async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
            await send({"type": "http.response.start", "status": self.status_code, "headers": []})
            await send({"type": "http.response.body", "body": b"{}"})

    resp_mod.JSONResponse = _JSONResponse


def _load_mcp_server():
    _install_mcp_stubs()
    src = str(Path(__file__).resolve().parent.parent / "mcp_server" / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    return importlib.import_module("workshop_coffee_mcp.server"), importlib.import_module("workshop_coffee_mcp.client")


SERVER, CLIENT = _load_mcp_server()


class TestMCPServer(unittest.TestCase):
    def test_write_tools_default_to_dry_run(self) -> None:
        res_skip = asyncio.run(SERVER.workshop_coffee_skip_delivery("ps_1", "2027-01-12T09:00:00Z"))
        self.assertTrue(res_skip["dry_run"])
        self.assertEqual(res_skip["preview"]["action"], "skip_delivery")

        res_pause = asyncio.run(SERVER.workshop_coffee_pause_subscription("ps_1", "2027-02-01"))
        self.assertTrue(res_pause["dry_run"])

        res_send = asyncio.run(SERVER.workshop_coffee_send_now("ps_1"))
        self.assertTrue(res_send["dry_run"])

        res_swap = asyncio.run(SERVER.workshop_coffee_swap_item("ps_1", "li_1", "999"))
        self.assertTrue(res_swap["dry_run"])

    def test_update_credentials_persists_with_0600(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_dir = os.environ.get("WORKSHOP_COFFEE_DATA_DIR")
            os.environ["WORKSHOP_COFFEE_DATA_DIR"] = tmp
            try:
                dry = asyncio.run(
                    SERVER.workshop_coffee_update_credentials(cookie="abc=123", confirm=False)
                )
                self.assertTrue(dry["dry_run"])
                self.assertFalse((Path(tmp) / "session.json").exists())

                saved = asyncio.run(
                    SERVER.workshop_coffee_update_credentials(
                        cookie="abc=123",
                        shopify_id="555",
                        signature="sig555",
                        exp=1800000000000,
                        confirm=True,
                    )
                )
                self.assertFalse(saved["dry_run"])
                sess_path = Path(tmp) / "session.json"
                self.assertTrue(sess_path.exists())
                mode = stat.S_IMODE(sess_path.stat().st_mode)
                self.assertEqual(mode, 0o600)
                loaded = CLIENT.load_session()
                self.assertEqual(loaded["cookie"], "abc=123")
                self.assertEqual(loaded["shopify_id"], "555")
            finally:
                if old_dir is None:
                    os.environ.pop("WORKSHOP_COFFEE_DATA_DIR", None)
                else:
                    os.environ["WORKSHOP_COFFEE_DATA_DIR"] = old_dir

    def test_bearer_auth_middleware(self) -> None:
        called = {"downstream": False, "status": None}

        async def downstream(scope, receive, send):
            called["downstream"] = True

        mw = SERVER._BearerAuthMiddleware(downstream, "secret-token")

        async def send(msg):
            if msg["type"] == "http.response.start":
                called["status"] = msg["status"]

        # Public /health passes without token
        asyncio.run(mw({"type": "http", "path": "/health", "headers": []}, None, send))
        self.assertTrue(called["downstream"])

        # /mcp without token returns 401
        called["downstream"] = False
        asyncio.run(mw({"type": "http", "path": "/mcp", "headers": []}, None, send))
        self.assertFalse(called["downstream"])
        self.assertEqual(called["status"], 401)

        # /mcp with valid bearer token passes
        asyncio.run(
            mw(
                {"type": "http", "path": "/mcp", "headers": [(b"authorization", b"Bearer secret-token")]},
                None,
                send,
            )
        )
        self.assertTrue(called["downstream"])

    def test_minor_units_and_loyalty_helpers(self) -> None:
        self.assertEqual(CLIENT._minor_to_major("2600"), 26.0)
        self.assertEqual(CLIENT._minor_to_major("12.50"), 12.5)
        self.assertEqual(CLIENT._minor_to_major(89050), 890.5)
        loyalty = CLIENT._parse_loyalty(
            {
                "status": "ENABLED",
                "incentives": [
                    {"id": "1", "costInPoints": 500, "priceRule": {"type": "fixed_amount", "value": "-5"}},
                    {"id": "2", "costInPoints": 1000, "priceRule": {"type": "fixed_amount", "value": "-10"}},
                ],
            },
            {"orgPoints": 2300},
            currency="GBP",
        )
        self.assertEqual(loyalty["points"], 2300)
        self.assertEqual(loyalty["estimated_credit_value"], 23.0)
        self.assertEqual(loyalty["best_redeemable_reward"], "£10 off (1000 pts)")


if __name__ == "__main__":
    unittest.main()
