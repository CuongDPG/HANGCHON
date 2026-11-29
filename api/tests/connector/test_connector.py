"""Kết nối Claude qua MCP + OAuth 2.1: siêu dữ liệu, luồng cấp quyền trọn vẹn, khoá, thu hồi, công cụ, phân quyền."""

from __future__ import annotations

import io
import json
import uuid
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.timeutil import now_utc
from tests.conftest import OWNER_EMAIL, OWNER_PASSWORD
from tests.connector.conftest import CALLBACK, authorize, call_tool, connect, pkce, query, register, rpc

pytestmark = pytest.mark.usefixtures("mcp_running")


def _data(res: dict) -> dict:
    assert not res.get("isError"), res
    return json.loads(res["content"][0]["text"])


# ---- siêu dữ liệu, 401 -------------------------------------------------------------------------------------------


async def test_metadata_documents(client: httpx.AsyncClient) -> None:
    base = settings.web_base_url.rstrip("/")
    for path in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/api/mcp"):
        r = await client.get(path)
        assert r.status_code == 200
        assert r.json()["resource"] == f"{base}/api/mcp"
        assert r.json()["authorization_servers"] == [base]
    r = await client.get("/.well-known/oauth-authorization-server")
    m = r.json()
    assert m["issuer"] == base and m["code_challenge_methods_supported"] == ["S256"]
    assert m["token_endpoint"] == f"{base}/api/oauth/token" and m["registration_endpoint"].endswith(
        "/api/oauth/register"
    )
    assert "none" in m["token_endpoint_auth_methods_supported"] and "offline_access" in m["scopes_supported"]
    assert "client_id_metadata_document_supported" not in m  # Claude dùng DCR


async def test_mcp_without_token_is_401_with_resource_metadata(client: httpx.AsyncClient) -> None:
    r = await rpc(client, None, "tools/list")
    assert r.status_code == 401
    www = r.headers["www-authenticate"]
    assert www.startswith("Bearer ") and 'resource_metadata="' in www
    assert "/.well-known/oauth-protected-resource/api/mcp" in www and "error=" not in www
    r = await rpc(client, "hca_khong-dung", "tools/list")
    assert r.status_code == 401 and 'error="invalid_token"' in r.headers["www-authenticate"]


# ---- luồng OAuth -------------------------------------------------------------------------------------------------


async def test_full_flow_register_authorize_token_refresh_revoke(
    client: httpx.AsyncClient, owner_client: httpx.AsyncClient
) -> None:
    client_id = await register(client)
    verifier, challenge = pkce()
    r = await authorize(client, client_id, challenge, resource=f"{settings.web_base_url}/api/mcp")
    assert r.status_code == 302
    loc = r.headers["location"]
    assert loc.startswith(f"{settings.web_base_url}/desk/ket-noi?req=")
    req = query(loc)["req"]

    # trang cấp quyền cần đăng nhập bàn làm việc
    assert (await client.get("/api/desk/connector/request", params={"req": req})).status_code == 401
    info = (await owner_client.get("/api/desk/connector/request", params={"req": req})).json()
    assert info["client_name"] == "Claude" and info["redirect_host"] == "claude.ai" and info["loopback"] is False
    assert info["role"] == "owner" and info["can"] and info["limits"]

    r = await owner_client.post("/api/desk/connector/approve", json={"req": req})
    q = query(r.json()["redirect_url"])
    assert r.json()["redirect_url"].startswith(CALLBACK + "?")
    assert q["state"] == "st-1" and q["iss"] == settings.web_base_url.rstrip("/")

    form = {"grant_type": "authorization_code", "code": q["code"], "redirect_uri": CALLBACK, "client_id": client_id}
    bad = await client.post("/api/oauth/token", data={**form, "code_verifier": pkce()[0]})
    assert bad.status_code == 400 and bad.json()["error"] == "invalid_grant"
    r = await client.post("/api/oauth/token", data={**form, "code_verifier": verifier})
    assert r.status_code == 200, r.text
    tok = r.json()
    assert tok["token_type"] == "Bearer" and tok["expires_in"] == 3600 and tok["refresh_token"]
    assert r.headers["cache-control"] == "no-store"

    r = await rpc(client, tok["access_token"], "tools/list")
    names = {t["name"] for t in r.json()["result"]["tools"]}
    assert {"today_overview", "pending_approvals", "list_orders", "cmd_control_set_autonomy"} <= names
    assert not {n for n in names if "publish" in n or "refund" in n or "delete" in n}

    # refresh: xoay khoá, khoá cũ hết hiệu lực
    r = await client.post("/api/oauth/token", data={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
                                                   "client_id": client_id})  # fmt: skip
    assert r.status_code == 200, r.text
    tok2 = r.json()
    assert tok2["refresh_token"] != tok["refresh_token"]
    r = await client.post("/api/oauth/token", data={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
                                                   "client_id": client_id})  # fmt: skip
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    assert (await rpc(client, tok2["access_token"], "tools/list")).status_code == 200
    # client không gửi client_id khi làm mới: lấy theo refresh token; client_id lạ thì invalid_client
    r = await client.post(
        "/api/oauth/token", data={"grant_type": "refresh_token", "refresh_token": tok2["refresh_token"]}
    )
    assert r.status_code == 200, r.text
    tok2 = r.json()
    r = await client.post("/api/oauth/token", data={"grant_type": "refresh_token", "refresh_token": tok2["refresh_token"],
                                                   "client_id": "hc-khong-co"})  # fmt: skip
    assert r.status_code == 401 and r.json()["error"] == "invalid_client"

    # thu hồi (RFC 7009) = mọi khoá của lần cấp quyền hết hiệu lực
    assert (await client.post("/api/oauth/revoke", data={"token": tok2["refresh_token"]})).status_code == 200
    assert (await rpc(client, tok2["access_token"], "tools/list")).status_code == 401
    assert (await rpc(client, tok["access_token"], "tools/list")).status_code == 401


