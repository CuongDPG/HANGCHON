"""Nghiệp vụ nguồn cung và giá vốn (d1–d7).

Đặt hàng / trả tiền nhà cung cấp luôn chờ chị (`supply.place_order` khoá «Luôn hỏi chị»). Module khác nhận tin qua
sự kiện: `price.approved`, `inbound.arrived`, `expense.recorded` (ARCHITECTURE mục 10)."""

from __future__ import annotations

import io
import logging
import secrets
import statistics
import uuid
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import ai, control
from app.core import events
from app.core.enums import Language
from app.core.errors import BadRequest, Conflict, NotFound
from app.core.money import format_vnd, margin_pct, to_vnd
from app.core.storage import get_storage
from app.core.timeutil import local_today, now_utc, to_local
from app.integrations import get_driver
from app.integrations.base import IntegrationError
from app.modules.assessment.models import MarketPrice
from app.modules.catalog.models import Drop, DropItem, Product
from app.modules.control.models import User
from app.modules.orders.models import Order, OrderItem, OrderStatus
from app.modules.sourcing.models import Candidate
from app.modules.supply.ai_tasks import (
    ComposeOrderIn,
    ComposeOrderOut,
    DocumentExtract,
    DocumentReadIn,
    InquiryAIIn,
    InquiryAIOut,
    MarketSample,
    OrderLineBrief,
    PriceIn,
    PriceOut,
    ReplyAIIn,
    ReplyAIOut,
)
from app.modules.supply.models import (
    CostSheet,
    DocumentKind,
    InboundShipment,
    InboundStatus,
    MessageDirection,
    POKind,
    POStatus,
    PriceProposal,
    ProposalStatus,
    ProvenanceDocument,
    PurchaseOrder,
    PurchaseOrderLine,
    Supplier,
    SupplierChannel,
    SupplierMessage,
    SupplierMessageStatus,
)
from app.modules.supply.schemas import CostParams

log = logging.getLogger("app.supply")

# ---- d2: tham số giá vốn -------------------------------------------------------------------------------------------

COST_PARAMS_KEY = "supply.cost_params"
DEFAULT_COST_PARAMS: dict[str, Any] = {
    "fx_rates": {"CNY": 3650, "JPY": 172, "USD": 26000},
    "intl_vnd_per_kg": {"CN": 14000, "JP": 200000},
    "agent_fee_pct": 3,
    "domestic_shipping_vnd": 5000,
    "import_tax_pct": 0,
    "vat_pct": 10,
    "loss_pct": 2,
    "packaging_vnd": 2000,
    "target_margin_pct": 35,
}
CURRENCY_COUNTRY = {"CNY": "CN", "JPY": "JP"}
PCT = Decimal(100)


async def cost_params(db: AsyncSession) -> CostParams:
    raw = await control.get_setting(db, COST_PARAMS_KEY)
    merged = {**DEFAULT_COST_PARAMS, **(raw if isinstance(raw, dict) else {})}
    return CostParams.model_validate(merged)


def _d(v: Any) -> Decimal:
    return Decimal(str(v))


def _pct(base: int, pct: Decimal) -> int:
    return int((Decimal(base) * pct / PCT).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _fmt_num(v: Decimal | float | int) -> str:
    d = _d(v).normalize()
    s = f"{d:,f}" if d == d.to_integral() else f"{d:,.2f}".rstrip("0").rstrip(".")
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


def _vnd(v: int) -> str:
    return format_vnd(v, suffix="đ")


def compute_cost(inp: dict[str, Any], params: CostParams, *, use_overrides: bool) -> dict[str, Any]:
    """Giá gốc × tỷ giá + cước nội địa + phí mua hộ + cước quốc tế (cân nặng × đơn giá) + thuế NK + GTGT + đóng gói
    + phí khác + hao hụt. Trả các cột của `cost_sheets` (cho MỘT cái) và `breakdown` để hiển thị."""
    currency = str(inp.get("currency") or "CNY").upper()
    country = (inp.get("country") or CURRENCY_COUNTRY.get(currency) or "CN").upper()

    def pick(name: str, default: Any) -> Any:
        v = inp.get(name)
        return v if (use_overrides and v is not None) else default

    if currency == "VND":
        default_fx = Decimal(1)
    elif currency in params.fx_rates:
        default_fx = params.fx_rates[currency]
    else:
        raise BadRequest(f"Chưa có tỷ giá cho {currency}. Chị thêm ở cài đặt giá vốn.", code="missing_fx")
    fx = _d(pick("fx_rate", default_fx))
    per_kg = int(pick("intl_shipping_vnd_per_kg", params.intl_vnd_per_kg.get(country, params.intl_vnd_per_kg.get("CN", 0))))  # fmt: skip
    agent_pct = _d(pick("agent_fee_pct", params.agent_fee_pct))
    import_pct = _d(pick("import_tax_pct", params.import_tax_pct))
    vat_pct = _d(pick("vat_pct", params.vat_pct))
    loss_pct = _d(pick("loss_pct", params.loss_pct))
    amount = _d(inp["unit_price_amount"])
    weight = inp.get("weight_grams")
    domestic = int(inp["domestic_shipping_vnd"] if inp.get("domestic_shipping_vnd") is not None else params.domestic_shipping_vnd)  # fmt: skip
    packaging = int(inp["packaging_vnd"] if inp.get("packaging_vnd") is not None else params.packaging_vnd)
    other = int(inp.get("other_fees_vnd") or 0)

    unit_vnd = to_vnd(amount, fx)
    agent_fee = _pct(unit_vnd + domestic, agent_pct)
    intl = to_vnd(_d(weight or 0) / 1000 * per_kg) if weight else 0
    dutiable = unit_vnd + domestic + intl
    import_tax = _pct(dutiable, import_pct)
    vat = _pct(dutiable + import_tax, vat_pct)
    subtotal = unit_vnd + domestic + agent_fee + intl + import_tax + vat + packaging + other
    loss = _pct(subtotal, loss_pct)
    landed = subtotal + loss

    lines = [
        ("unit_price", "Giá gốc", unit_vnd, f"{_fmt_num(amount)} {currency} × {_fmt_num(fx)}"),
        ("domestic_shipping", "Cước nội địa bên bán", domestic, "chia cho mỗi cái"),
        ("agent_fee", "Phí mua hộ", agent_fee, f"{_fmt_num(agent_pct)}% × (giá gốc + cước nội địa)"),
        ("intl_shipping", "Cước quốc tế", intl,
         f"{_fmt_num(_d(weight or 0) / 1000)} kg × {_vnd(per_kg)}/kg" if weight else "chưa có cân nặng"),
        ("import_tax", "Thuế nhập khẩu", import_tax, f"{_fmt_num(import_pct)}% × {_vnd(dutiable)} (hàng + cước)"),
        ("vat", "Thuế GTGT", vat, f"{_fmt_num(vat_pct)}% × (giá tính thuế + thuế nhập khẩu)"),
        ("packaging", "Đóng gói", packaging, "mỗi cái"),
        ("other_fees", "Phí khác", other, "mỗi cái"),
        ("loss", "Hao hụt, đổi trả", loss, f"{_fmt_num(loss_pct)}% × {_vnd(subtotal)}"),
    ]  # fmt: skip
    breakdown = [
        {"key": k, "label": label, "amount_vnd": v, "formula": f}
        for k, label, v, f in lines
        if v or k in ("unit_price", "intl_shipping", "vat")
    ]
    return {
        "currency": currency,
        "fx_rate": fx,
        "unit_price_amount": amount,
        "unit_price_vnd": unit_vnd,
        "domestic_shipping_vnd": domestic,
        "agent_fee_pct": agent_pct,
        "agent_fee_vnd": agent_fee,
        "weight_grams": weight,
        "intl_shipping_vnd_per_kg": per_kg,
        "intl_shipping_vnd": intl,
        "import_tax_pct": import_pct,
        "vat_pct": vat_pct,
        "tax_vnd": import_tax + vat,
        "packaging_vnd": packaging,
        "other_fees_vnd": other,
        "loss_pct": loss_pct,
        "loss_vnd": loss,
        "landed_cost_vnd": landed,
        "breakdown": breakdown,
    }


def _sheet_inputs(s: CostSheet, country: str | None) -> dict[str, Any]:
    return {
        "unit_price_amount": s.unit_price_amount,
        "currency": s.currency,
        "weight_grams": s.weight_grams,
        "domestic_shipping_vnd": s.domestic_shipping_vnd,
        "packaging_vnd": s.packaging_vnd,
        "other_fees_vnd": s.other_fees_vnd,
        "country": country,
        "fx_rate": s.fx_rate,
        "intl_shipping_vnd_per_kg": s.intl_shipping_vnd_per_kg,
        "agent_fee_pct": s.agent_fee_pct,
        "import_tax_pct": s.import_tax_pct,
        "vat_pct": s.vat_pct,
        "loss_pct": s.loss_pct,
    }


async def supplier_country(db: AsyncSession, supplier_id: uuid.UUID | None) -> str | None:
    if not supplier_id:
        return None
    return await db.scalar(select(Supplier.country).where(Supplier.id == supplier_id))


async def current_sheet(
    db: AsyncSession, *, candidate_id: uuid.UUID | None = None, product_id: uuid.UUID | None = None
) -> CostSheet | None:
    stmt = select(CostSheet).where(CostSheet.is_current.is_(True))
    if candidate_id:
        stmt = stmt.where(CostSheet.candidate_id == candidate_id)
    elif product_id:
        stmt = stmt.where(CostSheet.product_id == product_id)
    else:
        return None
    return await db.scalar(stmt.order_by(CostSheet.version.desc()).limit(1))


async def save_cost_sheet(db: AsyncSession, data: dict[str, Any]) -> CostSheet:
    if not data.get("candidate_id") and not data.get("product_id"):
        raise BadRequest("Bảng giá vốn cần gắn với một ứng viên hoặc sản phẩm.")
    if data.get("candidate_id") and await db.get(Candidate, data["candidate_id"]) is None:
        raise NotFound("Không tìm thấy ứng viên.")
    params = await cost_params(db)
    auto = bool(data.get("auto_update", True))
    country = data.get("country") or await supplier_country(db, data.get("supplier_id"))
    calc = compute_cost({**data, "country": country}, params, use_overrides=not auto)
    prev = await current_sheet(db, candidate_id=data.get("candidate_id"), product_id=data.get("product_id"))
    version = 1
    if prev is not None:
        prev.is_current = False
        version = prev.version + 1
    sheet = CostSheet(
        candidate_id=data.get("candidate_id"),
        product_id=data.get("product_id"),
        supplier_id=data.get("supplier_id"),
        is_current=True,
        version=version,
        auto_update=auto,
        moq=data.get("moq"),
        assumptions=data.get("assumptions"),
        fx_rate_at=now_utc(),
        recalculated_at=now_utc(),
        **calc,
    )
    db.add(sheet)
    await db.flush()
    return sheet


ACTION_RECALC = "supply.recalc_cost"
SIGNIFICANT_COST_PCT = Decimal(2)  # giá vốn đổi từ 2% trở lên mới ghi nhật ký AI (đổi lặt vặt thì cập nhật lặng lẽ)
_DECIMAL_FIELDS = {"fx_rate", "unit_price_amount", "agent_fee_pct", "import_tax_pct", "vat_pct", "loss_pct"}
_COST_FIELDS = (
    "currency", "fx_rate", "unit_price_amount", "unit_price_vnd", "domestic_shipping_vnd", "agent_fee_pct",
    "agent_fee_vnd", "weight_grams", "intl_shipping_vnd_per_kg", "intl_shipping_vnd", "import_tax_pct", "vat_pct",
    "tax_vnd", "packaging_vnd", "other_fees_vnd", "loss_pct", "loss_vnd", "landed_cost_vnd", "breakdown",
)  # fmt: skip


def _to_json(values: dict[str, Any]) -> dict[str, Any]:
    return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in values.items()}


