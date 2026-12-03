# Trò chuyện với Hàng Chọn trong Claude (MCP)

Hàng Chọn có một **máy chủ MCP** (Model Context Protocol) để chị thêm vào Claude làm *kết nối tuỳ chỉnh* (custom
connector). Sau đó chị hỏi Claude trên web, máy tính hay điện thoại: «hôm nay có gì chờ chị duyệt?», «đơn nào chưa chuyển
khoản?», «thêm món này vào săn hàng: https://…», «gửi trang 1688 chị đang mở sang Hàng Chọn» — Claude đọc bàn làm việc và giao việc thay chị, đúng quyền tài khoản của chị.

| | |
|---|---|
| Địa chỉ kết nối | **`https://hangchon.vn/api/mcp`** (Streamable HTTP, không trạng thái) |
| Đăng nhập | OAuth 2.1: Claude tự đăng ký (RFC 7591), chị đăng nhập bàn làm việc rồi bấm «Cho phép» |
| Thu hồi | *Cài đặt → Tài khoản → Ứng dụng đã kết nối → Thu hồi* (hoặc gỡ kết nối trong Claude, hoặc đổi mật khẩu) |
| Mã nguồn | `api/app/modules/connector/` (`oauth.py`, `server.py`, `tools.py`, `router.py`), trang cấp quyền `web/src/app/desk/ket-noi` |

## Chị thêm kết nối thế nào

1. Mở Claude (claude.ai trên máy tính là dễ nhất) → **Cài đặt** (Settings / Customize) → **Kết nối** (Connectors).
2. Bấm **+ Thêm** → **Thêm kết nối tuỳ chỉnh** (Add custom connector).
3. Tên: `Hàng Chọn`. Địa chỉ máy chủ: `https://hangchon.vn/api/mcp`. Bấm **Tiếp tục** / **Thêm** (phần OAuth để mặc định).
4. Claude mở trang Hàng Chọn: đăng nhập bằng tài khoản bàn làm việc (nếu chưa đăng nhập) → trang «Cho Claude truy cập
   Hàng Chọn?» liệt kê việc được làm và giới hạn → bấm **Cho phép**. Trình duyệt quay về Claude, kết nối hiện «Đã kết nối».
5. Trong một cuộc trò chuyện: bấm **+** (góc dưới bên trái) → **Kết nối** → bật **Hàng Chọn**. Kết nối thêm một lần trên
   claude.ai là dùng được cả trên ứng dụng máy tính và điện thoại (cùng tài khoản Claude).
6. Lần đầu Claude gọi một công cụ, Claude hỏi chị cho phép; công cụ chỉ đọc có thể chọn «Luôn cho phép».

Người phụ giúp cũng kết nối được bằng tài khoản của mình; Claude khi đó chỉ làm được những gì người phụ giúp làm được trên
bàn làm việc (không đổi mức tự chủ, không đóng đợt, không kiểm sao lưu…).

## Công cụ

Mọi kết quả là JSON gọn, có `link` mở thẳng trên bàn làm việc (`https://hangchon.vn/desk/...`). Tiền là số nguyên VND.

**Đọc** (gọi chính API bàn làm việc bằng phiên của người đã cấp quyền — cùng dữ liệu, cùng quyền):

