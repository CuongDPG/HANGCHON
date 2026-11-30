"""Công cụ MCP cho Claude: lớp mỏng trên API bàn làm việc và sổ lệnh bằng lời (control INTENTS).

- Công cụ đọc gọi chính API `/api/desk/**` trong tiến trình, bằng phiên ngắn hạn của người đã cấp quyền: cùng quyền,
  cùng dữ liệu như bàn làm việc (người phụ giúp bị chặn đúng chỗ bàn làm việc chặn), không chép logic nghiệp vụ.
- Công cụ ghi = mọi lệnh bằng lời đã đăng ký (tự thêm khi có lệnh mới) + thêm ứng viên bằng link / bằng ảnh.
  Việc cần chị duyệt vẫn vào «Chờ duyệt» (lệnh tự đi qua control.propose); không có công cụ đăng bài, hoàn tiền, xoá,
  đổi khoá hay cài đặt (trừ mức tự chủ, vốn là một lệnh bằng lời chỉ chị dùng được).
- Kết quả là JSON gọn kèm link mở thẳng trên bàn làm việc.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.core.timeutil import now_utc
from app.modules.connector.oauth import issuer
from app.modules.control.models import User

# ---- khung -------------------------------------------------------------------------------------------------------


class ToolFailure(Exception):
    """Lỗi đọc được cho Claude (thường là câu tiếng Việt của API bàn làm việc)."""


class NoParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass
class ToolCtx:
    db: AsyncSession
    user: User
    client_name: str

    def _client(self) -> httpx.AsyncClient:
        from app.main import app  # nạp muộn: app.main nạp mọi module, kể cả module này

        token = create_access_token(self.user.id, self.user.role.value, self.user.password_hash, minutes=5)
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://desk.internal",
            headers={"Authorization": f"Bearer {token}"},
            timeout=60,
        )

    async def call(self, method: str, path: str, **kw: Any) -> Any:
        """Gọi API bàn làm việc như chính người đã cấp quyền; lỗi → ToolFailure với lời của API."""
        if "params" in kw:
            kw["params"] = {k: v for k, v in kw["params"].items() if v is not None}
        async with self._client() as c:
            r = await c.request(method, path, **kw)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail")
            except ValueError:
                detail = None
            raise ToolFailure(detail if isinstance(detail, str) else f"Bàn làm việc trả lỗi {r.status_code}.")
        return r.json() if r.content else None

    async def get(self, path: str, **params: Any) -> Any:
        return await self.call("GET", path, params=params)


ToolFn = Callable[[ToolCtx, Any], Awaitable[dict[str, Any]]]


@dataclass
class ToolSpec:
    name: str
    title: str
    description: str
    params: type[BaseModel]
    fn: ToolFn
    read_only: bool = True
    extra: dict[str, Any] = field(default_factory=dict)

    def input_schema(self) -> dict[str, Any]:
        schema = self.params.model_json_schema()
        schema.setdefault("properties", {})
        schema["type"] = "object"
        return schema


TOOLS: dict[str, ToolSpec] = {}


def tool(name: str, title: str, description: str, params: type[BaseModel] = NoParams, *, read_only: bool = True):
    def deco(fn: ToolFn) -> ToolFn:
        TOOLS[name] = ToolSpec(name=name, title=title, description=description, params=params, fn=fn,
                               read_only=read_only)  # fmt: skip
        return fn

    return deco


def link(path: str | None) -> str | None:
    if not path:
        return None
    return path if path.startswith("http") else f"{issuer()}{path}"


def _at(v: str | None) -> datetime:
    return datetime.fromisoformat(v) if v else datetime.min.replace(tzinfo=UTC)


def _trim(s: Any, n: int = 200) -> Any:
    return s[: n - 1] + "…" if isinstance(s, str) and len(s) > n else s


Limit = Field(default=20, ge=1, le=50, description="Số dòng tối đa trả về")


# ---- Hôm nay, chờ duyệt ------------------------------------------------------------------------------------------


def _approval(i: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": i["id"],
        "title": i["title"],
        "summary": _trim(i.get("summary")),
        "kind": i.get("action_label"),
        "group": i.get("action_group"),
        "priority": i.get("priority"),
        "always_ask": i.get("locked"),
        "created_at": i.get("created_at"),
        "link": link(f"/desk/duyet?id={i['id']}"),
    }


@tool(
    "today_overview",
    "Hôm nay",
    "Tổng quan «Hôm nay» trên bàn làm việc của chị: số việc chờ chị duyệt (và vài việc đầu), việc AI đã tự làm hôm "
    "nay, các số liệu nhanh (đơn, doanh thu, săn hàng, khách...) và chi phí AI tháng này. Dùng khi chị hỏi chung "
    "«hôm nay có gì», «tình hình cửa hàng thế nào».",
)
async def _today(ctx: ToolCtx, _: NoParams) -> dict[str, Any]:
    t = await ctx.get("/api/desk/control/today")
    labels = {g["key"]: g["label"] for g in t.get("stat_groups", [])}
    return {
        "date": t["date"],
        "pending": {"total": t["pending"]["total"], "first": [_approval(i) for i in t["pending"]["items"][:5]]},
        "ai_done_today": {
            "total": t["ai_done"]["total"],
            "by_kind": [{"label": g["label"], "count": g["count"]} for g in t["ai_done"].get("groups", [])],
        },
        "stats": [
            {
                "group": labels.get(s.get("group") or ""),
                "label": s["label"],
                "value": s["value"],
                "format": s["format"],
                "new_since_last_seen": s.get("new"),
                "link": link(s.get("href")),
            }
            for s in t["stats"]
        ],
        "ai_cost": t["ai_cost"],
        "link": link("/desk"),
    }


class ApprovalsParams(BaseModel):
    module: str | None = Field(
        default=None, description="Chỉ lấy việc của một khu: content, inbox, catalog, orders, supply, crm, sourcing..."
    )
    limit: int = Limit


@tool(
    "pending_approvals",
    "Việc chờ duyệt",
    "Danh sách việc đang chờ chị duyệt (bài đăng, trả lời khách, mở đợt, đặt hàng NCC...) kèm số việc theo loại. "
    "Chỉ để xem: duyệt / sửa / trả lại thì chị bấm link mở trên bàn làm việc.",
    ApprovalsParams,
)
async def _approvals(ctx: ToolCtx, p: ApprovalsParams) -> dict[str, Any]:
    page = await ctx.get("/api/desk/control/approvals", size=p.limit, module=p.module)
    groups = await ctx.get("/api/desk/control/approvals/groups")
    return {
        "total": page["total"],
        "by_kind": [{"label": g["label"], "group": g["group"], "count": g["count"]} for g in groups],
        "items": [_approval(i) for i in page["items"]],
        "link": link("/desk/duyet"),
    }


@tool(
    "autonomy_table",
    "Bảng mức tự chủ",
    "Bảng mức tự chủ của AI: từng việc (khoá hành động), mức hiện tại auto / ask / off / locked_ask. Dùng để biết khoá "
    "hành động đúng trước khi gọi control_set_autonomy.",
)
async def _autonomy(ctx: ToolCtx, _: NoParams) -> dict[str, Any]:
    rows = await ctx.get("/api/desk/control/autonomy")
    return {
        "items": [
            {
                "action": r["action"],
                "label": r["label"],
                "group": r["group"],
                "level": r["level"],
                "locked": r["locked"],
                "customer_facing": r["customer_facing"],
            }
            for r in rows
        ],
        "link": link("/desk/tro-giup-ai"),
    }


# ---- đơn hàng ----------------------------------------------------------------------------------------------------


class OrdersParams(BaseModel):
    status: Literal["nhap", "cho_thanh_toan", "cho_hang", "cho_giao", "dang_giao", "xong", "huy", "tat_ca"] = Field(
        default="tat_ca",
        description="Nhóm trạng thái: nhap (đơn nháp) · cho_thanh_toan · cho_hang (chờ hàng về) · cho_giao · dang_giao · "
        "xong · huy · tat_ca",
    )
    q: str | None = Field(default=None, max_length=100, description="Tìm theo mã đơn, tên hoặc số điện thoại khách")
    limit: int = Limit


@tool(
    "list_orders",
    "Đơn hàng",
    "Đơn hàng mọi kênh: số đơn theo từng nhóm trạng thái và danh sách đơn (mã, khách, tổng tiền, đã trả, món) lọc theo "
    "nhóm hoặc tìm theo mã / tên / số điện thoại.",
    OrdersParams,
)
async def _orders(ctx: ToolCtx, p: OrdersParams) -> dict[str, Any]:
    counts = await ctx.get("/api/desk/orders/counts")
    page = await ctx.get("/api/desk/orders", nhom=p.status, q=p.q, size=p.limit)
    return {
        "counts": counts,
        "total": page["total"],
        "items": [
            {
                "code": o["code"],
                "status": o["status_label"],
                "customer": o["recipient_name"],
                "channel": o["channel"],
                "total_vnd": o["total_vnd"],
                "paid_vnd": o["paid_vnd"],
                "items": o["items_summary"],
                "placed_at": o["placed_at"],
                "drop": o.get("drop_code"),
                "missing_info": o.get("missing_info") or None,
                "link": link(f"/desk/don-hang/{o['id']}"),
            }
            for o in page["items"]
        ],
        "link": link("/desk/don-hang"),
    }


class MoneyParams(BaseModel):
    days: int = Field(default=7, ge=1, le=90, description="Tính tiền về trong bao nhiêu ngày gần nhất")


@tool(
    "money_received",
    "Tiền về",
    "Tiền khách đã trả (chuyển khoản, COD) đã khớp vào đơn trong N ngày gần nhất: tổng, theo cách trả, vài khoản gần "
    "nhất; kèm số khoản tiền đang chờ chị xem (khớp chưa chắc).",
    MoneyParams,
)
async def _money(ctx: ToolCtx, p: MoneyParams) -> dict[str, Any]:
    since = now_utc() - timedelta(days=p.days)
    rows: list[dict[str, Any]] = []
    page = 1
    while True:  # danh sách mới nhất trước: dừng khi qua mốc thời gian
        res = await ctx.get("/api/desk/orders/payments", status="matched", size=200, page=page)
        rows += [r for r in res["items"] if r["direction"] == "in" and _at(r["received_at"]) >= since]
        if page >= res["pages"] or (res["items"] and _at(res["items"][-1]["received_at"]) < since):
            break
        page += 1
    by_method: dict[str, int] = {}
    for r in rows:
        by_method[r["method"]] = by_method.get(r["method"], 0) + r["amount_vnd"]
    counts = await ctx.get("/api/desk/orders/counts")
    return {
        "days": p.days,
        "total_vnd": sum(r["amount_vnd"] for r in rows),
        "payments": len(rows),
        "by_method_vnd": by_method,
        "needs_review": counts.get("payments_to_review", 0),
        "latest": [
            {
                "order": r.get("order_code"),
                "amount_vnd": r["amount_vnd"],
                "method": r["method"],
                "received_at": r["received_at"],
            }
            for r in rows[:10]
        ],
        "link": link("/desk/don-hang/nhan-tien"),
    }


# ---- săn hàng, bảng chọn -----------------------------------------------------------------------------------------


class BriefsParams(BaseModel):
    status: Literal["draft", "active", "paused", "done", "archived"] | None = Field(
        default=None, description="Bỏ trống = mọi đề trừ đề đã cất"
    )
    limit: int = Limit


@tool(
    "list_sourcing_briefs",
    "Đề săn hàng",
    "Các đề săn hàng (tiêu chí chị dặn tìm một món): cách AI hiểu, số ứng viên đã tìm, số món đã chọn, lượt tìm gần nhất.",
    BriefsParams,
)
async def _briefs(ctx: ToolCtx, p: BriefsParams) -> dict[str, Any]:
    page = await ctx.get("/api/desk/sourcing/briefs", status=p.status, size=p.limit)
    return {
        "total": page["total"],
        "items": [
            {
                "id": b["id"],
                "title": b["title"],
                "status": b["status"],
                "understood_as": _trim(b.get("interpretation")),
                "target_landed_cost_max_vnd": b.get("target_landed_cost_max_vnd"),
                "candidates": b["candidate_count"],
                "selected": b["selected_count"],
                "last_run": {"status": b["last_run"]["status"], "at": b["last_run"].get("finished_at")}
                if b.get("last_run")
                else None,
                "link": link(f"/desk/san-hang/de/{b['id']}"),
            }
            for b in page["items"]
        ],
        "link": link("/desk/san-hang"),
    }


class CandidatesParams(BaseModel):
    brief_id: uuid.UUID | None = Field(default=None, description="Chỉ ứng viên của một đề (id từ list_sourcing_briefs)")
    stage: Literal["candidate", "sample", "trial", "selected", "rejected"] | None = Field(
        default=None, description="candidate (mới tìm) · sample (mua mẫu) · trial (đang thử) · selected · rejected"
    )
    limit: int = Limit


@tool(
    "list_candidates",
    "Ứng viên",
    "Ứng viên săn được: tên, sàn, giá gốc, giá về tay ước tính (VND), đánh giá, điểm AI xếp hạng, điểm chấm đủ "
    "(score_total, thang 100), giai đoạn trên bảng chọn.",
    CandidatesParams,
)
async def _candidates(ctx: ToolCtx, p: CandidatesParams) -> dict[str, Any]:
    page = await ctx.get(
        "/api/desk/sourcing/candidates", brief_id=str(p.brief_id) if p.brief_id else None, stage=p.stage, size=p.limit
    )
    return {
        "total": page["total"],
        "items": [
            {
                "id": c["id"],
                "title": c.get("title_vi") or c.get("title_original"),
                "stage": c["stage"],
                "platform": c["source_platform"],
                "price": f"{c['price_amount']} {c['price_currency']}" if c.get("price_amount") else None,
                "landed_estimate_vnd": c.get("landed_estimate_vnd"),
                "rating": c.get("rating"),
                "reviews": c.get("review_count"),
                "ai_score": c.get("ai_score"),
                "score_total": c.get("score_total"),
                "assessment": c.get("assessment_status"),
                "why": _trim(c.get("rank_reason"), 160),
                "link": link(f"/desk/san-hang/ung-vien/{c['id']}"),
            }
            for c in page["items"]
        ],
    }


class BoardParams(BaseModel):
    stage: Literal["candidate", "sample", "trial", "selected", "rejected"] | None = Field(
        default=None, description="Chỉ một cột; bỏ trống = mọi cột"
    )
    per_stage: int = Field(default=10, ge=1, le=50, description="Số món tối đa mỗi cột")


@tool(
    "selection_board",
    "Bảng chọn",
    "Bảng chọn của chị: số món ở từng giai đoạn (ứng viên → mua mẫu → đang thử → đã chọn / đã loại) và các món trong "
    "mỗi cột (ngày thử thứ mấy, ghi chú thử gần nhất, giá về tay, con dấu «chọn n/m»).",
    BoardParams,
)
async def _board(ctx: ToolCtx, p: BoardParams) -> dict[str, Any]:
    b = await ctx.get("/api/desk/selection/board")
    cols = {k: v for k, v in b["columns"].items() if p.stage is None or k == p.stage}
    return {
        "counts": b["counts"],
        "trial_days": b["trial_days"],
        "columns": {
            k: [
                {
                    "id": c["id"],
                    "title": c["title"],
                    "ai_score": c.get("ai_score"),
                    "trial_day": c.get("trial_day"),
                    "notes": c.get("note_count"),
                    "last_note": _trim(c.get("last_note"), 160),
                    "landed_cost_vnd": c.get("landed_cost_vnd"),
                    "seal": f"{c['seal']['chosen']}/{c['seal']['total']}" if c.get("seal") else None,
                    "link": link(f"/desk/ban-chon/{c['id']}"),
                }
                for c in v[: p.per_stage]
            ]
            for k, v in cols.items()
        },
        "link": link("/desk/ban-chon"),
    }


class RunParams(BaseModel):
    run_id: uuid.UUID = Field(description="run_id trả về từ add_candidate_by_link / find_by_image")


@tool(
    "sourcing_run_status",
    "Tiến độ lượt tìm",
    "Xem một lượt tìm / lượt đọc link / lượt tìm bằng ảnh đã chạy tới đâu (queued, running, succeeded, failed) và "
    "ứng viên đã lưu. Dùng sau add_candidate_by_link hoặc find_by_image.",
    RunParams,
)
async def _run(ctx: ToolCtx, p: RunParams) -> dict[str, Any]:
    r = await ctx.get(f"/api/desk/sourcing/runs/{p.run_id}")
    prog = r.get("progress") or {}
    ids = prog.get("candidate_ids") or []
    return {
        "run_id": r["id"],
        "kind": r["kind"],
        "status": r["status"],
        "error": r.get("error"),
        "progress": {k: v for k, v in prog.items() if k != "candidate_ids"},
        "candidates": [{"id": i, "link": link(f"/desk/san-hang/ung-vien/{i}")} for i in ids[:20]],
        "link": link(f"/desk/san-hang/de/{r['brief_id']}" if r.get("brief_id") else "/desk/san-hang"),
    }


# ---- sản phẩm, tồn kho -------------------------------------------------------------------------------------------


class ProductsParams(BaseModel):
    q: str | None = Field(default=None, max_length=120, description="Tìm theo tên món")
    status: Literal["draft", "pending_review", "published", "paused", "stopped", "archived"] | None = None
    low_stock_only: bool = Field(default=False, description="Chỉ món giữ sẵn đang dưới ngưỡng tồn")
    limit: int = Limit


@tool(
    "list_products",
    "Sản phẩm và tồn kho",
    "Sản phẩm trên kệ: giá bán, trạng thái, đánh giá và tồn kho món giữ sẵn (có trong kho, còn bán được, dưới ngưỡng "
    "hay không). low_stock_only=true để chỉ xem món sắp hết.",
    ProductsParams,
)
async def _products(ctx: ToolCtx, p: ProductsParams) -> dict[str, Any]:
    inv = await ctx.get("/api/desk/orders/inventory")
    stock: dict[str, dict[str, Any]] = {}
    for r in inv:
        s = stock.setdefault(r["product_id"], {"on_hand": 0, "available": 0, "low": False, "rows": 0})
        s["on_hand"] += r["on_hand"]
        s["available"] += r["available"]
        s["low"] = s["low"] or r["low"]
        s["rows"] += 1
    if p.low_stock_only:
        low = [r for r in inv if r["low"]]
        return {
            "total": len(low),
            "items": [
                {
                    "product_id": r["product_id"],
                    "name": r["name"],
                    "on_hand": r["on_hand"],
                    "available": r["available"],
                    "threshold": r["low_stock_threshold"],
                    "link": link(f"/desk/san-pham/{r['product_id']}"),
                }
                for r in low[: p.limit]
            ],
            "link": link("/desk/don-hang/nguong-ton"),
        }
    page = await ctx.get("/api/desk/catalog/products", q=p.q, status=p.status, size=p.limit)
    return {
        "total": page["total"],
        "items": [
            {
                "id": x["id"],
                "name": x["name"],
                "status": x["status"],
                "price_vnd": x.get("price_vnd"),
                "rating": x.get("rating_avg"),
                "reviews": x.get("review_count"),
                "stock": {k: v for k, v in stock[x["id"]].items() if k != "rows"} if x["id"] in stock else None,
                "link": link(f"/desk/san-pham/{x['id']}"),
            }
            for x in page["items"]
        ],
        "link": link("/desk/san-pham"),
    }


# ---- khách -------------------------------------------------------------------------------------------------------


class CustomersParams(BaseModel):
    q: str | None = Field(default=None, max_length=100, description="Tên, số điện thoại hoặc email")
    segment: Literal["all", "regular", "optout", "new"] = Field(
        default="all", description="all · regular (khách quen) · optout (không nhận tin) · new (khách mới)"
    )
    limit: int = Limit


@tool(
    "search_customers",
    "Tìm khách",
    "Tìm trong sổ khách theo tên / số điện thoại / email hoặc nhóm (khách quen, khách mới): số đơn, tổng tiền đã mua, "
    "lần mua gần nhất.",
    CustomersParams,
)
async def _customers(ctx: ToolCtx, p: CustomersParams) -> dict[str, Any]:
    page = await ctx.get("/api/desk/crm/customers", q=p.q, segment=p.segment, size=p.limit)
    return {
        "total": page["total"],
        "items": [
            {
                "id": c["id"],
                "name": c.get("name"),
                "phone": c.get("phone"),
                "orders": c["order_count"],
                "total_spent_vnd": c["total_spent_vnd"],
                "last_order_at": c.get("last_order_at"),
                "regular": c.get("is_regular"),
                "tags": c.get("tags") or [],
                "link": link(f"/desk/khach/so-khach/{c['id']}"),
            }
            for c in page["items"]
        ],
    }


class CustomerParams(BaseModel):
    customer_id: uuid.UUID = Field(description="id từ search_customers")


@tool(
    "get_customer",
    "Sổ khách một người",
    "Sổ khách của một người (bản gọn): tóm tắt, món quan tâm, ghi chú, vài đơn gần nhất, lịch nhắc mua lại.",
    CustomerParams,
)
async def _customer(ctx: ToolCtx, p: CustomerParams) -> dict[str, Any]:
    c = await ctx.get(f"/api/desk/crm/customers/{p.customer_id}")
    return {
        "id": c["id"],
        "name": c.get("name"),
        "phone": c.get("phone"),
        "orders_count": c["order_count"],
        "total_spent_vnd": c["total_spent_vnd"],
        "last_order_at": c.get("last_order_at"),
        "regular": c.get("is_regular"),
        "opted_out": c.get("opted_out"),
        "summary": _trim(c.get("summary"), 600),
        "interests": c.get("interests") or [],
        "notes": [{"kind": n["kind"], "body": _trim(n["body"], 300)} for n in (c.get("notes") or [])[:8]],
        "recent_orders": [
            {
                "code": o["code"],
                "status": o["status_label"],
                "total_vnd": o["total_vnd"],
                "placed_at": o["placed_at"],
                "items": [f"{i['name']} x{i['quantity']}" for i in o.get("items", [])],
                "link": link(f"/desk/don-hang/{o['id']}"),
            }
            for o in (c.get("orders") or [])[:5]
        ],
        "reminders": [
            {"product": r.get("product_name"), "due_on": r["due_on"], "status": r["status"]}
            for r in (c.get("reminders") or [])[:5]
        ],
        "link": link(f"/desk/khach/so-khach/{c['id']}"),
    }


# ---- nội dung ----------------------------------------------------------------------------------------------------


class ContentParams(BaseModel):
    tab: Literal["todo", "review", "scheduled", "published", "all"] = Field(
        default="all", description="todo (chưa soạn) · review (chờ duyệt) · scheduled (đã hẹn) · published · all"
    )
    channel: Literal["website", "facebook", "instagram", "threads", "tiktok", "zalo_oa"] | None = None
    q: str | None = Field(default=None, max_length=100, description="Tìm theo tên món / đợt")
    limit: int = Limit


@tool(
    "content_board",
    "Xưởng nội dung",
    "Trạng thái nội dung của từng món / đợt trên từng kênh (website, Facebook, Instagram, Threads, TikTok, Zalo): chưa "
    "soạn, chờ duyệt, đã hẹn, đã đăng, cần sửa; kèm số liệu bài (tiếp cận, tương tác, đơn, doanh thu).",
    ContentParams,
)
async def _content(ctx: ToolCtx, p: ContentParams) -> dict[str, Any]:
    b = await ctx.get("/api/desk/content/board", tab=p.tab, channel=p.channel, q=p.q, size=p.limit)
    return {
        "counts": b["counts"],
        "items": [
            {
                "kind": i["kind"],
                "name": i["name"],
                "subtitle": i.get("subtitle"),
                "stage": i["stage"],
                "channels": [
                    {
                        "channel": ch["channel"],
                        "state": ch["state"],
                        "needs_fix": ch.get("needs_fix"),
                        "scheduled_at": ch.get("scheduled_at"),
                        "published_at": ch.get("published_at"),
                        "error": _trim(ch.get("error"), 160),
                        "url": ch.get("external_url"),
                    }
                    for ch in i.get("channels", [])
                ],
                "kpi": i.get("kpi"),
                "link": link(f"/desk/noi-dung/{'dot' if i['kind'] == 'drop' else 'san-pham'}/{i['id']}"),
            }
            for i in b["items"]
        ],
        "link": link("/desk/noi-dung"),
    }


class MetricsParams(BaseModel):
    days: int = Field(default=30, ge=1, le=180, description="Số ngày gần nhất")
    limit: int = Limit


@tool(
    "post_metrics",
    "Số liệu bài đăng",
    "Số liệu các bài đã đăng trong N ngày: tiếp cận, thích, bình luận, chia sẻ, bấm link, đơn và doanh thu từ bài; "
    "tổng cộng và nhận xét AI rút ra (nếu có).",
    MetricsParams,
)
async def _metrics(ctx: ToolCtx, p: MetricsParams) -> dict[str, Any]:
    perf = await ctx.get("/api/desk/content/performance", days=p.days)
    posts = sorted(perf["posts"], key=lambda x: x.get("reach") or 0, reverse=True)
    return {
        "days": perf["days"],
        "totals": perf["totals"],
        "insight": perf.get("insight"),
        "posts": [
            {
                "channel": x["channel_label"],
                "product": x.get("name"),
                "title": _trim(x.get("title"), 120),
                "published_at": x.get("published_at"),
                "reach": x.get("reach"),
                "likes": x.get("likes"),
                "comments": x.get("comments"),
                "shares": x.get("shares"),
                "clicks": x.get("clicks"),
                "orders": x.get("orders"),
                "revenue_vnd": x.get("revenue_vnd"),
                "url": x.get("external_url"),
            }
            for x in posts[: p.limit]
        ],
        "link": link("/desk/noi-dung/so-lieu"),
    }


# ---- ghi an toàn: thêm ứng viên ----------------------------------------------------------------------------------


class LinkParams(BaseModel):
    url: str = Field(
        max_length=2000, description="Link https trang món hàng (1688, Taobao, Rakuten, Amazon, web bất kỳ)"
    )
    brief_id: uuid.UUID | None = Field(default=None, description="Gắn vào một đề săn hàng (bỏ trống = ứng viên lẻ)")


@tool(
    "add_candidate_by_link",
    "Thêm ứng viên bằng link",
    "Thêm một món vào Săn hàng từ link trang sản phẩm chị gửi: hệ thống đọc trang (chạy nền, vài chục giây) rồi lưu "
    "thành ứng viên để chị xem và chấm. Không mua, không đăng gì. Xem kết quả bằng sourcing_run_status. Sàn chặn "
    "máy chủ (1688 hay bắt captcha, Amazon giấu ảnh) thì lượt đọc sẽ lỗi: khi đó dùng send_to_hangchon với dữ liệu "
    "lấy từ trang (chị dán, hoặc Claude tự đọc được).",
    LinkParams,
    read_only=False,
)
async def _import_link(ctx: ToolCtx, p: LinkParams) -> dict[str, Any]:
    if not p.url.startswith("https://"):
        raise ToolFailure("Link phải bắt đầu bằng https://")
    body: dict[str, Any] = {"url": p.url, "brief_id": str(p.brief_id) if p.brief_id else None}
    r = await ctx.call("POST", "/api/desk/sourcing/import-link", json=body)
    return {
        "run_id": r["id"],
        "status": r["status"],
        "message": "Đang đọc trang và lưu thành ứng viên; gọi sourcing_run_status với run_id để xem kết quả.",
        "link": link(f"/desk/san-hang/de/{p.brief_id}" if p.brief_id else "/desk/san-hang"),
    }


# «Gửi sang Hàng Chọn» qua chat: Claude đã có dữ liệu trang (chị dán, Claude tự đọc link / tab của chị) → gửi thẳng,
# máy chủ không phải đọc trang (hay bị captcha). Cùng đường với nút trên thanh dấu trang: POST /api/desk/sourcing/clip.

CLIP_POLL_SECONDS = 12  # lượt lưu chạy nền (dịch tên + lưu ảnh); đợi ngắn để báo kết quả ngay khi kịp


class ClipMatchParams(BaseModel):
    url: str = Field(max_length=2000, description="Link https trang món hàng")


async def _match(ctx: ToolCtx, url: str) -> dict[str, Any]:
    if not url.startswith("https://"):
        raise ToolFailure("Link phải bắt đầu bằng https://")
    m = await ctx.get("/api/desk/sourcing/clip/match", url=url)
    out: dict[str, Any] = {"platform": m["platform_label"], "external_id": m["external_id"],
                           "canonical_url": m["canonical_url"], "candidate": None}  # fmt: skip
    if m.get("candidate_id"):
        c = await ctx.get(f"/api/desk/sourcing/candidates/{m['candidate_id']}")
        brief = await ctx.get(f"/api/desk/sourcing/briefs/{c['brief_id']}") if c.get("brief_id") else None
        out["candidate"] = {
            "id": c["id"],
            "title": c.get("title_vi") or c.get("title_original"),
            "stage": c["stage"],
            "ai_score": c.get("ai_score"),
            "brief": {"id": brief["id"], "title": brief["title"]} if brief else None,
            "link": link(f"/desk/san-hang/ung-vien/{c['id']}"),
        }
    return out


@tool(
    "clip_match",
    "Món này đã có chưa",
    "Kiểm một link trang sản phẩm đã là ứng viên trong Săn hàng chưa (so theo sàn + mã món: offer 1688, id Taobao, "
    "ASIN Amazon, mã Rakuten…). Trả ứng viên đã có (tên, đề, giai đoạn, điểm, link) hoặc candidate=null. Gọi trước "
    "send_to_hangchon.",
    ClipMatchParams,
)
async def _clip_match(ctx: ToolCtx, p: ClipMatchParams) -> dict[str, Any]:
    return await _match(ctx, p.url)


class ClipParams(BaseModel):
    url: str = Field(max_length=2000, description="Link https trang món hàng")
    title: str = Field(
        min_length=1, max_length=500, description="Tên món đúng như trên trang (Trung/Nhật/Việt… đều được)"
    )
    price: float | None = Field(default=None, ge=0, description="Giá trên trang (số), không thấy thì bỏ trống")
    currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$", description="Mã tiền tệ: CNY, JPY, USD, VND…")
    images: list[str] = Field(
        default_factory=list, max_length=40, description="Link https trực tiếp tới ảnh món trên trang (không đoán)"
    )
    specs: dict[str, str] = Field(default_factory=dict, description="Thông số: tên → giá trị, như trên trang")
    variants: list[str] = Field(default_factory=list, description="Tên các phân loại (màu, cỡ…)")
    seller: str | None = Field(default=None, max_length=200, description="Tên shop / người bán")
    seller_url: str | None = Field(default=None, max_length=2000, description="Link https trang shop")
    rating: float | None = Field(default=None, ge=0, le=5, description="Điểm đánh giá thang 5")
    review_count: int | None = Field(default=None, ge=0, description="Số đánh giá")
    sold: int | None = Field(default=None, ge=0, description="Số đã bán")
    moq: int | None = Field(default=None, ge=0, description="Số lượng mua tối thiểu")
    description: str | None = Field(default=None, max_length=5000, description="Mô tả trên trang (rút gọn được)")
    mode: Literal["update", "brief", "standalone"] | None = Field(
        default=None,
        description="update = cập nhật ứng viên đã có · brief = thêm vào đề brief_id · standalone = ứng viên lẻ. "
        "Bỏ trống: có sẵn thì cập nhật, chưa có thì cần brief_id hoặc standalone",
    )
    brief_id: uuid.UUID | None = Field(default=None, description="Đề săn hàng (id từ list_sourcing_briefs)")


CLIP_FIELDS = ("price", "currency", "images", "specs", "variants", "seller", "seller_url", "rating", "review_count",
               "sold", "moq", "description")  # fmt: skip


def _split_images(url: str, images: list[str]) -> tuple[list[str], list[dict[str, str]]]:
    """Ảnh sẽ nhận (sau khi đổi sang ảnh lớn, lọc theo máy chủ ảnh của sàn, khử trùng) và ảnh bị bỏ kèm lý do."""
    from app.integrations import source_profiles as sp

    prof = sp.detect(url)
    ok: list[str] = []
    bad: list[dict[str, str]] = []
    for u in images:
        u = (u or "").strip()
        if not u.startswith("https://") or len(u) > 1000 or any(ch in u for ch in " \n\r\t\"'<>"):
            bad.append({"url": u[:200], "reason": "không phải link https hợp lệ"})
            continue
        big, _ = sp.rewrite_image(u, prof)
        if not sp.image_allowed(big, prof):
            bad.append({"url": u[:200], "reason": "không thuộc máy chủ ảnh của sàn"})
        elif big in ok:
            bad.append({"url": u[:200], "reason": "trùng"})
        else:
            ok.append(big)
    keep = sp.clean_images(ok, prof)
    bad += [{"url": u[:200], "reason": "quá số ảnh tối đa"} for u in ok if u not in keep]
    return keep, bad


@tool(
    "send_to_hangchon",
    "Gửi sang Hàng Chọn",
    "Lưu một món vào Săn hàng từ dữ liệu trang sản phẩm Claude đang có (chị dán nội dung trang, Claude đọc link bằng "
    "công cụ web, hoặc Claude in Chrome đọc tab chị đang mở) — như nút «Gửi sang Hàng Chọn», máy chủ không phải đọc "
    "trang nên không vướng captcha. Cách dùng: gọi clip_match trước; món đã có thì cập nhật (giữ tên tiếng Việt, điểm, "
    "giai đoạn, đề); chưa có thì hỏi chị thêm vào đề nào (list_sourcing_briefs) hay để ứng viên lẻ, đừng tự chọn đề. "
    "CHỈ truyền giá trị thật sự thấy trên trang, không đoán hay bịa; tên Trung/Nhật/Việt đều được (hệ thống tự dịch); "
    "ảnh phải là link https trực tiếp tới ảnh món trên trang (tối đa 40, lưu về kho tối đa 12). Không mua, không đăng gì.",
    ClipParams,
    read_only=False,
)
async def _send(ctx: ToolCtx, p: ClipParams) -> dict[str, Any]:
    import asyncio

    m = await _match(ctx, p.url)
    existing = m["candidate"]
    if p.mode == "update" and existing is None:
        raise ToolFailure("Món này chưa có trong Săn hàng nên không cập nhật được: chọn mode=brief (kèm brief_id) "
                          "hoặc mode=standalone.")  # fmt: skip
    mode = "update" if existing else (p.mode or ("brief" if p.brief_id else None))
    if mode is None:
        raise ToolFailure("Món này chưa có trong Săn hàng: hỏi chị thêm vào đề nào (list_sourcing_briefs → brief_id, "
                          "mode=brief) hay để ứng viên lẻ (mode=standalone).")  # fmt: skip
    if mode == "brief" and not p.brief_id:
        raise ToolFailure("mode=brief cần brief_id (lấy từ list_sourcing_briefs).")
    images, rejected = _split_images(m["canonical_url"], p.images)
    body: dict[str, Any] = {
        "url": p.url, "title": p.title, "price": p.price, "currency": p.currency.upper() if p.currency else None,
        "images": images, "description": p.description, "specs": p.specs, "variants": p.variants,
        "seller_name": p.seller, "seller_url": p.seller_url, "rating": p.rating, "review_count": p.review_count,
        "sales_count": p.sold, "moq": p.moq,
        "brief_id": str(p.brief_id) if mode == "brief" and p.brief_id else None,
    }  # fmt: skip
    run = await ctx.call("POST", "/api/desk/sourcing/clip", json={k: v for k, v in body.items() if v is not None})
    for _ in range(CLIP_POLL_SECONDS * 2):
        if run["status"] in ("succeeded", "failed", "cancelled"):
            break
        await asyncio.sleep(0.5)
        run = await ctx.get(f"/api/desk/sourcing/runs/{run['id']}")
    ids = (run.get("progress") or {}).get("candidate_ids") or []
    out: dict[str, Any] = {
        "action": {"update": "đã cập nhật ứng viên có sẵn", "brief": "thêm vào đề", "standalone": "thêm ứng viên lẻ"}[
            mode
        ],
        "run_id": run["id"],
        "status": run["status"],
        "error": run.get("error"),
        "filled": [f for f in CLIP_FIELDS if getattr(p, f) not in (None, [], {}, "")],
        "missing": [f for f in CLIP_FIELDS if getattr(p, f) in (None, [], {}, "")],
        "images": {"accepted": len(images), "stored_max": 12, "rejected": rejected},
        "candidate": None,
    }
    if p.mode and p.mode != "update" and existing:
        out["note"] = "Món đã có trong Săn hàng nên em cập nhật ứng viên đó (đề và giai đoạn giữ nguyên)."
    if ids:
        c = await ctx.get(f"/api/desk/sourcing/candidates/{ids[0]}")
        out["candidate"] = {"id": c["id"], "title": c.get("title_vi"), "stage": c["stage"], "ai_score": c.get("ai_score"),
                            "brief_id": c.get("brief_id"), "images": len(c.get("images") or [])}  # fmt: skip
        out["link"] = link(f"/desk/san-hang/ung-vien/{c['id']}")
    else:
        out["message"] = "Đang lưu (dịch tên, lưu ảnh); gọi sourcing_run_status với run_id để xem kết quả."
        out["link"] = link(f"/desk/san-hang/de/{p.brief_id}" if mode == "brief" else "/desk/san-hang")
    return out


class ImageParams(BaseModel):
    image_url: str = Field(max_length=2000, description="Link https tới ảnh món hàng (JPG, PNG, WEBP)")
    note: str | None = Field(default=None, max_length=500, description="Lời dặn thêm, vd «loại inox, dưới 200k»")


@tool(
    "find_by_image",
    "Tìm hàng bằng ảnh",
    "Tìm nguồn hàng giống một món theo ảnh (link ảnh https công khai): hệ thống tải ảnh, AI nhận diện rồi tìm trên các "
    "sàn (chạy nền). Ảnh chị gửi thẳng vào khung chat không chuyển qua đây được; cần link ảnh. Xem kết quả bằng "
    "sourcing_run_status.",
    ImageParams,
    read_only=False,
)
async def _image(ctx: ToolCtx, p: ImageParams) -> dict[str, Any]:
    from app.modules.sourcing import gallery

    if not p.image_url.startswith("https://"):
        raise ToolFailure("Link ảnh phải bắt đầu bằng https://")
    try:
        async with gallery.http_client() as client:
            data, ctype, ext, _, _ = await gallery.download(p.image_url, client)
    except gallery.FetchError as e:
        raise ToolFailure(str(e)) from e
    files = {"file": (f"anh.{ext}", data, ctype)}
    r = await ctx.call("POST", "/api/desk/sourcing/image-search", files=files, data={"note": p.note or ""})
    return {
        "run_id": r["id"],
        "status": r["status"],
        "message": "Đang tìm bằng ảnh; gọi sourcing_run_status với run_id để xem kết quả.",
        "link": link("/desk/san-hang"),
    }


# ---- lệnh bằng lời (control INTENTS) -----------------------------------------------------------------------------

# Ghi chú thêm cho Claude về lệnh nhạy cảm (mô tả gốc viết cho lời nói của chị)
INTENT_NOTES = {
    "control.set_autonomy": "Lệnh này ĐỔI MỨC TỰ CHỦ CỦA AI (AI được tự làm, phải hỏi hay tắt một việc). Chỉ chị "
    "(chủ cửa hàng) dùng được. Hỏi lại chị cho chắc trước khi gọi; xem khoá hành động bằng autonomy_table.",
}

INTENT_PREFIX = "cmd_"


def intent_tool_name(key: str) -> str:
    return INTENT_PREFIX + key.replace(".", "_")


def intent_tools() -> list[ToolSpec]:
    """Mỗi lệnh bằng lời đã đăng ký là một công cụ (lệnh mới tự xuất hiện)."""
    from app.modules.control.registry import INTENTS

    out = []
    for spec in INTENTS.values():
        desc = f"{spec.label}. {spec.description}"
        if spec.key in INTENT_NOTES:
            desc += " " + INTENT_NOTES[spec.key]
        if spec.examples:
            desc += " Ví dụ lời chị: " + "; ".join(f"«{e}»" for e in spec.examples[:3]) + "."
        desc += " Việc cần duyệt sẽ vào «Chờ duyệt» (status=pending), chưa có hiệu lực cho tới khi chị duyệt."
        out.append(
            ToolSpec(
                name=intent_tool_name(spec.key),
                title=spec.label,
                description=desc,
                params=spec.params or NoParams,
                fn=_intent_runner(spec.key),
                read_only=False,
                extra={"intent": spec.key},
            )
        )
    return out


def _intent_runner(key: str) -> ToolFn:
    async def run(ctx: ToolCtx, params: Any) -> dict[str, Any]:
        from app.core.errors import AppError
        from app.modules.control.registry import INTENTS, CommandContext

        spec = INTENTS[key]
        args = params.model_dump(exclude_none=True) if params is not None else {}
        text = " ".join(str(v) for v in args.values() if isinstance(v, str | int | float))
        try:
            async with ctx.db.begin_nested():
                res = await spec.fn(
                    CommandContext(db=ctx.db, user=ctx.user, text=text, context={"source": "mcp"}),
                    params if spec.params else None,
                )
        except AppError as e:
            raise ToolFailure(e.message) from e
        return {"status": res.status, "message": res.message, "data": res.data, "link": link(res.href)}

    return run


def all_tools() -> dict[str, ToolSpec]:
    return {**TOOLS, **{t.name: t for t in intent_tools()}}
