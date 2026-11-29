"""Route của connector: siêu dữ liệu OAuth (`/.well-known/*`, web chuyển tiếp sang), máy chủ cấp quyền
(`/api/oauth/*`), trang cấp quyền + ứng dụng đã kết nối (`/api/desk/connector/*`) và máy chủ MCP (`/api/mcp`)."""

from __future__ import annotations

import base64
import html
import uuid
from datetime import datetime
from urllib.parse import unquote, urlsplit

from fastapi import APIRouter, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core import ratelimit
from app.core.db import DbSession
from app.core.deps import CurrentUser
from app.core.errors import BadRequest, Forbidden, NotFound
from app.modules.connector import oauth
from app.modules.connector.models import OAuthClient, OAuthGrant
from app.modules.connector.server import MCPEndpoint
from app.modules.connector.server import lifespan as lifespan
from app.modules.control.models import User, UserRole
from app.modules.control.service import audit

NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


async def _limit(request: Request, bucket: str, max_hits: int, window: float) -> JSONResponse | None:
    if await ratelimit.hit(f"oauth:{bucket}:{ratelimit.client_ip(request)}", max_hits, window):
        return None
    body = {"error": "slow_down", "error_description": "Gọi nhanh quá, đợi một chút rồi thử lại."}
    return JSONResponse(body, status_code=429, headers={"Retry-After": "60"})


def _oauth_error(e: oauth.OAuthError) -> JSONResponse:
    return JSONResponse(e.body(), status_code=e.status, headers=NO_STORE)


# ---- siêu dữ liệu (RFC 9728, RFC 8414) ---------------------------------------------------------------------------

well_known = APIRouter(prefix="/.well-known", tags=["oauth"], include_in_schema=False)


@well_known.get("/oauth-protected-resource")
@well_known.get("/oauth-protected-resource/{_path:path}")
async def protected_resource(_path: str = "") -> JSONResponse:
    return JSONResponse(oauth.protected_resource_metadata(), headers={"Cache-Control": "public, max-age=3600"})


@well_known.get("/oauth-authorization-server")
@well_known.get("/oauth-authorization-server/{_path:path}")
async def authorization_server(_path: str = "") -> JSONResponse:
    return JSONResponse(oauth.authorization_server_metadata(), headers={"Cache-Control": "public, max-age=3600"})


# ---- máy chủ cấp quyền -------------------------------------------------------------------------------------------

oauth_router = APIRouter(prefix="/api/oauth", tags=["oauth"], include_in_schema=False)


@oauth_router.post("/register")
async def register(request: Request, db: DbSession) -> JSONResponse:
    if limited := await _limit(request, "register", 20, 3600):
        return limited
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return JSONResponse({"error": "invalid_client_metadata", "error_description": "Cần JSON."}, status_code=400)
    try:
        client = await oauth.register_client(db, body)
    except oauth.OAuthError as e:
        return _oauth_error(e)
    await audit(db, "connector.client_registered", entity_type="oauth_client", entity_id=client.client_id,
                summary=f"Ứng dụng tự đăng ký: {client.client_name}", ip=ratelimit.client_ip(request))  # fmt: skip
    return JSONResponse(oauth.client_info(client), status_code=201, headers=NO_STORE)


def _error_page(message: str, status_code: int = 400) -> HTMLResponse:
    body = (
        '<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        '<title>Kết nối Hàng Chọn</title><body style="font-family:system-ui;max-width:28rem;margin:4rem auto;'
        f'padding:0 1rem;color:#1C1D22;background:#F6F6F2"><h1>Chưa kết nối được</h1><p>{html.escape(message)}</p>'
        "<p>Chị quay lại Claude và bấm kết nối lại nhé.</p></body></html>"
    )
    return HTMLResponse(body, status_code=status_code, headers=NO_STORE)