def _from_json(values: dict[str, Any]) -> dict[str, Any]:
    return {k: (Decimal(v) if k in _DECIMAL_FIELDS and v is not None else v) for k, v in values.items()}


def apply_cost_values(s: CostSheet, values: dict[str, Any], *, bump: bool) -> None:
    for k, v in values.items():
        setattr(s, k, v)
    s.fx_rate_at = now_utc()
    s.recalculated_at = now_utc()
    if bump:
        s.version += 1


def significant_change(old: int, new: int) -> bool:
    return old > 0 and abs(Decimal(new - old)) * PCT / Decimal(old) >= SIGNIFICANT_COST_PCT


async def _sheet_title(db: AsyncSession, s: CostSheet) -> str:
    if s.candidate_id:
        t = await db.scalar(select(Candidate.title_vi).where(Candidate.id == s.candidate_id))
        if t:
            return t
    if s.product_id:
        t = await db.scalar(select(Product.name).where(Product.id == s.product_id))
        if t:
            return t
    return "món chưa đặt tên"


async def _selling_price(db: AsyncSession, s: CostSheet) -> int | None:
    """Giá bán đang dùng để chị thấy biên lãi đổi thế nào: giá trên kệ, không thì giá đã duyệt / đang đề xuất."""
    if s.candidate_id or s.product_id:
        cond = Product.candidate_id == s.candidate_id if s.candidate_id else Product.id == s.product_id
        price = await db.scalar(select(Product.price_vnd).where(cond))
        if price:
            return int(price)
    if s.candidate_id:
        p = await db.scalar(
            select(PriceProposal)
            .where(
                PriceProposal.candidate_id == s.candidate_id,
                PriceProposal.status.in_([ProposalStatus.APPROVED, ProposalStatus.PENDING_REVIEW]),
            )
            .order_by(PriceProposal.created_at.desc())
            .limit(1)
        )
        if p is not None:
            return int(p.approved_price_vnd or p.proposed_price_vnd)
    return None


def _changed_lines(before: list[Any], after: list[Any]) -> list[str]:
    old = {ln.get("key"): ln for ln in before if isinstance(ln, dict)}
    out = []
    for ln in after:
        o = old.get(ln.get("key"))
        if o is None or o.get("amount_vnd") != ln.get("amount_vnd"):
            was = _vnd(int(o["amount_vnd"])) if o else "0đ"
            out.append(f"{ln['label']} {was} → {_vnd(int(ln['amount_vnd']))} ({ln['formula']})")
    return out


async def recalc_sheet(db: AsyncSession, s: CostSheet, params: CostParams | None = None, *, log: bool = False) -> bool:
    """Tính lại một bảng theo tham số hiện hành (chỉ bảng `auto_update`). Trả True nếu giá vốn đổi.

    `log=True` (AI tự tính lại: hằng ngày, khi tham số đổi): giá vốn đổi đáng kể thì đi qua `control.propose`
    (`supply.recalc_cost`, mặc định AI tự làm → nhật ký AI, hoàn tác = khôi phục số cũ). Chị tự bấm tính lại thì
    không ghi nhật ký."""
    if not s.auto_update:
        return False
    params = params or await cost_params(db)
    calc = compute_cost(_sheet_inputs(s, await supplier_country(db, s.supplier_id)), params, use_overrides=False)
    old, new = s.landed_cost_vnd, calc["landed_cost_vnd"]
    changed = new != old
    if not (log and changed and significant_change(old, new)):
        apply_cost_values(s, calc, bump=changed)
        return changed
    title = await _sheet_title(db, s)
    pct = (Decimal(new - old) * PCT / Decimal(old)).quantize(Decimal("0.1"))
    price = await _selling_price(db, s)
    margin = ""
    if price:
        before_m, after_m = (_fmt_num(round(margin_pct(price, c), 1)) for c in (old, new))
        margin = f" Với giá bán {_vnd(price)}, biên lãi {before_m}% → {after_m}%."
        if new >= price:
            margin += " Giá vốn đã chạm giá bán!"
    lines = _changed_lines(list(s.breakdown or []), calc["breakdown"])
    summary = f"Giá vốn về tay {'tăng' if new > old else 'giảm'} {_fmt_num(abs(pct))}%.{margin}"
    outcome = await control.propose(
        ACTION_RECALC,
        f"Giá vốn {title}: {_vnd(old)} → {_vnd(new)}",
        {"sheet_id": str(s.id), "values": _to_json(calc), "summary": summary},
        {"product": title, "before_vnd": old, "after_vnd": new, "change_pct": float(pct), "price_vnd": price,
         "lines": lines},
        db=db,
        summary=summary,
        rationale="Tính lại theo tham số giá vốn hiện hành: " + ("; ".join(lines) if lines else "tỷ giá, cước, thuế."),
        ref_type="cost_sheets",
        ref_id=s.id,
        dedupe_key=f"cost:{s.id}",
        ai_generated=False,
    )  # fmt: skip
    return outcome.status == "applied"


async def apply_recalc(db: AsyncSession, payload: dict[str, Any]) -> control.HandlerResult:
    s = await db.get(CostSheet, uuid.UUID(payload["sheet_id"]))
    if s is None:
        raise NotFound("Không tìm thấy bảng giá vốn.")
    before = _to_json({**{k: getattr(s, k) for k in _COST_FIELDS}, "version": s.version})
    values = _from_json(payload["values"])
    apply_cost_values(s, values, bump=values["landed_cost_vnd"] != s.landed_cost_vnd)
    await db.flush()
    return control.HandlerResult(
        result={"sheet_id": str(s.id), "landed_cost_vnd": s.landed_cost_vnd},
        undo={"sheet_id": str(s.id), "before": before},
        summary=payload.get("summary") or f"Giá vốn {_vnd(int(before['landed_cost_vnd']))} → {_vnd(s.landed_cost_vnd)}",
        ref_type="cost_sheets",
        ref_id=s.id,
    )


async def undo_recalc(db: AsyncSession, undo: dict[str, Any]) -> None:
    s = await db.get(CostSheet, uuid.UUID(undo["sheet_id"]))
    if s is None:
        return
    before = _from_json(dict(undo["before"]))
    version = int(before.pop("version"))
    apply_cost_values(s, before, bump=False)
    s.version = version
    await db.flush()


