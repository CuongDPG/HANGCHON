"""Máy chủ cấp quyền OAuth 2.1 tối giản cho kết nối MCP (Claude «custom connector").

- Siêu dữ liệu: RFC 9728 (tài nguyên được bảo vệ) + RFC 8414 (máy chủ cấp quyền), issuer = WEB_BASE_URL.
- Đăng ký động RFC 7591: client công khai, chỉ nhận redirect URI trong danh sách cho phép.
- Authorization code + PKCE S256 bắt buộc; mã một lần, 5 phút; trả `iss` theo RFC 9207.
- Access token 1 giờ, refresh token 30 ngày, xoay mỗi lần dùng; thu hồi RFC 7009 = thu hồi cả lần cấp quyền.
- Mọi khoá là chuỗi ngẫu nhiên, CSDL chỉ giữ SHA-256.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit

import jwt
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import JWT_ALG, password_stamp
from app.core.timeutil import now_utc
from app.modules.connector.models import OAuthClient, OAuthGrant, OAuthToken, OAuthTokenKind
from app.modules.control.models import User

SCOPE = "hangchon"
CODE_TTL = timedelta(minutes=5)
ACCESS_TTL = timedelta(hours=1)
REFRESH_TTL = timedelta(days=30)
REQUEST_TTL = timedelta(minutes=15)  # từ lúc Claude mở trang cấp quyền tới lúc chị bấm «Cho phép»
REQUEST_AUD = "hc-oauth-request"

# Redirect URI nhận đúng nguyên văn: ứng dụng Claude (web, máy tính, điện thoại, Cowork).
ALLOWED_REDIRECTS = ("https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback")
# Claude Code (và client chạy trên máy) dùng loopback cổng ngẫu nhiên (RFC 8252): so khớp bỏ qua cổng.
LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")


class OAuthError(Exception):
    """Lỗi theo RFC 6749 §5.2 (`error` + `error_description`)."""

    def __init__(self, error: str, description: str, status: int = 400) -> None:
        self.error, self.description, self.status = error, description, status
        super().__init__(description)

    def body(self) -> dict[str, str]:
        return {"error": self.error, "error_description": self.description}


# ---- địa chỉ -----------------------------------------------------------------------------------------------------


def issuer() -> str:
    return settings.web_base_url.rstrip("/")


def resource_url() -> str:
    """Địa chỉ MCP chị dán vào Claude, đồng thời là `resource` (RFC 8707) khoá được cấp cho."""
    return f"{issuer()}/api/mcp"


def resource_metadata_url() -> str:
    return f"{issuer()}/.well-known/oauth-protected-resource/api/mcp"


def protected_resource_metadata() -> dict[str, Any]:
    return {
        "resource": resource_url(),
        "authorization_servers": [issuer()],
        "scopes_supported": [SCOPE],
        "bearer_methods_supported": ["header"],
        "resource_name": settings.app_name,
        "resource_documentation": f"{issuer()}/desk",
    }


def authorization_server_metadata() -> dict[str, Any]:
    base = issuer()
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/api/oauth/authorize",
        "token_endpoint": f"{base}/api/oauth/token",
        "registration_endpoint": f"{base}/api/oauth/register",
        "revocation_endpoint": f"{base}/api/oauth/revoke",
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "revocation_endpoint_auth_methods_supported": ["none"],
        # offline_access: Claude thêm vào để xin refresh token (ở đây luôn có refresh token)
        "scopes_supported": [SCOPE, "offline_access"],
        "authorization_response_iss_parameter_supported": True,
    }


# ---- redirect URI ------------------------------------------------------------------------------------------------


def _loopback(uri: str) -> tuple[str, str] | None:
    """(host, đường dẫn) nếu là loopback http hợp lệ, không thì None."""
    try:
        u = urlsplit(uri)
        _ = u.port  # cổng lạ → ValueError
    except ValueError:
        return None
    host = u.hostname or ""
    if u.scheme != "http" or host not in LOOPBACK_HOSTS or u.username or u.fragment:
        return None
    return host, u.path or "/"


def redirect_allowed(uri: str) -> bool:
    return uri in ALLOWED_REDIRECTS or _loopback(uri) is not None


def redirect_matches(registered: list[str], uri: str) -> bool:
    """Khớp nguyên văn; loopback so host + đường dẫn + query, bỏ qua cổng (RFC 8252 §7.3)."""
    if uri in registered:
        return True
    lb = _loopback(uri)
    if lb is None:
        return False
    query = urlsplit(uri).query
    return any(_loopback(r) == lb and urlsplit(r).query == query for r in registered)


def is_loopback(uri: str) -> bool:
    return _loopback(uri) is not None


# ---- băm, sinh khoá ----------------------------------------------------------------------------------------------


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _new_token(prefix: str) -> str:
    return f"{prefix}_{secrets.token_urlsafe(32)}"


def pkce_ok(verifier: str, challenge: str) -> bool:
    if not 43 <= len(verifier) <= 128:
        return False
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return hmac.compare_digest(digest, challenge)


# ---- đăng ký client (RFC 7591) -----------------------------------------------------------------------------------


async def register_client(db: AsyncSession, body: dict[str, Any]) -> OAuthClient:
    uris = body.get("redirect_uris")
    if not isinstance(uris, list) or not uris or len(uris) > 5 or not all(isinstance(u, str) for u in uris):
        raise OAuthError("invalid_redirect_uri", "Cần 1–5 redirect_uris.")
    bad = [u for u in uris if not redirect_allowed(u)]
    if bad:
        raise OAuthError("invalid_redirect_uri", f"Redirect URI không được phép: {bad[0][:200]}")
    grants = body.get("grant_types") or ["authorization_code", "refresh_token"]
    if not isinstance(grants, list) or "authorization_code" not in grants:
        raise OAuthError("invalid_client_metadata", "Chỉ hỗ trợ grant authorization_code (+ refresh_token).")
    responses = body.get("response_types") or ["code"]
    if responses != ["code"]:
        raise OAuthError("invalid_client_metadata", "Chỉ hỗ trợ response_type code.")
    name = str(body.get("client_name") or "Ứng dụng chưa đặt tên").strip()[:200]
    meta = {k: str(body[k])[:500] for k in ("client_uri", "logo_uri", "software_id", "software_version") if body.get(k)}
    client = OAuthClient(client_id=f"hc-{uuid.uuid4().hex}", client_name=name, redirect_uris=list(uris), meta=meta)
    db.add(client)
    await db.flush()
    return client


def client_info(client: OAuthClient) -> dict[str, Any]:
    return {
        "client_id": client.client_id,
        "client_id_issued_at": int(client.created_at.timestamp()),
        "client_name": client.client_name,
        "redirect_uris": client.redirect_uris,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        "scope": SCOPE,
        **client.meta,
    }


async def get_client(db: AsyncSession, client_id: str | None) -> OAuthClient | None:
    if not client_id:
        return None
    return (await db.execute(select(OAuthClient).where(OAuthClient.client_id == client_id))).scalar_one_or_none()


# ---- trang cấp quyền ---------------------------------------------------------------------------------------------


@dataclass
class AuthRequest:
    client_id: str
    redirect_uri: str
    code_challenge: str
    state: str | None
    scope: str


def _norm_resource(v: str) -> str:
    return v.rstrip("/")


async def validate_authorize(db: AsyncSession, q: dict[str, str]) -> tuple[OAuthClient | None, AuthRequest | str]:
    """Kiểm tham số /authorize. Trả (client, AuthRequest) nếu hợp lệ; (client, URL chuyển về kèm lỗi) nếu lỗi gửi
    được về ứng dụng; raise OAuthError nếu client / redirect URI sai (không được chuyển hướng tới URI lạ)."""
    client = await get_client(db, q.get("client_id"))
    if client is None:
        raise OAuthError("invalid_client", "Ứng dụng chưa đăng ký với Hàng Chọn.")
    redirect_uri = q.get("redirect_uri") or (client.redirect_uris[0] if len(client.redirect_uris) == 1 else "")
    if not redirect_uri or not redirect_matches(client.redirect_uris, redirect_uri):
        raise OAuthError("invalid_request", "redirect_uri không khớp với lúc ứng dụng đăng ký.")
    state = q.get("state")

    def fail(error: str, desc: str) -> tuple[OAuthClient, str]:
        return client, error_redirect(redirect_uri, error, desc, state)

    if q.get("response_type") != "code":
        return fail("unsupported_response_type", "Chỉ hỗ trợ response_type=code.")
    challenge = q.get("code_challenge") or ""
    if q.get("code_challenge_method") != "S256" or not 43 <= len(challenge) <= 128:
        return fail("invalid_request", "Cần PKCE với code_challenge_method=S256.")
    resource = q.get("resource")
    if resource and _norm_resource(resource) != _norm_resource(resource_url()):
        return fail("invalid_target", "resource không phải máy chủ MCP của Hàng Chọn.")
    return client, AuthRequest(client.client_id, redirect_uri, challenge, state, SCOPE)


def sign_request(req: AuthRequest) -> str:
    now = now_utc()
    payload = {
        "aud": REQUEST_AUD,
        "cid": req.client_id,
        "ru": req.redirect_uri,
        "cc": req.code_challenge,
        "st": req.state,
        "sc": req.scope,
        "iat": int(now.timestamp()),
        "exp": int((now + REQUEST_TTL).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALG)


def read_request(token: str) -> AuthRequest:
    try:
        p = jwt.decode(token, settings.jwt_secret, algorithms=[JWT_ALG], audience=REQUEST_AUD)
    except jwt.ExpiredSignatureError as e:
        raise OAuthError("invalid_request", "Yêu cầu kết nối đã hết hạn, chị bấm kết nối lại trong Claude nhé.") from e
    except jwt.PyJWTError as e:
        raise OAuthError("invalid_request", "Yêu cầu kết nối không hợp lệ.") from e
    return AuthRequest(p["cid"], p["ru"], p["cc"], p.get("st"), p.get("sc") or SCOPE)


def _with_query(uri: str, params: dict[str, str | None]) -> str:
    clean = {k: v for k, v in params.items() if v is not None}
    return f"{uri}{'&' if urlsplit(uri).query else '?'}{urlencode(clean)}"


def error_redirect(redirect_uri: str, error: str, desc: str, state: str | None) -> str:
    return _with_query(redirect_uri, {"error": error, "error_description": desc, "state": state, "iss": issuer()})


async def approve(db: AsyncSession, req: AuthRequest, user: User) -> tuple[OAuthGrant, str]:
    """Chị bấm «Cho phép»: tạo lần cấp quyền + mã một lần; trả URL chuyển về ứng dụng."""
    client = await get_client(db, req.client_id)
    if client is None:
        raise OAuthError("invalid_client", "Ứng dụng không còn đăng ký.")
    grant = OAuthGrant(
        client_pk=client.id, user_id=user.id, scope=req.scope, password_stamp=password_stamp(user.password_hash)
    )
    db.add(grant)
    await db.flush()
    code = _new_token("hcc")
    db.add(
        OAuthToken(
            grant_id=grant.id,
            kind=OAuthTokenKind.CODE,
            token_hash=_hash(code),
            expires_at=now_utc() + CODE_TTL,
            data={
                "redirect_uri": req.redirect_uri,
                "code_challenge": req.code_challenge,
                "client_id": client.client_id,
            },
        )
    )
    await db.flush()
    return grant, _with_query(req.redirect_uri, {"code": code, "state": req.state, "iss": issuer()})


# ---- token endpoint ----------------------------------------------------------------------------------------------


async def _issue(db: AsyncSession, grant: OAuthGrant) -> dict[str, Any]:
    access, refresh = _new_token("hca"), _new_token("hcr")
    now = now_utc()
    db.add_all(
        [
            OAuthToken(grant_id=grant.id, kind=OAuthTokenKind.ACCESS, token_hash=_hash(access), expires_at=now + ACCESS_TTL),
            OAuthToken(grant_id=grant.id, kind=OAuthTokenKind.REFRESH, token_hash=_hash(refresh), expires_at=now + REFRESH_TTL),
        ]
    )  # fmt: skip
    grant.last_used_at = now
    await db.flush()
    return {
        "access_token": access,
        "token_type": "Bearer",
        "expires_in": int(ACCESS_TTL.total_seconds()),
        "refresh_token": refresh,
        "scope": grant.scope,
    }


async def _token_row(db: AsyncSession, token: str, kind: OAuthTokenKind) -> OAuthToken | None:
    return (
        await db.execute(select(OAuthToken).where(OAuthToken.token_hash == _hash(token), OAuthToken.kind == kind))
    ).scalar_one_or_none()


async def revoke_grant(db: AsyncSession, grant: OAuthGrant) -> None:
    now = now_utc()
    if grant.revoked_at is None:
        grant.revoked_at = now
    await db.execute(
        update(OAuthToken)
        .where(OAuthToken.grant_id == grant.id, OAuthToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await db.flush()


async def _live_grant(db: AsyncSession, grant_id: uuid.UUID) -> tuple[OAuthGrant, User]:
    grant = await db.get(OAuthGrant, grant_id)
    if grant is None or grant.revoked_at is not None:
        raise OAuthError("invalid_grant", "Quyền đã bị thu hồi.")
    user = await db.get(User, grant.user_id)
    if (
        user is None
        or not user.is_active
        or not hmac.compare_digest(grant.password_stamp, password_stamp(user.password_hash))
    ):
        raise OAuthError("invalid_grant", "Tài khoản đã khoá hoặc đổi mật khẩu, chị kết nối lại nhé.")
    return grant, user


async def exchange(db: AsyncSession, form: dict[str, str]) -> dict[str, Any]:
    """Client công khai: `client_id` trong form (hoặc Basic auth); thiếu thì lấy theo mã / refresh token."""
    grant_type = form.get("grant_type")
    client_id = form.get("client_id")
    if client_id and await get_client(db, client_id) is None:
        raise OAuthError("invalid_client", "Ứng dụng chưa đăng ký.", status=401)
    if grant_type == "authorization_code":
        row = await _token_row(db, form.get("code") or "", OAuthTokenKind.CODE)
        if row is None or (client_id and row.data.get("client_id") != client_id):
            raise OAuthError("invalid_grant", "Mã cấp quyền không đúng.")
        if row.used_at is not None or row.revoked_at is not None:
            # mã bị dùng lại: có thể đã lộ → thu hồi luôn lần cấp quyền (RFC 6749 §4.1.2)
            grant = await db.get(OAuthGrant, row.grant_id)
            if grant is not None:
                await revoke_grant(db, grant)
            raise OAuthError("invalid_grant", "Mã cấp quyền đã dùng rồi.")
        if row.expires_at <= now_utc():
            raise OAuthError("invalid_grant", "Mã cấp quyền đã hết hạn.")
        if form.get("redirect_uri") and form["redirect_uri"] != row.data.get("redirect_uri"):
            raise OAuthError("invalid_grant", "redirect_uri không khớp.")
        if not pkce_ok(form.get("code_verifier") or "", row.data.get("code_challenge") or ""):
            raise OAuthError("invalid_grant", "code_verifier không khớp (PKCE).")
        resource = form.get("resource")
        if resource and _norm_resource(resource) != _norm_resource(resource_url()):
            raise OAuthError("invalid_target", "resource không phải máy chủ MCP của Hàng Chọn.")
        row.used_at = now_utc()
        grant, _ = await _live_grant(db, row.grant_id)
        grant.connected_at = grant.connected_at or now_utc()
        return await _issue(db, grant)
    if grant_type == "refresh_token":
        row = await _token_row(db, form.get("refresh_token") or "", OAuthTokenKind.REFRESH)
        if row is None or row.revoked_at is not None or row.used_at is not None or row.expires_at <= now_utc():
            raise OAuthError("invalid_grant", "Refresh token không còn hiệu lực.")
        grant, _ = await _live_grant(db, row.grant_id)
        client = await db.get(OAuthClient, grant.client_pk)
        if client is None or (client_id and client.client_id != client_id):
            raise OAuthError("invalid_grant", "Refresh token không thuộc ứng dụng này.")
        row.used_at = now_utc()  # xoay: refresh token cũ hết hiệu lực, trả cái mới cùng lượt
        return await _issue(db, grant)
    raise OAuthError("unsupported_grant_type", "Chỉ hỗ trợ authorization_code và refresh_token.")


async def revoke_token(db: AsyncSession, token: str) -> None:
    """RFC 7009: thu hồi access hoặc refresh token → thu hồi cả lần cấp quyền. Token lạ: im lặng (vẫn 200)."""
    h = _hash(token)
    row = (
        await db.execute(
            select(OAuthToken).where(
                OAuthToken.token_hash == h, OAuthToken.kind.in_((OAuthTokenKind.ACCESS, OAuthTokenKind.REFRESH))
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return
    grant = await db.get(OAuthGrant, row.grant_id)
    if grant is not None:
        await revoke_grant(db, grant)


# ---- xác minh access token (MCP) ---------------------------------------------------------------------------------


@dataclass
class Caller:
    user_id: uuid.UUID
    grant_id: uuid.UUID
    client_name: str


LAST_USED_EVERY = timedelta(minutes=5)


async def verify_access(db: AsyncSession, token: str) -> Caller | None:
    row = await _token_row(db, token, OAuthTokenKind.ACCESS)
    now = now_utc()
    if row is None or row.revoked_at is not None or row.expires_at <= now:
        return None
    try:
        grant, user = await _live_grant(db, row.grant_id)
    except OAuthError:
        return None
    client = await db.get(OAuthClient, grant.client_pk)
    if grant.last_used_at is None or now - grant.last_used_at > LAST_USED_EVERY:
        grant.last_used_at = now
        await db.commit()
    return Caller(user_id=user.id, grant_id=grant.id, client_name=client.client_name if client else "?")