@oauth_router.get("/authorize")
async def authorize(request: Request, db: DbSession) -> Response:
    if await _limit(request, "authorize", 60, 600):
        return _error_page("Thử nhiều lần quá, chị đợi vài phút.", 429)
    try:
        _, res = await oauth.validate_authorize(db, dict(request.query_params))
    except oauth.OAuthError as e:
        return _error_page(e.description)
    if isinstance(res, str):  # lỗi gửi về được cho ứng dụng
        return RedirectResponse(res, status_code=302, headers=NO_STORE)
    return RedirectResponse(f"{oauth.issuer()}/desk/ket-noi?req={oauth.sign_request(res)}", 302, headers=NO_STORE)


async def _form(request: Request) -> dict[str, str]:
    form = await request.form()
    out = {k: v for k, v in form.items() if isinstance(v, str)}
    auth = request.headers.get("authorization", "")
    if not out.get("client_id") and auth[:6].lower() == "basic ":  # client_secret_basic với khoá rỗng
        try:
            out["client_id"] = unquote(base64.b64decode(auth[6:].strip()).decode().split(":", 1)[0])
        except (ValueError, UnicodeDecodeError):
            pass
    return out


@oauth_router.post("/token")
async def token(request: Request, db: DbSession) -> JSONResponse:
    if limited := await _limit(request, "token", 60, 600):
        return limited
    try:
        out = await oauth.exchange(db, await _form(request))
    except oauth.OAuthError as e:
        return _oauth_error(e)  # vẫn commit: mã bị dùng lại → lần cấp quyền đã bị thu hồi
    return JSONResponse(out, headers=NO_STORE)


@oauth_router.post("/revoke")
async def revoke(request: Request, db: DbSession) -> Response:
    if limited := await _limit(request, "revoke", 60, 600):
        return limited
    form = await _form(request)
    if form.get("token"):
        await oauth.revoke_token(db, form["token"])
    return Response(status_code=200, headers=NO_STORE)


# ---- trang cấp quyền + ứng dụng đã kết nối (bàn làm việc) --------------------------------------------------------

desk = APIRouter(prefix="/api/desk/connector", tags=["connector"])

CAPABILITIES = [
    "Xem «Hôm nay», việc chờ duyệt, đơn hàng và tiền về",
    "Xem săn hàng, bảng chọn, sản phẩm, tồn kho, sổ khách, nội dung và số liệu bài đăng, chi phí AI",
    "Giao việc bằng lệnh như trên bàn làm việc: tạo đề săn hàng, thêm ứng viên bằng link / ảnh, soạn bài nháp, "
    "mở / đóng đợt, kiểm bản sao lưu, đổi mức tự chủ của AI (chỉ chị)",
]
LIMITS = [
    "Việc khách nhìn thấy vẫn vào «Chờ duyệt», chị duyệt mới có hiệu lực",
    "Không đăng bài, hoàn tiền, xoá dữ liệu hay đổi khoá, cài đặt",
    "Làm đúng quyền của tài khoản đang đăng nhập; chị thu hồi được bất cứ lúc nào ở Cài đặt → Tài khoản",
]


class RequestIn(BaseModel):
    req: str = Field(max_length=4000)


class ConsentOut(BaseModel):
    client_name: str
    redirect_host: str
    loopback: bool
    user_name: str
    role: str
    can: list[str]
    limits: list[str]


class RedirectOut(BaseModel):
    redirect_url: str


class GrantOut(BaseModel):
    id: uuid.UUID
    client_name: str
    redirect_host: str | None
    user_id: uuid.UUID
    user_name: str
    created_at: datetime
    last_used_at: datetime | None
    mine: bool


async def _consent_request(db: DbSession, req: str) -> tuple[oauth.AuthRequest, OAuthClient]:
    try:
        ar = oauth.read_request(req)
    except oauth.OAuthError as e:
        raise BadRequest(e.description, code="oauth_request_invalid") from e
    client = await oauth.get_client(db, ar.client_id)
    if client is None or not oauth.redirect_matches(client.redirect_uris, ar.redirect_uri):
        raise BadRequest("Ứng dụng không còn đăng ký, chị kết nối lại trong Claude nhé.", code="oauth_request_invalid")
    return ar, client