async def recalc_all(db: AsyncSession) -> int:
    params = await cost_params(db)
    sheets = (
        await db.execute(select(CostSheet).where(CostSheet.is_current.is_(True), CostSheet.auto_update.is_(True)))
    ).scalars()
    n = 0
    for s in list(sheets):
        if await recalc_sheet(db, s, params, log=True):
            n += 1
    await db.flush()
    return n


async def set_cost_params(db: AsyncSession, params: CostParams, user: User | None) -> int:
    await control.set_setting(db, COST_PARAMS_KEY, params.model_dump(mode="json"), user)
    return await recalc_all(db)


# ---- d1: sổ nhà cung cấp -------------------------------------------------------------------------------------------

ACTIVE_PO = (
    POStatus.APPROVED, POStatus.SENT, POStatus.CONFIRMED, POStatus.PAID, POStatus.PARTIALLY_RECEIVED, POStatus.RECEIVED,
)  # fmt: skip


ACTION_TRUST = "supply.update_trust"


def trust_band(score: int | None) -> str | None:
    if score is None:
        return None
    return "Tin được" if score >= 80 else "Tạm ổn" if score >= 60 else "Cần dè chừng"


def trust_label(s: Supplier) -> tuple[str, str]:
    if s.is_blocked:
        return "Đã chặn", "Chị đã chặn nhà cung cấp này."
    if s.trust_score is None:
        return "Chưa có lịch sử", "Chưa có đơn nào nhận hàng xong để chấm."
    label = trust_band(s.trust_score) or ""
    parts = [f"{s.order_count} đơn"]
    if s.on_time_rate is not None:
        parts.append(f"đúng hẹn {round(float(s.on_time_rate) * 100)}%")
    if s.defect_rate is not None:
        parts.append(f"lỗi {round(float(s.defect_rate) * 100, 1):g}%".replace(".", ","))
    return label, ", ".join(parts)


async def recompute_supplier(db: AsyncSession, supplier_id: uuid.UUID) -> Supplier | None:
    """Điểm uy tín từ lịch sử: 50% đúng hẹn + 50% ít lỗi (lỗi 20% trở lên = 0), co về 70 khi còn ít đơn."""
    s = await db.get(Supplier, supplier_id)
    if s is None:
        return None
    pos = list(
        (
            await db.execute(
                select(PurchaseOrder).where(
                    PurchaseOrder.supplier_id == supplier_id, PurchaseOrder.status.in_(ACTIVE_PO)
                )
            )
        ).scalars()
    )
    s.order_count = len(pos)
    s.last_order_at = max((p.approved_at or p.created_at for p in pos), default=None)
    done = [p for p in pos if p.received_at is not None]
    timed = [p for p in done if p.expected_at is not None]
    s.on_time_rate = (
        _d(round(sum(to_local(p.received_at).date() <= p.expected_at for p in timed) / len(timed), 4))  # type: ignore[arg-type,operator]
        if timed
        else None
    )
    received = sum(ln.received_qty for p in done for ln in p.lines)
    defects = sum(ln.defect_qty for p in done for ln in p.lines)
    s.defect_rate = _d(round(defects / received, 4)) if received else None
    leads = [(p.received_at - p.sent_at).total_seconds() / 86400 for p in done if p.sent_at and p.received_at]
    s.avg_lead_days = _d(round(statistics.mean(leads), 1)) if leads else None
    score: int | None = None
    if done:
        on_time = float(s.on_time_rate) if s.on_time_rate is not None else 0.7
        quality = max(0.0, 1 - float(s.defect_rate or 0) * 5)
        raw = 100 * (0.5 * on_time + 0.5 * quality)
        n = len(done)
        score = round((n * raw + 2 * 70) / (n + 2))
    old_band, new_band = trust_band(s.trust_score), trust_band(score)
    if old_band and new_band and old_band != new_band:
        # điểm uy tín là số tính ra; chỉ khi NCC đổi bậc (Tin được / Tạm ổn / Cần dè chừng) mới đáng ghi nhật ký cho chị
        await db.flush()
        _, basis = trust_label(s)
        await control.propose(
            ACTION_TRUST,
            f"{s.name}: {old_band} → {new_band}",
            {"supplier_id": str(s.id), "trust_score": score},
            {"supplier": s.name, "before": f"{old_band} ({s.trust_score})", "after": f"{new_band} ({score})"},
            db=db, summary=f"Điểm uy tín {s.trust_score} → {score} theo lịch sử: {basis}.",
            rationale="50% đúng hẹn + 50% ít hàng lỗi, tính trên các đơn đã nhận hàng.",
            ref_type="suppliers", ref_id=s.id, dedupe_key=f"trust:{s.id}", ai_generated=False,
        )  # fmt: skip
    else:
        s.trust_score = score
    await db.flush()
    return s


# ---- d3: đề xuất giá bán -------------------------------------------------------------------------------------------


async def market_summary(db: AsyncSession, candidate_id: uuid.UUID) -> tuple[dict[str, int | None], list[MarketSample]]:
    rows = list(
        (
            await db.execute(
                select(MarketPrice)
                .where(MarketPrice.candidate_id == candidate_id)
                .order_by(MarketPrice.captured_at.desc())
                .limit(30)
            )
        ).scalars()
    )
    rows = [r for r in rows if r.match_confidence is None or r.match_confidence >= Decimal("0.5")]
    prices = sorted(r.price_vnd for r in rows if r.price_vnd > 0)
    stats: dict[str, int | None] = {"low": None, "median": None, "high": None}
    if prices:
        stats = {"low": prices[0], "median": int(statistics.median(prices)), "high": prices[-1]}
    samples = [
        MarketSample(
            platform=str(r.platform.value), shop_name=r.shop_name, price_vnd=r.price_vnd, sold_count=r.sold_count
        )
        for r in rows[:10]
    ]
    return stats, samples


async def propose_price(
    db: AsyncSession, candidate_id: uuid.UUID, target_margin_pct: Decimal | None = None
) -> PriceProposal:
    cand = await db.get(Candidate, candidate_id)
    if cand is None:
        raise NotFound("Không tìm thấy ứng viên.")
    sheet = await current_sheet(db, candidate_id=candidate_id)
    if sheet is None:
        raise BadRequest("Chưa có giá vốn về tay cho món này. Chị tính giá vốn trước nhé.", code="no_cost_sheet")
    params = await cost_params(db)
    target = _d(target_margin_pct if target_margin_pct is not None else params.target_margin_pct)
    stats, samples = await market_summary(db, candidate_id)
    res = await ai.run(
        "supply.propose_price",
        PriceIn(
            title=cand.title_vi, landed_cost_vnd=sheet.landed_cost_vnd, target_margin_pct=float(target),
            market_low_vnd=stats["low"], market_median_vnd=stats["median"], market_high_vnd=stats["high"],
            market=samples,
        ),
        PriceOut,
    )  # fmt: skip
    out = res.output
    old = list(
        (
            await db.execute(
                select(PriceProposal).where(
                    PriceProposal.candidate_id == candidate_id,
                    PriceProposal.status.in_([ProposalStatus.DRAFT, ProposalStatus.PENDING_REVIEW]),
                )
            )
        ).scalars()
    )
    for p in old:
        p.status = ProposalStatus.SUPERSEDED
    prop = PriceProposal(
        candidate_id=candidate_id,
        cost_sheet_id=sheet.id,
        status=ProposalStatus.PENDING_REVIEW,
        landed_cost_vnd=sheet.landed_cost_vnd,
        market_low_vnd=stats["low"],
        market_median_vnd=stats["median"],
        market_high_vnd=stats["high"],
        target_margin_pct=target,
        proposed_price_vnd=out.proposed_price_vnd,
        proposed_drop_price_vnd=out.proposed_drop_price_vnd,
        margin_pct=_d(margin_pct(out.proposed_price_vnd, sheet.landed_cost_vnd)),
        rationale=out.rationale,
        ai_run_id=res.run_id,
    )
    db.add(prop)
    await db.flush()
    warn = " Giá đề xuất thấp hơn giá vốn!" if out.proposed_price_vnd < sheet.landed_cost_vnd else ""
    outcome = await control.propose(
        "supply.set_price",
        f"Giá bán {cand.title_vi}: {_vnd(out.proposed_price_vnd)}",
        {"proposal_id": str(prop.id), "price_vnd": out.proposed_price_vnd},
        {
            "candidate": cand.title_vi,
            "landed_cost_vnd": sheet.landed_cost_vnd,
            "proposed_price_vnd": out.proposed_price_vnd,
            "proposed_drop_price_vnd": out.proposed_drop_price_vnd,
            "margin_pct": float(prop.margin_pct or 0),
            "market": stats,
        },
        db=db,
        summary=f"Giá vốn {_vnd(sheet.landed_cost_vnd)}, biên {float(prop.margin_pct or 0):g}%.{warn}",
        rationale=out.rationale,
        ref_type="price_proposals",
        ref_id=prop.id,
        ai_run_id=res.run_id,
        dedupe_key=f"price:{candidate_id}",
    )
    if outcome.status == "pending":
        prop.approval_item_id = outcome.item_id
    await db.flush()
    return prop


