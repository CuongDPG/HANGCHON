"""connector — kết nối ứng dụng ngoài (Claude) qua MCP + OAuth 2.1: ứng dụng đã đăng ký, quyền chị cấp, mã/khoá.

Khoá (mã cấp quyền, access token, refresh token) chỉ lưu bản băm SHA-256; khoá thật chỉ trả một lần cho ứng dụng."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, CreatedAt, Timestamps, UUIDPk, enum_col, json_list, json_obj
from app.core.enums import StrEnum


class OAuthTokenKind(StrEnum):
    CODE = "code"  # mã cấp quyền (authorization code), dùng một lần, sống vài phút
    ACCESS = "access"
    REFRESH = "refresh"


class OAuthClient(UUIDPk, CreatedAt, Base):
    """Ứng dụng tự đăng ký (RFC 7591). Chỉ client công khai (không khoá bí mật, bắt buộc PKCE)."""

    __tablename__ = "oauth_clients"

    client_id: Mapped[str] = mapped_column(String(64), unique=True)
    client_name: Mapped[str] = mapped_column(String(200))
    redirect_uris: Mapped[list[Any]] = json_list()
    meta: Mapped[dict[str, Any]] = json_obj(comment="Siêu dữ liệu client gửi lúc đăng ký (đã lọc)")


class OAuthGrant(UUIDPk, Timestamps, Base):
    """Một lần chị (hoặc người phụ giúp) bấm «Cho phép»: ứng dụng nào, hành động thay ai. Thu hồi = mọi khoá hết hạn."""

    __tablename__ = "oauth_grants"

    client_pk: Mapped[uuid.UUID] = mapped_column(ForeignKey("oauth_clients.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    scope: Mapped[str] = mapped_column(String(200))
    password_stamp: Mapped[str] = mapped_column(String(32), comment="Dấu mật khẩu lúc cấp: đổi mật khẩu = hết quyền")
    connected_at: Mapped[datetime | None] = mapped_column(comment="Lúc ứng dụng đổi mã lấy khoá lần đầu")
    last_used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]


class OAuthToken(UUIDPk, CreatedAt, Base):
    __tablename__ = "oauth_tokens"

    grant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("oauth_grants.id", ondelete="CASCADE"), index=True)
    kind: Mapped[OAuthTokenKind] = mapped_column(enum_col(OAuthTokenKind, length=20))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None] = mapped_column(comment="Mã đã đổi / refresh token đã xoay")
    revoked_at: Mapped[datetime | None]
    data: Mapped[dict[str, Any]] = json_obj(comment='Mã cấp quyền: {"redirect_uri","code_challenge","client_id"}')