@desk.get("/request", response_model=ConsentOut, summary="Trang «Cho Claude truy cập Hàng Chọn?»")
async def consent_info(req: str, user: CurrentUser, db: DbSession) -> ConsentOut:
    ar, client = await _consent_request(db, req)
    return ConsentOut(
        client_name=client.client_name,
        redirect_host=urlsplit(ar.redirect_uri).hostname or "",
        loopback=oauth.is_loopback(ar.redirect_uri),
        user_name=user.name,
        role=user.role.value,
        can=CAPABILITIES,
        limits=LIMITS,
    )


@desk.post("/approve", response_model=RedirectOut, summary="Cho phép: cấp mã cho ứng dụng")
async def consent_approve(body: RequestIn, request: Request, user: CurrentUser, db: DbSession) -> RedirectOut:
    ar, client = await _consent_request(db, body.req)
    grant, url = await oauth.approve(db, ar, user)
    await audit(db, "connector.approved", user=user, entity_type="oauth_grant", entity_id=grant.id,
                summary=f"Cho {client.client_name} truy cập Hàng Chọn", ip=ratelimit.client_ip(request),
                data={"client_id": client.client_id, "redirect_host": urlsplit(ar.redirect_uri).hostname})  # fmt: skip
    return RedirectOut(redirect_url=url)


@desk.post("/deny", response_model=RedirectOut, summary="Từ chối")
async def consent_deny(body: RequestIn, _: CurrentUser, db: DbSession) -> RedirectOut:
    ar, _client = await _consent_request(db, body.req)
    return RedirectOut(redirect_url=oauth.error_redirect(ar.redirect_uri, "access_denied", "Chị đã từ chối.", ar.state))


@desk.get("/grants", response_model=list[GrantOut], summary="Ứng dụng đã kết nối (chị thấy của mọi người)")
async def list_grants(user: CurrentUser, db: DbSession) -> list[GrantOut]:
    q = (
        select(OAuthGrant, OAuthClient, User)
        .join(OAuthClient, OAuthClient.id == OAuthGrant.client_pk)
        .join(User, User.id == OAuthGrant.user_id)
        .where(OAuthGrant.revoked_at.is_(None), OAuthGrant.connected_at.is_not(None))
        .order_by(OAuthGrant.created_at.desc())
    )
    if user.role != UserRole.OWNER:
        q = q.where(OAuthGrant.user_id == user.id)
    rows = (await db.execute(q)).all()
    return [
        GrantOut(
            id=g.id,
            client_name=c.client_name,
            redirect_host=urlsplit(c.redirect_uris[0]).hostname if c.redirect_uris else None,
            user_id=u.id,
            user_name=u.name,
            created_at=g.created_at,
            last_used_at=g.last_used_at,
            mine=u.id == user.id,
        )
        for g, c, u in rows
    ]


@desk.delete("/grants/{grant_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Thu hồi")
async def revoke_grant(grant_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Response:
    grant = await db.get(OAuthGrant, grant_id)
    if grant is None:
        raise NotFound("Không thấy ứng dụng này.")
    if grant.user_id != user.id and user.role != UserRole.OWNER:
        raise Forbidden("Chỉ chị thu hồi được ứng dụng của người khác.")
    await oauth.revoke_grant(db, grant)
    await audit(db, "connector.revoked", user=user, entity_type="oauth_grant", entity_id=grant.id,
                summary="Thu hồi ứng dụng đã kết nối")  # fmt: skip
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- MCP ---------------------------------------------------------------------------------------------------------

mcp_router = APIRouter()
mcp_router.add_route("/api/mcp", MCPEndpoint(), methods=["GET", "POST", "DELETE"], include_in_schema=False)

routers = [well_known, oauth_router, desk, mcp_router]