async def apply_price(db: AsyncSession, proposal_id: uuid.UUID, price_vnd: int) -> PriceProposal:
    p = await db.get(PriceProposal, proposal_id)
    if p is None:
        raise NotFound("Không tìm thấy đề xuất giá.")
    if p.status not in (ProposalStatus.DRAFT, ProposalStatus.PENDING_REVIEW):
        raise Conflict("Đề xuất giá này đã được xử lý.")
    if price_vnd <= 0:
        raise BadRequest("Giá bán phải lớn hơn 0.")
    p.status = ProposalStatus.APPROVED
    p.approved_price_vnd = int(price_vnd)
    p.margin_pct = _d(margin_pct(int(price_vnd), p.landed_cost_vnd))
    p.decided_at = now_utc()
    await db.flush()
    await events.emit(
        "price.approved",
        {
            "candidate_id": str(p.candidate_id) if p.candidate_id else None,
            "price_vnd": int(price_vnd),
            "price_proposal_id": str(p.id),
            "product_id": str(p.product_id) if p.product_id else None,
        },
        db=db,
    )
    return p


# ---- d5: đơn đặt mẫu, đặt lô ---------------------------------------------------------------------------------------


def po_code(kind: POKind) -> str:
    prefix = {POKind.SAMPLE: "MAU", POKind.BATCH: "LO", POKind.RESTOCK: "BS"}[kind]
    return f"{prefix}-{local_today():%y%m%d}-{secrets.token_hex(2).upper()}"


async def _supplier(db: AsyncSession, supplier_id: uuid.UUID | None) -> Supplier | None:
    if not supplier_id:
        return None
    s = await db.get(Supplier, supplier_id)
    if s is None:
        raise NotFound("Không tìm thấy nhà cung cấp.")
    return s


def _language_for(supplier: Supplier | None, currency: str) -> Language:
    if supplier is not None:
        return supplier.language
    return Language.JA if currency == "JPY" else Language.ZH


async def _check_restock_lines(db: AsyncSession, lines: list[dict[str, Any]]) -> None:
    """Đơn nhập bù cộng vào tồn kho khi lô về → mỗi dòng phải chỉ rõ món (và phân loại đúng của món đó)."""
    from app.modules.catalog.models import ProductVariant  # chỉ đọc

    for ln in lines:
        if not ln.get("product_id"):
            raise BadRequest(
                "Mỗi dòng nhập bù phải chọn món để khi hàng về cộng đúng vào tồn kho.", code="restock_no_product"
            )
        if await db.get(Product, ln["product_id"]) is None:
            raise NotFound("Không tìm thấy món.")
        if ln.get("variant_id"):
            v = await db.get(ProductVariant, ln["variant_id"])
            if v is None or v.product_id != uuid.UUID(str(ln["product_id"])):
                raise BadRequest("Phân loại không thuộc món đã chọn.", code="restock_bad_variant")


async def create_po(
    db: AsyncSession, data: dict[str, Any], *, ai_generated: bool = False, compose: bool = True
) -> PurchaseOrder:
    kind = POKind(data.get("kind") or POKind.SAMPLE)
    supplier = await _supplier(db, data.get("supplier_id"))
    agent = await _supplier(db, data.get("agent_supplier_id"))
    if supplier is not None and supplier.is_blocked:
        raise BadRequest(f"Chị đã chặn «{supplier.name}», không đặt hàng được.", code="supplier_blocked")
    if kind == POKind.RESTOCK:
        await _check_restock_lines(db, data["lines"])
    currency = str(data.get("currency") or "CNY").upper()
    params = await cost_params(db)
    fx = _d(params.fx_rates.get(currency, 1)) if currency != "VND" else Decimal(1)
    po = PurchaseOrder(
        code=po_code(kind),
        kind=kind,
        status=POStatus.DRAFT,
        supplier_id=supplier.id if supplier else None,
        agent_supplier_id=agent.id if agent else None,
        drop_id=data.get("drop_id"),
        candidate_id=data.get("candidate_id"),
        currency=currency,
        fx_rate=fx,
        shipping_amount=_d(data.get("shipping_amount") or 0),
        fees_vnd=int(data.get("fees_vnd") or 0),
        expected_at=data.get("expected_at"),
        notes=data.get("notes"),
        ai_generated=ai_generated,
        message_language=Language.VI if agent else _language_for(supplier, currency),
    )
    for i, ln in enumerate(data["lines"]):
        qty = int(ln["quantity"])
        price = _d(ln["unit_price_amount"])
        unit_cost = await line_unit_cost(db, ln.get("product_id"), ln.get("candidate_id"))
        po.lines.append(
            PurchaseOrderLine(
                position=i, candidate_id=ln.get("candidate_id"), product_id=ln.get("product_id"),
                variant_id=ln.get("variant_id"),
                description=ln["description"], source_url=ln.get("source_url"), variant_spec=ln.get("variant_spec") or {},
                quantity=qty, unit_price_amount=price, line_total_amount=price * qty, unit_cost_vnd=unit_cost,
            )
        )  # fmt: skip
    recompute_totals(po)
    db.add(po)
    await db.flush()
    if compose:
        await compose_po_message(db, po, supplier, agent)
    return po


async def line_unit_cost(db: AsyncSession, product_id: Any, candidate_id: Any) -> int | None:
    """Giá vốn về tay dự kiến mỗi cái cho dòng đơn (catalog ghi sang tồn khi nhận lô nhập bù): bảng giá vốn của ứng
    viên → của sản phẩm → của ứng viên gốc của sản phẩm → giá vốn chụp lúc đặt giá bán."""
    if candidate_id:
        sheet = await current_sheet(db, candidate_id=candidate_id)
        return sheet.landed_cost_vnd if sheet else None
    if not product_id:
        return None
    sheet = await current_sheet(db, product_id=product_id)
    p = await db.get(Product, product_id) if sheet is None else None
    if p is not None and p.candidate_id:
        sheet = await current_sheet(db, candidate_id=p.candidate_id)
    if sheet is not None:
        return sheet.landed_cost_vnd
    return p.landed_cost_vnd if p is not None else None


def recompute_totals(po: PurchaseOrder) -> None:
    po.subtotal_amount = sum((ln.line_total_amount for ln in po.lines), Decimal(0))
    po.total_vnd = to_vnd(po.subtotal_amount + (po.shipping_amount or 0), po.fx_rate or 1) + (po.fees_vnd or 0)


async def compose_po_message(
    db: AsyncSession, po: PurchaseOrder, supplier: Supplier | None = None, agent: Supplier | None = None
) -> None:
    supplier = supplier or await _supplier(db, po.supplier_id)
    agent = agent or await _supplier(db, po.agent_supplier_id)
    lang = po.message_language or Language.ZH
    try:
        res = await ai.run(
            "supply.compose_order",
            ComposeOrderIn(
                supplier_name=(agent or supplier).name if (agent or supplier) else None,
                language=lang.value,
                kind=po.kind.value,
                via_agent=agent is not None,
                notes=po.notes,
                lines=[
                    OrderLineBrief(
                        description=ln.description, quantity=ln.quantity, unit_price_amount=float(ln.unit_price_amount),
                        currency=po.currency, source_url=ln.source_url,
                        variant=", ".join(f"{k}: {v}" for k, v in (ln.variant_spec or {}).items()) or None,
                    )
                    for ln in po.lines
                ],
            ),
            ComposeOrderOut,
        )  # fmt: skip
    except ai.AIError as e:
        log.warning("Chưa soạn được nội dung đơn %s: %s", po.code, e)
        return
    po.message_draft = res.output.message_original
    po.ai_generated = True
    vi = res.output.message_vi
    if vi and vi != po.message_draft:
        po.notes = (po.notes + "\n\n" if po.notes else "") + f"Bản dịch: {vi}"


async def po_preview(db: AsyncSession, po: PurchaseOrder) -> dict[str, Any]:
    supplier = await _supplier(db, po.supplier_id)
    return {
        "code": po.code,
        "kind": po.kind.value,
        "supplier": supplier.name if supplier else None,
        "currency": po.currency,
        "lines": [
            {"description": ln.description, "quantity": ln.quantity, "unit_price_amount": float(ln.unit_price_amount)}
            for ln in po.lines
        ],
        "subtotal_amount": float(po.subtotal_amount),
        "total_vnd": po.total_vnd,
        "message": po.message_draft,
    }