async def test_code_is_single_use_and_reuse_revokes(client: httpx.AsyncClient, owner_client: httpx.AsyncClient) -> None:
    client_id = await register(client)
    verifier, challenge = pkce()
    req = query((await authorize(client, client_id, challenge)).headers["location"])["req"]
    code = query((await owner_client.post("/api/desk/connector/approve", json={"req": req})).json()["redirect_url"])[
        "code"
    ]
    form = {"grant_type": "authorization_code", "code": code, "client_id": client_id, "code_verifier": verifier}
    tok = (await client.post("/api/oauth/token", data=form)).json()
    again = await client.post("/api/oauth/token", data=form)
    assert again.status_code == 400 and again.json()["error"] == "invalid_grant"
    assert (await rpc(client, tok["access_token"], "tools/list")).status_code == 401


async def test_redirect_allowlist_and_loopback_any_port(
    client: httpx.AsyncClient, owner_client: httpx.AsyncClient
) -> None:
    r = await client.post("/api/oauth/register", json={"redirect_uris": ["https://evil.example/cb"]})
    assert r.status_code == 400 and r.json()["error"] == "invalid_redirect_uri"
    client_id = await register(client)
    _, challenge = pkce()
    r = await authorize(client, client_id, challenge, redirect="https://evil.example/cb")
    assert r.status_code == 400 and "evil" not in r.headers.get("location", "")
    # PKCE bắt buộc: lỗi gửi về redirect đã đăng ký
    r = await client.get("/api/oauth/authorize", params={"response_type": "code", "client_id": client_id,
                                                          "redirect_uri": CALLBACK, "state": "x"})  # fmt: skip
    assert r.status_code == 302 and query(r.headers["location"])["error"] == "invalid_request"
    # Claude Code: loopback, cổng đổi mỗi lần
    tok = await connect(client, owner_client, redirect="http://localhost:3118/callback")
    assert tok["access_token"]
    lb = await register(client, "http://127.0.0.1:5000/callback")
    r = await authorize(client, lb, challenge, redirect="http://127.0.0.1:61234/callback")
    req = query(r.headers["location"])["req"]
    info = (await owner_client.get("/api/desk/connector/request", params={"req": req})).json()
    assert info["loopback"] is True and info["redirect_host"] == "127.0.0.1"


async def test_deny_returns_access_denied(client: httpx.AsyncClient, owner_client: httpx.AsyncClient) -> None:
    client_id = await register(client)
    req = query((await authorize(client, client_id, pkce()[1])).headers["location"])["req"]
    r = await owner_client.post("/api/desk/connector/deny", json={"req": req})
    q = query(r.json()["redirect_url"])
    assert q["error"] == "access_denied" and q["state"] == "st-1"


async def test_password_change_cuts_access(client: httpx.AsyncClient, owner_client: httpx.AsyncClient) -> None:
    tok = await connect(client, owner_client)
    r = await owner_client.post("/api/desk/auth/password",
                                json={"current_password": OWNER_PASSWORD, "new_password": "matkhau-moi-456"})  # fmt: skip
    assert r.status_code == 204
    assert (await rpc(client, tok["access_token"], "tools/list")).status_code == 401
    r = await client.post("/api/oauth/token", data={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
                                                   "client_id": tok["client_id"]})  # fmt: skip
    assert r.json()["error"] == "invalid_grant"