| Công cụ | Xem gì |
|---|---|
| `today_overview` | «Hôm nay»: việc chờ duyệt, việc AI đã làm, số liệu nhanh, chi phí AI |
| `pending_approvals` | Việc chờ duyệt (lọc theo khu) + số việc theo loại; duyệt thì bấm link |
| `autonomy_table` | Bảng mức tự chủ (khoá hành động + mức hiện tại) |
| `list_orders` | Số đơn theo nhóm trạng thái + danh sách đơn (lọc nhóm, tìm mã / tên / SĐT) |
| `money_received` | Tiền về đã khớp đơn trong N ngày, theo cách trả, số khoản chờ xem |
| `list_sourcing_briefs` | Đề săn hàng, số ứng viên / đã chọn |
| `list_candidates` | Ứng viên: giá gốc, giá về tay, đánh giá, điểm AI, điểm chấm, giai đoạn |
| `selection_board` | Bảng chọn: số món mỗi giai đoạn, ngày thử, ghi chú gần nhất, con dấu n/m |
| `sourcing_run_status` | Lượt tìm / đọc link / gửi trang / tìm bằng ảnh chạy tới đâu, ứng viên đã lưu |
| `list_products` | Sản phẩm: giá, trạng thái, đánh giá, tồn kho; `low_stock_only` = món sắp hết |
| `search_customers`, `get_customer` | Tìm khách; sổ khách gọn (tóm tắt, quan tâm, ghi chú, đơn gần nhất, nhắc mua lại) |
| `content_board` | Nội dung từng món / đợt trên từng kênh + số liệu bài |
| `post_metrics` | Số liệu bài đã đăng N ngày (tiếp cận, tương tác, đơn, doanh thu) |

**Giao việc** (an toàn):

| Công cụ | Làm gì |
|---|---|
| `cmd_<lệnh>` | Mỗi lệnh bằng lời đã đăng ký (`control.intent`) thành một công cụ, tự thêm khi có lệnh mới. Hiện có: `cmd_control_pending_summary`, `cmd_control_ai_cost` (chi phí AI tháng này so với trần), `cmd_control_set_autonomy` (**đổi mức tự chủ của AI**, chỉ chị), `cmd_sourcing_new_brief` (`platforms` tuỳ chọn, vd `["1688"]` — chỉ tìm trên các sàn đó), `cmd_content_compose_for_product` (soạn nháp, bài vẫn chờ duyệt), `cmd_catalog_open_drop` (vào Chờ duyệt), `cmd_catalog_close_drop` (theo mức tự chủ, chỉ chị), `cmd_crm_find_customer`, `cmd_orders_summary`, `cmd_finance_verify_backup` (chỉ chị, chỉ kiểm) |
| `add_candidate_by_link` | Thêm ứng viên từ link trang sản phẩm (đường «Dán link»: máy chủ đọc trang — sàn bắt captcha thì lỗi, dùng `send_to_hangchon`) |
| `clip_match` | (đọc) Link này đã là ứng viên chưa — so theo sàn + mã món (offer 1688, id Taobao, ASIN, mã Rakuten): tên, đề, giai đoạn, điểm, link |
| `send_to_hangchon` | «Gửi sang Hàng Chọn» qua chat: Claude gửi dữ liệu trang nó đang có (chị dán, Claude đọc link / tab Chrome của chị) — cùng đường `POST /api/desk/sourcing/clip` với nút trên thanh dấu trang, máy chủ không đọc trang. `mode`: `update` (món đã có: số mới thắng, giữ tên tiếng Việt, điểm, giai đoạn, đề) · `brief` + `brief_id` · `standalone`; bỏ trống thì có sẵn → cập nhật, chưa có → báo Claude hỏi chị. Trả trường đã điền / còn thiếu, ảnh nhận / bị bỏ (kèm lý do), link ứng viên |
| `find_by_image` | Tìm bằng ảnh từ **link ảnh https** (đường «Tìm bằng ảnh»). Ảnh chị dán thẳng vào khung chat Claude không chuyển sang được; cần link ảnh |

Không có công cụ đăng bài, trả lời khách, hoàn tiền, duyệt, xoá, đổi khoá hay cài đặt (trừ mức tự chủ, vốn là lệnh bằng lời
của chị). Lệnh trả `status=pending` nghĩa là việc đã vào «Chờ duyệt», chưa có hiệu lực.

## Mô hình an toàn