async def submit_po(db: AsyncSession, po: PurchaseOrder) -> PurchaseOrder:
    """Đưa đơn qua control.propose («Luôn hỏi chị»): đơn chuyển sang chờ chị duyệt."""
    if po.status not in (POStatus.DRAFT, POStatus.PENDING_APPROVAL):
        raise Conflict("Đơn này đã duyệt hoặc đã gửi rồi.", code="po_not_draft")
    if not po.lines:
        raise BadRequest("Đơn chưa có dòng hàng nào.")
    supplier = await _supplier(db, po.supplier_id)
    kind = {POKind.SAMPLE: "đặt mẫu", POKind.BATCH: "đặt lô", POKind.RESTOCK: "nhập bù"}[po.kind]
    outcome = await control.propose(
        "supply.place_order",
        f"Duyệt {kind} {po.code}" + (f" · {supplier.name}" if supplier else ""),
        {"purchase_order_id": str(po.id), "message_draft": po.message_draft},
        await po_preview(db, po),
        db=db,
        summary=f"{sum(ln.quantity for ln in po.lines)} cái, khoảng {_vnd(po.total_vnd)}.",
        rationale=po.notes,
        ref_type="purchase_orders",
        ref_id=po.id,
        dedupe_key=f"po:{po.id}",
        ai_generated=po.ai_generated,
        priority=5,
    )
    if outcome.status == "pending":
        po.status = POStatus.PENDING_APPROVAL
        po.approval_item_id = outcome.item_id
        # đơn nhập bù gom từ hàng đặt trước: việc «gom» (nếu còn chờ) nhường cho việc duyệt đặt hàng này
        await control.cancel_pending(db, action="supply.preorder_restock", ref_type="purchase_orders", ref_id=po.id)
    await db.flush()
    return po


async def apply_place_order(db: AsyncSession, payload: dict[str, Any]) -> PurchaseOrder:
    po = await get_po(db, uuid.UUID(payload["purchase_order_id"]))
    if po.status not in (POStatus.DRAFT, POStatus.PENDING_APPROVAL):
        raise Conflict("Đơn này đã được xử lý.")
    if payload.get("message_draft") is not None:
        po.message_draft = payload["message_draft"]
    po.status = POStatus.APPROVED
    po.approved_at = now_utc()
    await db.flush()
    return po


async def get_po(db: AsyncSession, po_id: uuid.UUID) -> PurchaseOrder:
    po = await db.get(PurchaseOrder, po_id)
    if po is None:
        raise NotFound("Không tìm thấy đơn đặt hàng.")
    return po


async def sample_order_for(
    db: AsyncSession, candidate_id: uuid.UUID, *, quantity: int = 1, supplier_id: uuid.UUID | None = None,
    ai_generated: bool = True, skip_if_exists: bool = False,
) -> PurchaseOrder | None:  # fmt: skip
    """AI soạn đơn mua mẫu từ ứng viên rồi đưa chị duyệt. `skip_if_exists` để người nghe sự kiện chạy lặp lại không trùng."""
    cand = await db.get(Candidate, candidate_id)
    if cand is None:
        raise NotFound("Không tìm thấy ứng viên.")
    if skip_if_exists:
        exists = await db.scalar(
            select(PurchaseOrder.id).where(
                PurchaseOrder.candidate_id == candidate_id,
                PurchaseOrder.kind == POKind.SAMPLE,
                PurchaseOrder.status != POStatus.CANCELLED,
            )
        )
        if exists:
            return None
    po = await create_po(
        db,
        {
            "kind": POKind.SAMPLE,
            "supplier_id": supplier_id or cand.supplier_id,
            "candidate_id": cand.id,
            "currency": cand.price_currency or "CNY",
            "notes": f"Mua mẫu để thử «{cand.title_vi}».",
            "lines": [
                {
                    "candidate_id": cand.id,
                    "description": cand.title_original or cand.title_vi,
                    "source_url": cand.source_url,
                    "quantity": quantity,
                    "unit_price_amount": cand.price_amount or 0,
                }
            ],
        },
        ai_generated=ai_generated,
    )
    return await submit_po(db, po)


BATCH_ORDER_STATUSES = (
    OrderStatus.CONFIRMED, OrderStatus.AWAITING_STOCK, OrderStatus.READY_TO_SHIP, OrderStatus.SHIPPING,
    OrderStatus.DELIVERED, OrderStatus.COMPLETED,
)  # fmt: skip


async def batch_orders_for_drop(db: AsyncSession, drop_id: uuid.UUID) -> list[PurchaseOrder]:
    """Nghe drop.closed: cộng số lượng các đơn đã chốt theo nhà cung cấp, soạn mỗi NCC một đơn đặt lô chờ chị duyệt.
    Chạy lặp lại không sinh trùng (bỏ qua NCC đã có đơn của đợt này)."""
    drop = await db.get(Drop, drop_id)
    if drop is None:
        return []
    rows = (
        await db.execute(
            select(DropItem.product_id, func.sum(OrderItem.quantity))
            .join(OrderItem, OrderItem.drop_item_id == DropItem.id)
            .join(Order, Order.id == OrderItem.order_id)
            .where(DropItem.drop_id == drop_id, Order.status.in_(BATCH_ORDER_STATUSES))
            .group_by(DropItem.product_id)
        )
    ).all()
    groups: dict[uuid.UUID | None, list[tuple[Candidate | None, Product, int]]] = {}
    for product_id, qty in rows:
        product = await db.get(Product, product_id)
        if product is None or not qty:
            continue
        cand = await db.get(Candidate, product.candidate_id) if product.candidate_id else None
        groups.setdefault(cand.supplier_id if cand else None, []).append((cand, product, int(qty)))
    created: list[PurchaseOrder] = []
    for supplier_id, items in groups.items():
        cond = PurchaseOrder.supplier_id.is_(None) if supplier_id is None else PurchaseOrder.supplier_id == supplier_id
        if await db.scalar(
            select(PurchaseOrder.id).where(
                PurchaseOrder.drop_id == drop_id, cond, PurchaseOrder.status != POStatus.CANCELLED
            )
        ):
            continue
        currency = next((c.price_currency for c, _, _ in items if c and c.price_currency), "CNY")
        po = await create_po(
            db,
            {
                "kind": POKind.BATCH,
                "supplier_id": supplier_id,
                "drop_id": drop_id,
                "currency": currency,
                "notes": f"Đặt lô cho đợt {drop.code}: {sum(q for _, _, q in items)} cái từ các đơn đã chốt.",
                "lines": [
                    {
                        "candidate_id": c.id if c else None,
                        "product_id": p.id,
                        "description": (c.title_original if c and c.title_original else p.name),
                        "source_url": c.source_url if c else None,
                        "quantity": q,
                        "unit_price_amount": (c.price_amount if c and c.price_amount else 0),
                    }
                    for c, p, q in items
                ],
            },
            ai_generated=True,
        )
        created.append(await submit_po(db, po))
    return created


async def set_po_status(
    db: AsyncSession, po: PurchaseOrder, to: str, user: User | None, note: str | None
) -> PurchaseOrder:
    if to == "sent":
        if po.status != POStatus.APPROVED:
            raise Conflict("Đơn cần được chị duyệt trước khi gửi.", code="po_not_approved")
        po.status = POStatus.SENT
        po.sent_at = now_utc()
        if not await db.scalar(select(InboundShipment.id).where(InboundShipment.purchase_order_id == po.id)):
            await create_inbound(db, {"purchase_order_id": po.id, "eta": po.expected_at}, source="system")
    elif to == "confirmed":
        if po.status != POStatus.SENT:
            raise Conflict("Chỉ đơn đã gửi mới xác nhận được.")
        po.status = POStatus.CONFIRMED
    elif to == "cancelled":
        if po.status in (POStatus.PARTIALLY_RECEIVED, POStatus.RECEIVED):
            raise Conflict("Hàng đã về, không huỷ đơn được.")
        po.status = POStatus.CANCELLED
        for action in ("supply.place_order", "supply.preorder_restock"):
            await control.cancel_pending(db, action=action, ref_type="purchase_orders", ref_id=po.id)
    if note:
        po.notes = (po.notes + "\n" if po.notes else "") + note
    await control.audit(
        db, "supply.po_status", user=user, entity_type="purchase_orders", entity_id=po.id,
        summary=f"Đơn {po.code}: {to}", data={"note": note},
    )  # fmt: skip
    await db.flush()
    if po.supplier_id:
        await recompute_supplier(db, po.supplier_id)
    return po


EXPENSE_CATEGORY = {"deposit": None, "payment": None, "shipping": "shipping", "fee": "fees"}


async def record_payment(db: AsyncSession, po: PurchaseOrder, data: dict[str, Any], user: User | None) -> PurchaseOrder:
    """Chị ghi khoản đã trả cho đơn. Phát `expense.recorded` để module finance ghi sổ (supply không ghi bảng `expenses`)."""
    if po.status in (POStatus.DRAFT, POStatus.PENDING_APPROVAL, POStatus.CANCELLED):
        raise Conflict("Đơn chưa được duyệt nên chưa ghi trả tiền được.", code="po_not_approved")
    amount = int(data["amount_vnd"])
    kind = data.get("kind") or "payment"
    po.paid_vnd = (po.paid_vnd or 0) + amount
    if kind == "deposit":
        po.deposit_vnd = (po.deposit_vnd or 0) + amount
    if po.paid_vnd >= po.total_vnd and po.status in (POStatus.APPROVED, POStatus.SENT, POStatus.CONFIRMED):
        po.status = POStatus.PAID
    await db.flush()
    supplier = await _supplier(db, po.agent_supplier_id or po.supplier_id)
    ref = uuid.uuid4().hex[:12]  # mỗi lần ghi trả tiền một khoá riêng → finance chống ghi trùng theo source_key
    category = EXPENSE_CATEGORY.get(kind) or ("samples" if po.kind == POKind.SAMPLE else "goods")
    paid_on: date = data.get("paid_on") or local_today()
    label = {"deposit": "Đặt cọc", "payment": "Thanh toán", "shipping": "Cước", "fee": "Phí"}[kind]
    po.notes = (po.notes + "\n" if po.notes else "") + f"Đã trả {_vnd(amount)} ({label.lower()}) ngày {paid_on:%d/%m}"
    await events.emit(
        "expense.recorded",
        {
            "expense_id": None,
            "source": "supply",
            "source_key": f"po:{po.id}:pay:{ref}",
            "purchase_order_id": str(po.id),
            "amount_vnd": amount,
            "category": category,
            "incurred_on": paid_on.isoformat(),
            "description": f"{label} đơn {po.code}" + (f": {data['note']}" if data.get("note") else ""),
            "vendor": supplier.name if supplier else None,
        },
        db=db,
    )
    await control.audit(
        db, "supply.payment_recorded", user=user, entity_type="purchase_orders", entity_id=po.id,
        summary=f"{label} {_vnd(amount)} cho đơn {po.code}", data={"amount_vnd": amount, "kind": kind},
    )  # fmt: skip
    await db.flush()
    return po