async def test_connected_apps_list_and_revoke(
    client: httpx.AsyncClient, owner_client: httpx.AsyncClient, helper_client: httpx.AsyncClient
) -> None:
    mine = await connect(client, owner_client)
    theirs = await connect(client, helper_client)
    owner_view = (await owner_client.get("/api/desk/connector/grants")).json()
    helper_view = (await helper_client.get("/api/desk/connector/grants")).json()
    assert len(owner_view) == 2 and len(helper_view) == 1 and helper_view[0]["mine"]
    owner_grant = next(g for g in owner_view if g["mine"])
    assert (await helper_client.delete(f"/api/desk/connector/grants/{owner_grant['id']}")).status_code == 403
    assert (await owner_client.delete(f"/api/desk/connector/grants/{helper_view[0]['id']}")).status_code == 204
    assert (await rpc(client, theirs["access_token"], "tools/list")).status_code == 401
    assert (await rpc(client, mine["access_token"], "tools/list")).status_code == 200
    assert len((await owner_client.get("/api/desk/connector/grants")).json()) == 1


async def test_tokens_stored_hashed(client: httpx.AsyncClient, owner_client: httpx.AsyncClient) -> None:
    from app.modules.connector.models import OAuthToken

    tok = await connect(client, owner_client)
    async with SessionLocal() as s:
        hashes = set((await s.execute(select(OAuthToken.token_hash))).scalars())
    assert tok["access_token"] not in hashes and tok["refresh_token"] not in hashes and len(hashes) == 3


# ---- công cụ -----------------------------------------------------------------------------------------------------


@pytest.fixture
async def demo(owner, monkeypatch) -> None:
    from app.demo import seed_demo
    from app.seed import seed

    monkeypatch.setattr(settings, "owner_email", OWNER_EMAIL)
    monkeypatch.setattr(settings, "owner_password", OWNER_PASSWORD)
    async with SessionLocal() as db:
        await seed(db)
        await db.commit()
    await seed_demo()


READ_TOOLS = {
    "today_overview": {},
    "pending_approvals": {"limit": 5},
    "autonomy_table": {},
    "list_orders": {"status": "tat_ca", "limit": 5},
    "money_received": {"days": 30},
    "list_sourcing_briefs": {},
    "list_candidates": {"limit": 5},
    "selection_board": {"per_stage": 3},
    "list_products": {},
    "search_customers": {"limit": 3},
    "content_board": {"limit": 5},
    "post_metrics": {"days": 30},
    "cmd_control_ai_cost": {},
    "cmd_control_pending_summary": {},
    "cmd_orders_summary": {"scope": "today"},
}


async def test_read_tools_on_demo_data(client: httpx.AsyncClient, owner_client: httpx.AsyncClient, demo) -> None:
    from app.modules.control.models import AuditLog

    tok = (await connect(client, owner_client))["access_token"]
    out = {name: _data(await call_tool(client, tok, name, args)) for name, args in READ_TOOLS.items()}
    base = settings.web_base_url.rstrip("/")
    assert out["today_overview"]["pending"]["total"] > 0 and out["today_overview"]["stats"]
    assert out["pending_approvals"]["items"][0]["link"].startswith(f"{base}/desk/duyet?id=")
    assert out["list_orders"]["counts"]["tat_ca"] > 0 and out["list_orders"]["items"][0]["link"].startswith(
        f"{base}/desk/don-hang/"
    )
    assert out["money_received"]["total_vnd"] > 0
    assert out["list_sourcing_briefs"]["items"] and out["list_candidates"]["items"][0]["link"]
    assert set(out["selection_board"]["counts"]) >= {"candidate", "trial", "selected"}
    assert any(p["stock"] for p in out["list_products"]["items"])
    assert out["post_metrics"]["totals"]["posts"] > 0
    assert out["cmd_control_ai_cost"]["status"] == "done"
    assert out["content_board"]["items"][0]["channels"]

    cust = out["search_customers"]["items"][0]
    detail = _data(await call_tool(client, tok, "get_customer", {"customer_id": cust["id"]}))
    assert detail["name"] == cust["name"] and detail["link"].endswith(cust["id"])
    low = _data(await call_tool(client, tok, "list_products", {"low_stock_only": True}))
    assert "items" in low

    bad = await call_tool(client, tok, "list_orders", {"status": "khong-co"})
    assert bad["isError"] and "Tham số" in bad["content"][0]["text"]

    async with SessionLocal() as s:
        rows = list((await s.execute(select(AuditLog).where(AuditLog.action == "mcp.tool_call"))).scalars())
    assert len(rows) == len(READ_TOOLS) + 3
    assert all(r.data["source"] == "mcp" for r in rows) and any(not r.data["ok"] for r in rows)