- **OAuth 2.1** (đặc tả MCP authorization 2025-11-25 + yêu cầu của Claude): siêu dữ liệu tài nguyên (RFC 9728) ở
  `/.well-known/oauth-protected-resource` và `/.well-known/oauth-protected-resource/api/mcp`, siêu dữ liệu máy chủ cấp
  quyền (RFC 8414) ở `/.well-known/oauth-authorization-server` (issuer = `WEB_BASE_URL`); `/api/mcp` không có khoá → `401`
  + `WWW-Authenticate: Bearer resource_metadata="…"`. Đường `/.well-known/*` do web (Next.js rewrites) chuyển sang API —
  **không cần sửa Cloudflare Tunnel**.
- **Đăng ký động** chỉ nhận redirect URI `https://claude.ai/api/mcp/auth_callback`, `https://claude.com/api/mcp/auth_callback`
  và loopback `http://localhost|127.0.0.1|[::1]:<cổng bất kỳ>/…` (Claude Code). Client công khai, **PKCE S256 bắt buộc**,
  mã một lần 5 phút (dùng lại mã → thu hồi cả lần cấp quyền), trả `iss` (RFC 9207). Không hỗ trợ Client ID Metadata
  Document — Claude tự rơi về đăng ký động.
- **Khoá**: access token 1 giờ, refresh token 30 ngày, xoay mỗi lần làm mới (khoá cũ hết hiệu lực ngay). CSDL chỉ giữ
  SHA-256 (`oauth_tokens.token_hash`). Lần cấp quyền gắn **dấu mật khẩu**: đổi mật khẩu / tài khoản bị khoá → mọi khoá MCP
  hết hiệu lực như phiên bàn làm việc. Thu hồi (RFC 7009 hoặc nút Thu hồi) = mọi khoá của lần cấp quyền.
- **Quyền**: công cụ đọc gọi `/api/desk/**` trong tiến trình bằng phiên 5 phút của chính người cấp quyền → `CurrentUser` /
  `OwnerUser` của bàn làm việc chặn đúng như khi bấm tay. Lệnh chạy qua sổ `INTENTS` (lệnh tự kiểm quyền chị, việc khách
  nhìn thấy đi qua `control.propose`).
- **Lưu vết**: mỗi lần gọi công cụ một dòng `audit_log` `mcp.tool_call` (`data.source = "mcp"`, ứng dụng, tham số rút gọn,
  thành công / lỗi); thêm `connector.client_registered`, `connector.approved`, `connector.revoked`.
- **Giới hạn tần suất**: `/api/mcp` 120 lần gọi / phút mỗi lần cấp quyền, 60 / phút mỗi IP khi chưa có khoá; đăng ký 20 /
  giờ, authorize / token / revoke 60 / 10 phút mỗi IP.
- **Dữ liệu cá nhân**: Claude đọc được tên, số điện thoại khách trong sổ khách như chị xem trên bàn làm việc; nội dung cuộc
  trò chuyện nằm ở tài khoản Claude của chị (theo chính sách của Anthropic).

## Kỹ thuật

- SDK chính thức `mcp` 2.x, `Server` cấp thấp + `streamable_http_app(stateless_http=True, json_response=True)`: chạy được
  nhiều tiến trình uvicorn, khởi động lại không mất phiên; phục vụ cả client 2025-xx (initialize) lẫn 2026-07-28.
  Bộ quản lý phiên chạy trong lifespan của app (`router.py` khai `lifespan`, `app/main.py` tự vào).
- Bảo vệ DNS rebinding của SDK tắt (đứng sau Traefik / Cloudflare, mọi yêu cầu cần Bearer token).
- Bảng: `oauth_clients`, `oauth_grants`, `oauth_tokens` (migration `0007_connector_oauth`).
- Test: `api/tests/connector/test_connector.py` (luồng OAuth trọn, 401, siêu dữ liệu, mọi công cụ đọc trên dữ liệu mẫu,
  lệnh vào Chờ duyệt, giới hạn người phụ giúp, thu hồi); `web/e2e/connector.spec.ts` (trang cấp quyền + Ứng dụng đã kết nối).
- Thử nhanh bằng client: `npx @modelcontextprotocol/inspector` (Streamable HTTP, URL ở trên) hoặc `from mcp import Client`.