async def receive_po(db: AsyncSession, po: PurchaseOrder, lines: list[dict[str, Any]]) -> PurchaseOrder:
    if po.status in (POStatus.DRAFT, POStatus.PENDING_APPROVAL, POStatus.CANCELLED):
        raise Conflict("Đơn chưa được duyệt, chưa nhận hàng được.")
    by_id = {ln.id: ln for ln in po.lines}
    for row in lines:
        ln = by_id.get(row["line_id"])
        if ln is None:
            raise BadRequest("Dòng hàng không thuộc đơn này.")
        if row.get("defect_qty", 0) > row["received_qty"]:
            raise BadRequest("Số lỗi không được lớn hơn số đã nhận.")
        ln.received_qty = row["received_qty"]
        ln.defect_qty = row.get("defect_qty", 0)
    full = all(ln.received_qty >= ln.quantity for ln in po.lines)
    po.status = POStatus.RECEIVED if full else POStatus.PARTIALLY_RECEIVED
    po.received_at = po.received_at or now_utc()
    await db.flush()
    if po.supplier_id:
        await recompute_supplier(db, po.supplier_id)
    return po


# ---- d7: lô hàng về ------------------------------------------------------------------------------------------------

INBOUND_ORDER = [
    InboundStatus.ORDERED, InboundStatus.SELLER_SHIPPED, InboundStatus.AT_AGENT_WAREHOUSE,
    InboundStatus.INTERNATIONAL_TRANSIT, InboundStatus.CUSTOMS, InboundStatus.DOMESTIC_TRANSIT, InboundStatus.DELIVERED,
]  # fmt: skip
INBOUND_LABELS = {
    InboundStatus.ORDERED: "Đã đặt",
    InboundStatus.SELLER_SHIPPED: "Bên bán đã gửi",
    InboundStatus.AT_AGENT_WAREHOUSE: "Về kho bên bán / kho mua hộ",
    InboundStatus.INTERNATIONAL_TRANSIT: "Đang về Việt Nam",
    InboundStatus.CUSTOMS: "Đang thông quan",
    InboundStatus.DOMESTIC_TRANSIT: "Đang giao về nhà",
    InboundStatus.DELIVERED: "Đã về nhà",
    InboundStatus.PROBLEM: "Có vấn đề",
}
# Trạng thái vận đơn của tích hợp `shipping` → mốc lô hàng về
TRACKING_MAP = {
    "picked_up": InboundStatus.SELLER_SHIPPED,
    "in_transit": InboundStatus.INTERNATIONAL_TRANSIT,
    "out_for_delivery": InboundStatus.DOMESTIC_TRANSIT,
    "delivered": InboundStatus.DELIVERED,
    "failed_delivery": InboundStatus.PROBLEM,
    "returning": InboundStatus.PROBLEM,
    "returned": InboundStatus.PROBLEM,
}


async def create_inbound(db: AsyncSession, data: dict[str, Any], *, source: str = "manual") -> InboundShipment:
    if data.get("purchase_order_id"):
        await get_po(db, data["purchase_order_id"])
    ship = InboundShipment(
        **{k: v for k, v in data.items() if v is not None},
        status=InboundStatus.ORDERED,
        milestones=[{"status": "ordered", "at": now_utc().isoformat(), "note": None, "source": source}],
    )
    db.add(ship)
    await db.flush()
    return ship


async def add_milestone(
    db: AsyncSession, ship: InboundShipment, status: InboundStatus, *, note: str | None = None,
    at: datetime | None = None, source: str = "manual",
) -> InboundShipment:  # fmt: skip
    """Thêm mốc. Lần đầu về tới nhà thì phát `inbound.arrived` (chỉ một lần cho mỗi lô)."""
    already = any(m.get("status") == InboundStatus.DELIVERED.value for m in ship.milestones)
    ship.milestones = [
        *ship.milestones,
        {"status": status.value, "at": (at or now_utc()).isoformat(), "note": note, "source": source},
    ]
    ship.status = status
    if status == InboundStatus.PROBLEM and note:
        ship.problem_note = note
    if status == InboundStatus.DELIVERED and not already:
        ship.received_at = at or now_utc()
        await db.flush()
        await events.emit("inbound.arrived", {"inbound_shipment_id": str(ship.id)}, db=db)
    await db.flush()
    return ship


ACTION_TRACK = "supply.track_inbound"


async def sync_tracking(db: AsyncSession, ship: InboundShipment, *, log: bool = False) -> int:
    """Cập nhật mốc từ tích hợp `shipping` (driver mặc định mock). Chỉ tiến lên, không lùi. Trả số mốc mới.

    `log=True` (AI tự dò mốc theo lịch): có mốc mới thì đi qua `control.propose` (`supply.track_inbound`) để ghi
    nhật ký AI; không có mốc mới thì không ghi gì. Chị tự bấm «Cập nhật mốc» thì áp thẳng."""
    if not ship.tracking_code:
        raise BadRequest("Lô này chưa có mã vận đơn để theo dõi.", code="no_tracking")
    try:
        info = await get_driver("shipping").track(ship.tracking_code)
    except IntegrationError as e:
        raise BadRequest(f"Chưa tra được vận đơn: {e}", code="tracking_failed") from e
    seen = {m.get("status") for m in ship.milestones}
    rank = {s: i for i, s in enumerate(INBOUND_ORDER)}
    current = ship.status
    found: list[dict[str, Any]] = []
    for ev in info.events:
        target = TRACKING_MAP.get(ev.status.value)
        if target is None or target.value in seen:
            continue
        if target != InboundStatus.PROBLEM and rank.get(target, 0) <= rank.get(current, 0):
            continue
        found.append({"status": target.value, "at": ev.occurred_at.isoformat() if ev.occurred_at else None,
                      "note": ev.description})  # fmt: skip
        seen.add(target.value)
        current = target
    if not found:
        return 0
    if not log:
        await apply_tracking(db, ship, found)
        return len(found)
    po = await db.get(PurchaseOrder, ship.purchase_order_id) if ship.purchase_order_id else None
    name = ship.code or (po.code if po else None) or ship.tracking_code
    labels = [INBOUND_LABELS[InboundStatus(e["status"])] for e in found]
    outcome = await control.propose(
        ACTION_TRACK,
        f"Lô {name}: {labels[-1]}",
        {"inbound_shipment_id": str(ship.id), "events": found},
        {"code": name, "tracking_code": ship.tracking_code, "items": labels},
        db=db, summary="Mốc mới từ hãng vận chuyển: " + ", ".join(labels) + ".",
        rationale=f"Tra vận đơn {ship.tracking_code}" + (f" ({ship.carrier})" if ship.carrier else "") + ".",
        ref_type="inbound_shipments", ref_id=ship.id, dedupe_key=f"track:{ship.id}", ai_generated=False,
    )  # fmt: skip
    return len(found) if outcome.status == "applied" else 0


async def apply_tracking(db: AsyncSession, ship: InboundShipment, found: list[dict[str, Any]]) -> dict[str, Any]:
    """Thêm các mốc đã dò. Trả dữ liệu hoàn tác (None nếu lô đã báo về nhà: đơn và kho đã nhận tin)."""
    before = {"status": ship.status.value, "milestones": list(ship.milestones), "problem_note": ship.problem_note}
    seen = {m.get("status") for m in ship.milestones}
    for e in found:
        if e["status"] in seen:  # đã có (chị vừa cập nhật tay): bỏ qua
            continue
        at = datetime.fromisoformat(e["at"]) if e.get("at") else None
        await add_milestone(db, ship, InboundStatus(e["status"]), note=e.get("note"), at=at, source="shipping")
        seen.add(e["status"])
    return before


async def _get_ship(db: AsyncSession, inbound_id: uuid.UUID) -> InboundShipment:
    s = await db.get(InboundShipment, inbound_id)
    if s is None:
        raise NotFound("Không tìm thấy lô hàng.")
    return s