async def test_write_tools_go_through_approvals(
    client: httpx.AsyncClient, owner_client: httpx.AsyncClient, demo
) -> None:
    from app.modules.catalog.models import Drop, DropStatus, Product, ProductStatus
    from app.modules.control.models import ApprovalItem, ApprovalStatus
    from app.modules.sourcing.models import SourcingBrief

    tok = (await connect(client, owner_client))["access_token"]
    async with SessionLocal() as s:
        product = (await s.execute(select(Product).where(Product.status == ProductStatus.PUBLISHED))).scalars().first()
    r = await owner_client.post("/api/desk/catalog/drops", json={
        "title": "Đồ bếp gọn thử MCP", "closes_at": (now_utc() + timedelta(days=3)).isoformat(),
        "items": [{"product_id": str(product.id), "slots_total": 5, "max_per_order": 2}]})  # fmt: skip
    assert r.status_code == 201, r.text
    draft = await _get(Drop, r.json()["id"])
    res = _data(await call_tool(client, tok, "cmd_catalog_open_drop", {"drop": draft.code[1:]}))
    assert res["status"] == "pending" and res["data"]["approval_item_id"]
    async with SessionLocal() as s:
        item = await s.get(ApprovalItem, uuid.UUID(res["data"]["approval_item_id"]))
        assert item.status == ApprovalStatus.PENDING and item.action == "catalog.open_drop"
        assert (await s.get(Drop, draft.id)).status == DropStatus.PENDING_REVIEW  # chưa mở cho tới khi chị duyệt

    before = await _count(SourcingBrief)
    res = _data(await call_tool(client, tok, "cmd_sourcing_new_brief", {"text": "bình giữ nhiệt inox dưới 200k"}))
    assert res["status"] == "done" and "/desk/san-hang/de/" in res["link"]
    assert await _count(SourcingBrief) == before + 1

    res = _data(
        await call_tool(client, tok, "add_candidate_by_link", {"url": "https://detail.1688.com/offer/123.html"})
    )
    run = _data(await call_tool(client, tok, "sourcing_run_status", {"run_id": res["run_id"]}))
    assert run["kind"] == "link_import" and run["status"] in ("queued", "running", "succeeded", "failed")
    assert (await call_tool(client, tok, "add_candidate_by_link", {"url": "http://x.test/a"}))["isError"]

    # chị đổi mức tự chủ được (lệnh đã có)
    res = _data(await call_tool(client, tok, "cmd_control_set_autonomy", {"action": "content.publish_post",
                                                                          "level": "ask"}))  # fmt: skip
    assert res["status"] == "done"


async def _get(model, id_: str):
    async with SessionLocal() as s:
        return await s.get(model, uuid.UUID(id_))


async def _count(model) -> int:
    async with SessionLocal() as s:
        return int((await s.execute(select(func.count()).select_from(model))).scalar_one())


async def test_find_by_image(client: httpx.AsyncClient, owner_client: httpx.AsyncClient, monkeypatch) -> None:
    from PIL import Image

    from app.modules.sourcing import gallery

    buf = io.BytesIO()
    Image.new("RGB", (32, 32), (200, 10, 10)).save(buf, "PNG")
    png = buf.getvalue()

    def fake_client() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(
            lambda req: httpx.Response(200, content=png, headers={"content-type": "image/png"})))  # fmt: skip

    async def public(_host: str) -> None:
        return None

    monkeypatch.setattr(gallery, "http_client", fake_client)
    monkeypatch.setattr(gallery, "_guard_host", public)
    tok = (await connect(client, owner_client))["access_token"]
    res = _data(await call_tool(client, tok, "find_by_image", {"image_url": "https://img.example.com/a.png"}))
    assert res["run_id"]
    run = _data(await call_tool(client, tok, "sourcing_run_status", {"run_id": res["run_id"]}))
    assert run["kind"] == "image_search"


async def test_helper_keeps_helper_limits(client: httpx.AsyncClient, helper_client: httpx.AsyncClient, demo) -> None:
    tok = (await connect(client, helper_client))["access_token"]
    for name, args in (("cmd_control_set_autonomy", {"action": "content.publish_post", "level": "auto"}),
                       ("cmd_finance_verify_backup", {})):  # fmt: skip
        res = await call_tool(client, tok, name, args)
        assert res["isError"] and "Chỉ chị" in res["content"][0]["text"], res
    assert _data(await call_tool(client, tok, "today_overview"))["pending"]["total"] > 0
