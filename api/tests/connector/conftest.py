"""Fixture cho connector: bộ quản lý phiên MCP của SDK chạy suốt phiên test (app thật chạy nó trong lifespan)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import secrets
from collections.abc import AsyncIterator
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

CALLBACK = "https://claude.ai/api/mcp/auth_callback"


@pytest.fixture(scope="session")
async def mcp_running() -> AsyncIterator[None]:
    """Vào/ra bộ quản lý phiên trong cùng một task (anyio không cho thoát task group ở task khác)."""
    from app.modules.connector.server import lifespan

    started, stop = asyncio.Event(), asyncio.Event()

    async def run() -> None:
        async with lifespan():
            started.set()
            await stop.wait()

    task = asyncio.create_task(run())
    await started.wait()
    yield
    stop.set()
    await task


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def query(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


async def register(client: httpx.AsyncClient, redirect: str = CALLBACK) -> str:
    r = await client.post("/api/oauth/register", json={"client_name": "Claude", "redirect_uris": [redirect]})
    assert r.status_code == 201, r.text
    return r.json()["client_id"]


async def authorize(client: httpx.AsyncClient, client_id: str, challenge: str, redirect: str = CALLBACK,
                    **extra: str) -> httpx.Response:  # fmt: skip
    params = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect, "code_challenge": challenge,
              "code_challenge_method": "S256", "state": "st-1", "scope": "hangchon offline_access", **extra}  # fmt: skip
    return await client.get("/api/oauth/authorize", params=params)


async def connect(client: httpx.AsyncClient, desk: httpx.AsyncClient, redirect: str = CALLBACK) -> dict:
    """Cả luồng: đăng ký → authorize → chị bấm Cho phép (phiên `desk`) → đổi mã lấy khoá."""
    client_id = await register(client, redirect)
    verifier, challenge = pkce()
    r = await authorize(client, client_id, challenge, redirect)
    assert r.status_code == 302, r.text
    req = query(r.headers["location"])["req"]
    r = await desk.post("/api/desk/connector/approve", json={"req": req})
    assert r.status_code == 200, r.text
    q = query(r.json()["redirect_url"])
    r = await client.post("/api/oauth/token", data={"grant_type": "authorization_code", "code": q["code"],
                          "redirect_uri": redirect, "client_id": client_id, "code_verifier": verifier})  # fmt: skip
    assert r.status_code == 200, r.text
    return {**r.json(), "client_id": client_id}


async def rpc(client: httpx.AsyncClient, token: str | None, method: str, params: dict | None = None) -> httpx.Response:
    headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return await client.post("/api/mcp", json=body, headers=headers)


async def call_tool(client: httpx.AsyncClient, token: str, name: str, args: dict | None = None) -> dict:
    r = await rpc(client, token, "tools/call", {"name": name, "arguments": args or {}})
    assert r.status_code == 200, r.text
    return r.json()["result"]