async def apply_track_action(db: AsyncSession, payload: dict[str, Any]) -> control.HandlerResult:
    ship = await _get_ship(db, uuid.UUID(payload["inbound_shipment_id"]))
    before = await apply_tracking(db, ship, payload["events"])
    arrived = any(e["status"] == InboundStatus.DELIVERED.value for e in payload["events"])
    return control.HandlerResult(
        result={"inbound_shipment_id": str(ship.id), "status": ship.status.value},
        undo=None if arrived else {"inbound_shipment_id": str(ship.id), "before": before},
        summary=None,  # dùng tóm tắt lúc đề xuất (các mốc mới)
        ref_type="inbound_shipments",
        ref_id=ship.id,
    )


async def undo_track_action(db: AsyncSession, undo: dict[str, Any]) -> None:
    ship = await _get_ship(db, uuid.UUID(undo["inbound_shipment_id"]))
    b = undo["before"]
    ship.status = InboundStatus(b["status"])
    ship.milestones = list(b["milestones"])
    ship.problem_note = b.get("problem_note")
    await db.flush()


# ---- d4: chứng từ nguồn gốc ----------------------------------------------------------------------------------------

REQUIRED_DOCS = {
    POKind.SAMPLE: [],
    POKind.BATCH: [DocumentKind.INVOICE, DocumentKind.ORIGINAL_LABEL],
    POKind.RESTOCK: [DocumentKind.INVOICE, DocumentKind.ORIGINAL_LABEL],
}
DOC_LABELS = {
    DocumentKind.INVOICE: "Hoá đơn mua",
    DocumentKind.CUSTOMS_DECLARATION: "Tờ khai hải quan",
    DocumentKind.ORIGINAL_LABEL: "Ảnh nhãn gốc",
    DocumentKind.PACKING_LIST: "Phiếu đóng gói",
    DocumentKind.PAYMENT_RECEIPT: "Biên nhận thanh toán",
    DocumentKind.CERTIFICATE: "Chứng nhận, công bố",
    DocumentKind.CONTRACT: "Hợp đồng",
    DocumentKind.OTHER: "Chứng từ khác",
}
DOC_CHECK_STATUSES = (
    POStatus.APPROVED, POStatus.SENT, POStatus.CONFIRMED, POStatus.PAID, POStatus.PARTIALLY_RECEIVED, POStatus.RECEIVED,
)  # fmt: skip


async def po_document_kinds(db: AsyncSession, po_ids: list[uuid.UUID]) -> dict[uuid.UUID, set[str]]:
    if not po_ids:
        return {}
    out: dict[uuid.UUID, set[str]] = {i: set() for i in po_ids}
    for po_id, kind in await db.execute(
        select(ProvenanceDocument.purchase_order_id, ProvenanceDocument.kind).where(
            ProvenanceDocument.purchase_order_id.in_(po_ids)
        )
    ):
        out[po_id].add(kind.value)
    for po_id, kind in await db.execute(
        select(InboundShipment.purchase_order_id, ProvenanceDocument.kind)
        .join(ProvenanceDocument, ProvenanceDocument.inbound_shipment_id == InboundShipment.id)
        .where(InboundShipment.purchase_order_id.in_(po_ids))
    ):
        out[po_id].add(kind.value)
    return out


def missing_docs(po: PurchaseOrder, have: set[str]) -> list[str]:
    if po.status not in DOC_CHECK_STATUSES:
        return []
    return [k.value for k in REQUIRED_DOCS.get(po.kind, []) if k.value not in have]


async def document_warnings(db: AsyncSession) -> list[dict[str, Any]]:
    pos = list(
        (
            await db.execute(
                select(PurchaseOrder)
                .where(
                    PurchaseOrder.kind.in_([POKind.BATCH, POKind.RESTOCK]),
                    PurchaseOrder.status.in_(DOC_CHECK_STATUSES),
                )
                .order_by(PurchaseOrder.created_at.desc())
            )
        ).scalars()
    )
    kinds = await po_document_kinds(db, [p.id for p in pos])
    names = await supplier_names(db, {p.supplier_id for p in pos if p.supplier_id})
    out = []
    for p in pos:
        miss = missing_docs(p, kinds.get(p.id, set()))
        if miss:
            out.append(
                {
                    "purchase_order_id": p.id, "po_code": p.code, "kind": p.kind, "status": p.status,
                    "supplier_name": names.get(p.supplier_id) if p.supplier_id else None, "missing": miss,
                    "missing_labels": [DOC_LABELS[DocumentKind(m)] for m in miss],
                }
            )  # fmt: skip
    return out


