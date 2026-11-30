"""«Gửi sang Hàng Chọn» qua MCP: clip_match + send_to_hangchon (cập nhật giữ điểm/giai đoạn, thêm vào đề, ứng viên lẻ)."""

from __future__ import annotations

import json
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.enums import SourcePlatform
from app.modules.control.models import AuditLog
from app.modules.sourcing.models import Candidate, CandidateStage, SourcingBrief
from tests.connector.conftest import call_tool, connect, rpc
from tests.sourcing.test_clip import IMG, OFFER, fake_images  # noqa: F401  (fixture)

pytestmark = pytest.mark.usefixtures("mcp_running", "fake_images")  # ảnh nguồn tải giả

PAGE = {
    "url": OFFER,
    "title": "不锈钢折叠晾衣架 阳台落地",
    "price": 38.5,
    "currency": "cny",
    "images": [IMG + "_400x400.jpg", "http://cbu01.alicdn.com/x.jpg", "https://evil.example/a.jpg"],
    "specs": {"材质": "不锈钢"},
    "seller": "义乌某某家居厂",
    "sold": 30000,
}


def _data(res: dict) -> dict:
    assert not res.get("isError"), res
    return json.loads(res["content"][0]["text"])


def _err(res: dict) -> str:
    assert res.get("isError"), res
    return res["content"][0]["text"]


async def test_tools_listed_and_link_tool_points_to_clip(client: httpx.AsyncClient, owner_client) -> None:
    tok = (await connect(client, owner_client))["access_token"]
    tools = {t["name"]: t for t in (await rpc(client, tok, "tools/list")).json()["result"]["tools"]}
    assert {"clip_match", "send_to_hangchon"} <= set(tools)
    assert "send_to_hangchon" in tools["add_candidate_by_link"]["description"]
    assert "clip_match" in tools["send_to_hangchon"]["description"]


async def test_standalone_then_update_keeps_score_and_stage(client: httpx.AsyncClient, owner_client) -> None:
    tok = (await connect(client, owner_client))["access_token"]
    m = _data(await call_tool(client, tok, "clip_match", {"url": OFFER}))
    assert m["candidate"] is None and m["platform"] == "1688" and m["external_id"] == "712345678901"

    # chưa có món, không nói thêm vào đâu → hỏi chị
    assert "hỏi chị" in _err(await call_tool(client, tok, "send_to_hangchon", PAGE))
    assert "chưa có" in _err(await call_tool(client, tok, "send_to_hangchon", {**PAGE, "mode": "update"}))

    res = _data(await call_tool(client, tok, "send_to_hangchon", {**PAGE, "mode": "standalone"}))
    assert res["status"] == "succeeded" and res["action"] == "thêm ứng viên lẻ"
    assert res["images"]["accepted"] == 1 and len(res["images"]["rejected"]) == 2
    assert {"price", "images", "seller", "sold"} <= set(res["filled"]) and "rating" in res["missing"]
    cid = res["candidate"]["id"]
    assert res["link"].endswith(f"/desk/san-hang/ung-vien/{cid}") and res["candidate"]["brief_id"] is None
    async with SessionLocal() as s:
        c = await s.get(Candidate, uuid.UUID(cid))
        assert c.price_amount == Decimal("38.5") and c.price_currency == "CNY" and c.sales_count == 30000
        assert c.seller_name == "义乌某某家居厂" and c.images == [IMG]
        c.ai_score, c.stage, c.title_vi = 82, CandidateStage.TRIAL, "Giá phơi chị đặt tên"
        await s.commit()

    m = _data(await call_tool(client, tok, "clip_match", {"url": OFFER}))
    assert m["candidate"]["id"] == cid and m["candidate"]["stage"] == "trial" and m["candidate"]["ai_score"] == 82

    # mode bỏ trống + đã có → cập nhật: số mới thắng, giữ điểm / giai đoạn / tên tiếng Việt
    res = _data(await call_tool(client, tok, "send_to_hangchon", {"url": OFFER, "title": "新标题", "price": 35,
                                                                  "currency": "CNY", "rating": 4.7}))  # fmt: skip
    assert res["action"] == "đã cập nhật ứng viên có sẵn" and res["candidate"]["id"] == cid
    async with SessionLocal() as s:
        c = await s.get(Candidate, uuid.UUID(cid))
        assert c.price_amount == Decimal("35") and float(c.rating) == 4.7 and c.sales_count == 30000
        assert c.ai_score == 82 and c.stage == CandidateStage.TRIAL and c.title_vi == "Giá phơi chị đặt tên"
        n = len((await s.execute(select(Candidate))).scalars().all())
        audits = (await s.execute(select(AuditLog).where(AuditLog.action == "mcp.tool_call"))).scalars().all()
    assert n == 1
    sends = [a for a in audits if a.entity_id == "send_to_hangchon"]
    assert sends and all(a.data["source"] == "mcp" for a in sends)


async def test_brief_mode_and_helper_permission(client: httpx.AsyncClient, helper_client) -> None:
    tok = (await connect(client, helper_client))["access_token"]  # người phụ giúp dùng được (như nút trên desk)
    async with SessionLocal() as s:
        brief = SourcingBrief(title="Giá phơi", raw_text="giá phơi inox")
        s.add(brief)
        await s.commit()
    assert "brief_id" in _err(await call_tool(client, tok, "send_to_hangchon", {**PAGE, "mode": "brief"}))
    res = _data(await call_tool(client, tok, "send_to_hangchon", {**PAGE, "brief_id": str(brief.id)}))
    assert res["action"] == "thêm vào đề" and res["candidate"]["brief_id"] == str(brief.id)
    m = _data(await call_tool(client, tok, "clip_match", {"url": OFFER}))
    assert m["candidate"]["brief"] == {"id": str(brief.id), "title": "Giá phơi"}
    # dữ liệu sai do ClipIn của bàn làm việc chặn (vd link không https)
    assert _err(
        await call_tool(client, tok, "send_to_hangchon", {**PAGE, "url": "http://x.test/a", "mode": "standalone"})
    )
    # không có khoá thì không gọi được
    assert (
        await rpc(client, None, "tools/call", {"name": "clip_match", "arguments": {"url": OFFER}})
    ).status_code == 401


async def test_existing_by_other_path_is_matched(client: httpx.AsyncClient, owner_client) -> None:
    async with SessionLocal() as s:
        s.add(Candidate(title_vi="Giá phơi có sẵn", source_platform=SourcePlatform.ALIBABA_1688,
                        source_external_id="712345678901", source_url="https://detail.1688.com/offer/712345678901.html"))  # fmt: skip
        await s.commit()
    tok = (await connect(client, owner_client))["access_token"]
    m = _data(await call_tool(client, tok, "clip_match", {"url": "https://detail.1688.com/offer/712345678901.html"}))
    assert m["candidate"]["title"] == "Giá phơi có sẵn" and m["candidate"]["brief"] is None
