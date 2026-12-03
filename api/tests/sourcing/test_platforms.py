"""«Tìm trên»: chị chọn nhanh sàn cho từng đề — giữ qua các lần AI hiểu lại đề, về «Tự động», bỏ qua sàn chưa kết nối,
chọn khi tạo đề, lệnh bằng lời / MCP và câu «chỉ tìm trên …»."""

from __future__ import annotations

import uuid

from app.modules.control.registry import CommandContext
from app.modules.sourcing.actions import NewBriefParams, _new_brief
from app.modules.sourcing.models import SourcingBrief
from tests.sourcing.util import API, new_brief

SOURCES = "/api/desk/control/sources"


async def _patch(client, brief_id: str, body: dict) -> dict:
    r = await client.patch(f"{API}/briefs/{brief_id}", json=body)
    assert r.status_code == 200, r.text
    return r.json()


async def test_platform_options_follow_source_settings(owner_client):
    r = await owner_client.get(f"{API}/platforms")
    assert r.status_code == 200, r.text
    opts = {o["platform"]: o for o in r.json()}
    assert opts["1688"]["label"] == "1688" and opts["amazon_jp"]["label"] == "Amazon Nhật"
    assert all(o["usable"] for o in opts.values())  # giả lập: sàn nào cũng tìm được
    # Rakuten đi Rakuten API nhưng chưa có khoá → chưa tìm được
    await owner_client.patch(f"{SOURCES}/platforms/rakuten", json={"driver": "rakuten"})
    opts = {o["platform"]: o for o in (await owner_client.get(f"{API}/platforms")).json()}
    assert not opts["rakuten"]["usable"] and opts["1688"]["usable"]
    # tự động bỏ sàn chưa kết nối
    b = await new_brief(owner_client, "tìm bình giữ nhiệt hàng Nhật đánh giá tốt")
    assert b["platforms"] == ["amazon_jp"]


async def test_manual_platforms_survive_reinterpret_and_back_to_auto(owner_client):
    b = await new_brief(owner_client)
    assert set(b["platforms"]) == {"1688", "taobao", "rakuten", "amazon_jp"} and not b["filters"].get(
        "platforms_manual"
    )
    nb = await _patch(owner_client, b["id"], {"platforms": ["rakuten"]})
    assert nb["platforms"] == ["rakuten"] and nb["filters"]["platforms_manual"] is True
    # AI hiểu lại đề, đổi xuất xứ: lựa chọn của chị vẫn giữ
    r = await owner_client.post(
        f"{API}/briefs/{b['id']}/reinterpret", json={"text": "tìm giá phơi inox hàng xưởng Trung Quốc dưới 300k"}
    )
    assert r.status_code == 200 and r.json()["filters"]["origins"] == ["cn"]
    assert r.json()["platforms"] == ["rakuten"] and r.json()["filters"]["platforms_manual"]
    # sửa chip xuất xứ cũng không đổi
    nb = await _patch(owner_client, b["id"], {"filters": {"origins": ["jp"]}})
    assert nb["platforms"] == ["rakuten"]
    # không được bỏ hết
    r = await owner_client.patch(f"{API}/briefs/{b['id']}", json={"platforms": []})
    assert r.status_code == 400 and "ít nhất một sàn" in r.json()["detail"]
    # về «Tự động»: tính lại theo xuất xứ đang có
    nb = await _patch(owner_client, b["id"], {"platforms_auto": True})
    assert nb["platforms"] == ["rakuten", "amazon_jp"] and "platforms_manual" not in nb["filters"]


async def test_run_uses_manual_platforms_and_skips_unconfigured(owner_client):
    b = await new_brief(owner_client)
    await _patch(owner_client, b["id"], {"platforms": ["1688", "rakuten"]})
    run = (await owner_client.post(f"{API}/briefs/{b['id']}/run")).json()
    assert run["status"] == "succeeded", run
    assert run["platforms"] == ["1688", "rakuten"] and run["progress"]["total"] == 2
    items = (await owner_client.get(f"{API}/briefs/{b['id']}/candidates", params={"size": 50})).json()["items"]
    assert items and {c["source_platform"] for c in items} <= {"1688", "rakuten"}
    # Rakuten chuyển sang Rakuten API chưa có khoá → lượt sau bỏ qua, không lỗi
    await owner_client.patch(f"{SOURCES}/platforms/rakuten", json={"driver": "rakuten"})
    run = (await owner_client.post(f"{API}/briefs/{b['id']}/run")).json()
    assert run["status"] == "succeeded", run
    assert run["progress"]["skipped"] == ["Rakuten"] and "Bỏ qua Rakuten" in run["progress"]["note"]
    assert not run["error"]


async def test_only_unconfigured_platform_is_not_an_error(owner_client):
    await owner_client.patch(f"{SOURCES}/platforms/rakuten", json={"driver": "rakuten"})
    b = await new_brief(owner_client)
    await _patch(owner_client, b["id"], {"platforms": ["rakuten"]})
    run = (await owner_client.post(f"{API}/briefs/{b['id']}/run")).json()
    assert run["status"] == "succeeded" and run["found_count"] == 0 and not run["error"]
    assert "Bỏ qua Rakuten" in run["progress"]["note"]


async def test_create_with_platforms(owner_client):
    r = await owner_client.post(f"{API}/briefs", json={"text": "tìm hộp cơm inox hàng Nhật", "platforms": ["1688"]})
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["platforms"] == ["1688"] and b["filters"]["platforms_manual"] is True
    assert b["filters"]["origins"] == ["jp"]  # AI vẫn hiểu xuất xứ, sàn giữ theo chị
    r = await owner_client.post(f"{API}/briefs", json={"text": "tìm hộp cơm inox", "platforms": ["shopee_x"]})
    assert r.status_code == 422


async def test_parse_only_platforms_sets_manual(owner_client):
    b = await new_brief(owner_client, "tìm bình giữ nhiệt inox, chỉ tìm trên 1688 và Rakuten")
    assert b["platforms"] == ["1688", "rakuten"] and b["filters"]["platforms_manual"] is True
    b = await new_brief(owner_client, "tìm bình giữ nhiệt inox hàng Nhật")
    assert b["platforms"] == ["rakuten", "amazon_jp"] and not b["filters"].get("platforms_manual")


async def test_new_brief_command_accepts_platform_names(owner, db):
    ctx = CommandContext(db=db, user=owner, text="săn bình giữ nhiệt")
    res = await _new_brief(
        ctx, NewBriefParams(text="săn bình giữ nhiệt inox", platforms=["Rakuten", "amazon nhật", "ebay"])
    )
    brief = await db.get(SourcingBrief, uuid.UUID(res.data["brief_id"]))
    assert brief.platforms == ["rakuten", "amazon_jp"] and brief.filters["platforms_manual"]
    assert "Chỉ tìm trên Rakuten, Amazon Nhật" in res.message and "«ebay»" in res.message


async def test_auto_brief_drops_unconfigured_platform_at_run(owner_client):
    b = await new_brief(owner_client, "tìm bình giữ nhiệt hàng Nhật đánh giá tốt")
    assert b["platforms"] == ["rakuten", "amazon_jp"]
    await owner_client.patch(f"{SOURCES}/platforms/rakuten", json={"driver": "rakuten"})
    run = (await owner_client.post(f"{API}/briefs/{b['id']}/run")).json()
    assert run["platforms"] == ["amazon_jp"] and run["status"] == "succeeded" and not run["progress"].get("skipped")