async def supplier_names(db: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    return dict((await db.execute(select(Supplier.id, Supplier.name).where(Supplier.id.in_(ids)))).all())


# ---- d6: nhắn hỏi nhà cung cấp -------------------------------------------------------------------------------------


async def draft_inquiry(db: AsyncSession, supplier: Supplier, data: dict[str, Any]) -> SupplierMessage:
    cand = await db.get(Candidate, data["candidate_id"]) if data.get("candidate_id") else None
    lang = supplier.language if supplier.language in (Language.ZH, Language.JA) else Language.ZH
    res = await ai.run(
        "supply.compose_inquiry",
        InquiryAIIn(
            supplier_name=supplier.name, language=lang.value,
            product_title=cand.title_vi if cand else None, product_title_original=cand.title_original if cand else None,
            source_url=cand.source_url if cand else None, topics=list(data.get("topics") or []),
            quantity=data.get("quantity"), extra=data.get("extra"),
        ),
        InquiryAIOut,
    )  # fmt: skip
    msg = SupplierMessage(
        supplier_id=supplier.id,
        candidate_id=cand.id if cand else None,
        purchase_order_id=data.get("purchase_order_id"),
        direction=MessageDirection.OUTBOUND,
        language=lang,
        body_original=res.output.body_original,
        body_vi=res.output.body_vi,
        status=SupplierMessageStatus.PENDING_REVIEW,
        ai_generated=True,
        ai_run_id=res.run_id,
    )
    db.add(msg)
    await db.flush()
    outcome = await control.propose(
        "supply.send_supplier_message",
        f"Tin hỏi {supplier.name}" + (f" về {cand.title_vi}" if cand else ""),
        {"message_id": str(msg.id), "body_original": msg.body_original, "body_vi": msg.body_vi},
        {"supplier": supplier.name, "language": lang.value, "body_original": msg.body_original, "body_vi": msg.body_vi},
        db=db, ref_type="supplier_messages", ref_id=msg.id, ai_run_id=res.run_id, dedupe_key=f"msg:{msg.id}",
    )  # fmt: skip
    if outcome.status == "pending":
        msg.approval_item_id = outcome.item_id
    await db.flush()
    return msg


async def apply_message_approval(db: AsyncSession, payload: dict[str, Any]) -> SupplierMessage:
    msg = await get_message(db, uuid.UUID(payload["message_id"]))
    if msg.status not in (SupplierMessageStatus.DRAFT, SupplierMessageStatus.PENDING_REVIEW):
        raise Conflict("Tin này đã được xử lý.")
    if payload.get("body_original"):
        msg.body_original = payload["body_original"]
    if payload.get("body_vi") is not None:
        msg.body_vi = payload["body_vi"]
    msg.status = SupplierMessageStatus.APPROVED
    await db.flush()
    return msg


async def get_message(db: AsyncSession, msg_id: uuid.UUID) -> SupplierMessage:
    m = await db.get(SupplierMessage, msg_id)
    if m is None:
        raise NotFound("Không tìm thấy tin nhắn.")
    return m


async def mark_sent(db: AsyncSession, msg: SupplierMessage, channel: SupplierChannel) -> SupplierMessage:
    if msg.status != SupplierMessageStatus.APPROVED:
        raise Conflict("Tin cần được chị duyệt trước khi gửi.", code="message_not_approved")
    msg.status = SupplierMessageStatus.SENT
    msg.channel = channel
    msg.sent_at = now_utc()
    await db.flush()
    return msg


async def record_reply(db: AsyncSession, supplier: Supplier, data: dict[str, Any]) -> SupplierMessage:
    """Chị dán câu trả lời của nhà cung cấp → AI dịch và rút giá, số lượng tối thiểu, thời gian."""
    asked = await db.scalar(
        select(SupplierMessage.body_vi)
        .where(SupplierMessage.supplier_id == supplier.id, SupplierMessage.direction == MessageDirection.OUTBOUND)
        .order_by(SupplierMessage.created_at.desc())
        .limit(1)
    )
    msg = SupplierMessage(
        supplier_id=supplier.id,
        candidate_id=data.get("candidate_id"),
        purchase_order_id=data.get("purchase_order_id"),
        direction=MessageDirection.INBOUND,
        language=supplier.language,
        body_original=data["body_original"].strip(),
        status=SupplierMessageStatus.RECEIVED,
    )
    db.add(msg)
    await db.flush()
    res = await ai.run(
        "supply.read_reply",
        ReplyAIIn(language=supplier.language.value, body_original=msg.body_original, asked=asked),
        ReplyAIOut,
    )
    msg.ai_run_id = res.run_id
    await control.propose(
        "supply.read_supplier_reply",
        f"Dịch tin của {supplier.name}",
        {
            "message_id": str(msg.id),
            "body_vi": res.output.body_vi,
            "extracted": {**res.output.extracted.model_dump(), "summary": res.output.summary},
        },
        {"body_vi": res.output.body_vi, "summary": res.output.summary},
        db=db, ref_type="supplier_messages", ref_id=msg.id, ai_run_id=res.run_id, dedupe_key=f"reply:{msg.id}",
    )  # fmt: skip
    await db.flush()
    return msg


async def apply_reply(db: AsyncSession, payload: dict[str, Any]) -> SupplierMessage:
    msg = await get_message(db, uuid.UUID(payload["message_id"]))
    msg.body_vi = payload.get("body_vi")
    msg.extracted = payload.get("extracted") or {}
    await db.flush()
    return msg


# ---- d4: AI đọc chứng từ ------------------------------------------------------------------------------------------

ACTION_READ_DOC = "supply.read_document"
# trường AI trích và chị sửa được (lưu trong `provenance_documents.extracted`)
EXTRACT_FIELDS = (
    "product_name", "product_name_vi", "manufacturer", "origin_country", "lot_number", "production_date",
    "expiry_date", "doc_number", "doc_date", "amount", "currency", "certifications", "summary",
)  # fmt: skip
MAX_DOC_IMAGES = 4
_AI_IMAGE_SIDE = 1600


def _jpeg(data: bytes) -> bytes | None:
    """Ảnh gửi AI: xoay đúng chiều, thu về ≤ 1600 px, JPEG (bỏ EXIF). Không mở được → None."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > 60_000_000:
            return None
        img = ImageOps.exif_transpose(img) or img
        img = img.convert("RGB")
        img.thumbnail((_AI_IMAGE_SIDE, _AI_IMAGE_SIDE))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        return buf.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return None


def document_inputs(data: bytes, content_type: str) -> tuple[str | None, list[ai.AIImage]]:
    """Chứng từ → (chữ trong PDF, ảnh gửi AI). PDF: lấy chữ 5 trang đầu và ảnh nhúng (bản chụp/quét) 3 trang đầu."""
    if content_type != "application/pdf":
        jpg = _jpeg(data)
        return None, ([ai.AIImage(data=jpg, media_type="image/jpeg")] if jpg else [])
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    text: list[str] = []
    images: list[ai.AIImage] = []
    try:
        reader = PdfReader(io.BytesIO(data))
        for i, page in enumerate(reader.pages[:5]):
            text.append(page.extract_text() or "")
            if i < 3 and len(images) < MAX_DOC_IMAGES:
                for im in page.images[:2]:
                    jpg = _jpeg(im.data)
                    if jpg:
                        images.append(ai.AIImage(data=jpg, media_type="image/jpeg"))
    except (PyPdfError, ValueError, KeyError, OSError) as e:
        log.info("PDF chứng từ không đọc được: %s", e)
    joined = "\n".join(t.strip() for t in text if t.strip())[:12000]
    return joined or None, images[:MAX_DOC_IMAGES]


def _parse_date(v: Any) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


async def read_document(db: AsyncSession, doc: ProvenanceDocument) -> ProvenanceDocument:
    """AI đọc chứng từ (d4, AI tự làm): trích tên hàng, NSX, xuất xứ, số lô/ngày, chứng nhận → `extracted`.
    Đi qua `control.propose` (`supply.read_document`, mặc định AI tự làm, hoàn tác được). Lỗi AI không chặn chị."""
    data = await get_storage().get(doc.storage_key)
    text, images = document_inputs(data, doc.content_type)
    if not text and not images:
        doc.extracted = {"status": "unreadable",
                         "note": "Không lấy được chữ hay ảnh từ tệp này. Chị chụp ảnh chứng từ rồi tải lại, hoặc nhập tay."}  # fmt: skip
        await db.flush()
        return doc
    po = await db.get(PurchaseOrder, doc.purchase_order_id) if doc.purchase_order_id else None
    if po is None and doc.inbound_shipment_id:
        ship = await db.get(InboundShipment, doc.inbound_shipment_id)
        po = await db.get(PurchaseOrder, ship.purchase_order_id) if ship and ship.purchase_order_id else None
    supplier_id = doc.supplier_id or (po.supplier_id if po else None)
    supplier = await db.get(Supplier, supplier_id) if supplier_id else None
    try:
        res = await ai.run(
            "supply.read_document",
            DocumentReadIn(
                kind=doc.kind.value, filename=doc.filename, pdf_text=text,
                expected_items=[ln.description for ln in po.lines][:10] if po else [],
                supplier_name=supplier.name if supplier else None,
            ),
            DocumentExtract,
            images=images,
        )  # fmt: skip
    except ai.AIError as e:
        log.warning("AI chưa đọc được chứng từ %s: %s", doc.id, e)
        doc.extracted = {"status": "failed", "note": e.message}
        await db.flush()
        return doc
    out = res.output
    extracted = {
        **{k: v for k, v in out.model_dump().items() if k in EXTRACT_FIELDS},
        "readable": out.readable,
        "status": "read",
        "source": "pdf_text" if text and not images else "image",
        "ai_run_id": str(res.run_id),
    }
    label = DOC_LABELS[doc.kind]
    outcome = await control.propose(
        ACTION_READ_DOC,
        f"Đọc chứng từ: {label}" + (f" · {po.code}" if po else ""),
        {"document_id": str(doc.id), "extracted": extracted},
        {"kind": label, "summary": out.summary, "fields": {k: extracted[k] for k in EXTRACT_FIELDS if extracted.get(k)}},
        db=db, summary=out.summary if out.readable else "Chứng từ mờ hoặc không đọc được, chị xem lại tệp.",
        rationale="Đọc từ " + ("chữ trong PDF" if text else "ảnh chứng từ") + "; trường nào không thấy rõ thì để trống.",
        ref_type="provenance_documents", ref_id=doc.id, ai_run_id=res.run_id, dedupe_key=f"doc:{doc.id}",
    )  # fmt: skip
    if outcome.status == "pending":
        doc.extracted = {"status": "pending"}
    elif outcome.status in ("blocked", "failed"):
        doc.extracted = {"status": "off" if outcome.status == "blocked" else "failed"}
    await db.flush()
    return doc


async def apply_document_read(db: AsyncSession, payload: dict[str, Any]) -> control.HandlerResult:
    doc = await db.get(ProvenanceDocument, uuid.UUID(payload["document_id"]))
    if doc is None:
        raise NotFound("Chứng từ đã bị xoá.")
    if (doc.extracted or {}).get("edited"):
        raise Conflict("Chị đã sửa thông tin chứng từ này, AI không ghi đè.", code="document_edited")
    before = {"extracted": dict(doc.extracted or {}), "doc_number": doc.doc_number,
              "doc_date": doc.doc_date.isoformat() if doc.doc_date else None,
              "amount": str(doc.amount) if doc.amount is not None else None, "currency": doc.currency}  # fmt: skip
    ex = dict(payload["extracted"])
    doc.extracted = ex
    # chỉ điền các ô chị còn để trống
    if not doc.doc_number and ex.get("doc_number"):
        doc.doc_number = str(ex["doc_number"])[:100]
    if doc.doc_date is None:
        doc.doc_date = _parse_date(ex.get("doc_date"))
    if doc.amount is None and ex.get("amount") is not None:
        doc.amount = _d(ex["amount"])
    if not doc.currency and ex.get("currency") and len(str(ex["currency"])) == 3:
        doc.currency = str(ex["currency"]).upper()
    await db.flush()
    return control.HandlerResult(
        result={"document_id": str(doc.id)}, undo={"document_id": str(doc.id), "before": before},
        summary=ex.get("summary") or "Đã đọc chứng từ", ref_type="provenance_documents", ref_id=doc.id,
    )  # fmt: skip


async def undo_document_read(db: AsyncSession, undo: dict[str, Any]) -> None:
    doc = await db.get(ProvenanceDocument, uuid.UUID(undo["document_id"]))
    if doc is None:
        return
    b = undo["before"]
    doc.extracted = b["extracted"]
    doc.doc_number = b["doc_number"]
    doc.doc_date = _parse_date(b["doc_date"])
    doc.amount = _d(b["amount"]) if b["amount"] is not None else None
    doc.currency = b["currency"]
    await db.flush()


async def edit_document(
    db: AsyncSession, doc: ProvenanceDocument, data: dict[str, Any], user: User
) -> ProvenanceDocument:
    """Chị sửa thông tin chứng từ (cả phần AI đọc). Đã sửa thì AI đọc lại không ghi đè (trừ khi chị bấm đọc lại)."""
    ex_in = data.pop("extracted", None)
    for k, v in data.items():
        setattr(doc, k, v.upper() if k == "currency" and v else v)
    if ex_in is not None:
        ex = dict(doc.extracted or {})
        for k, v in ex_in.items():
            if k in EXTRACT_FIELDS:
                ex[k] = v
        ex.update(edited=True, status="read", edited_at=now_utc().isoformat())
        doc.extracted = ex
    await control.audit(
        db, "supply.document_edited", user=user, entity_type="provenance_documents", entity_id=doc.id,
        summary=f"Sửa chứng từ {DOC_LABELS[doc.kind]}", data={"fields": sorted([*data, *(ex_in or {})])},
    )  # fmt: skip
    await db.flush()
    return doc
