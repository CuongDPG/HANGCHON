import { createHash, randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";

/**
 * Kết nối Claude (MCP + OAuth, docs/mcp.md) qua web thật: siêu dữ liệu ở /.well-known (web chuyển tiếp sang API),
 * ứng dụng tự đăng ký → /api/oauth/authorize → đăng nhập → trang «Cho … truy cập Hàng Chọn?» → Cho phép → về ứng dụng kèm
 * mã → đổi lấy khoá → gọi /api/mcp; Cài đặt → Tài khoản hiện «Ứng dụng đã kết nối», Thu hồi thì khoá hết hiệu lực.
 */
test.skip(!process.env.E2E_API, "Cần API + dữ liệu mẫu (E2E_API=1, xem scripts/e2e.sh)");

const OWNER = { email: process.env.E2E_OWNER_EMAIL ?? "chi@hangchon.local", password: process.env.E2E_OWNER_PASSWORD ?? "doimatkhau" };
const CALLBACK = "http://127.0.0.1:9/callback"; // loopback như Claude Code; trình duyệt bị chặn lại bằng route

const b64url = (b: Buffer) => b.toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

test("cho Claude kết nối, gọi MCP, rồi thu hồi ở Cài đặt → Tài khoản", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Một lượt là đủ");
  test.setTimeout(90_000);
  const origin = new URL(info.project.use.baseURL ?? process.env.E2E_BASE_URL!).origin;

  const as = await (await page.request.get("/.well-known/oauth-authorization-server")).json();
  expect(as).toMatchObject({ issuer: origin, code_challenge_methods_supported: ["S256"] });
  const prm = await (await page.request.get("/.well-known/oauth-protected-resource/api/mcp")).json();
  expect(prm).toMatchObject({ resource: `${origin}/api/mcp`, authorization_servers: [origin] });
  const unauth = await page.request.post("/api/mcp", { data: { jsonrpc: "2.0", id: 1, method: "tools/list" } });
  expect(unauth.status()).toBe(401);
  expect(unauth.headers()["www-authenticate"]).toContain("resource_metadata=");

  const name = `Claude thử ${Date.now()}`;
  const reg = await (await page.request.post("/api/oauth/register", { data: { client_name: name, redirect_uris: [CALLBACK] } })).json();
  const verifier = b64url(randomBytes(48));
  const challenge = b64url(createHash("sha256").update(verifier).digest());
  const authUrl = `/api/oauth/authorize?${new URLSearchParams({
    response_type: "code", client_id: reg.client_id, redirect_uri: CALLBACK, code_challenge: challenge,
    code_challenge_method: "S256", state: "e2e", scope: "hangchon offline_access",
  })}`;

  let back = "";
  await page.route("http://127.0.0.1:9/**", (r) => {
    back = r.request().url();
    return r.fulfill({ contentType: "text/html", body: "<p>ok</p>" });
  });

  // chưa đăng nhập → trang cấp quyền mời đăng nhập, đăng nhập xong quay lại đúng yêu cầu
  await page.goto(authUrl);
  await expect(page).toHaveURL(/\/desk\/ket-noi\?req=/);
  await page.getByRole("link", { name: "Đăng nhập" }).click();
  await page.getByLabel("Email").fill(OWNER.email);
  await page.getByLabel("Mật khẩu").fill(OWNER.password);
  await page.getByRole("button", { name: "Đăng nhập" }).click();
  await expect(page.getByRole("heading", { name: `Cho ${name} truy cập Hàng Chọn?` })).toBeVisible();
  await expect(page.getByText(/chạy trên máy tính \(127\.0\.0\.1\)/)).toBeVisible();
  await page.getByRole("button", { name: "Cho phép" }).click();
  await expect.poll(() => back).toContain("code=");
  const q = new URL(back).searchParams;
  expect(q.get("state")).toBe("e2e");
  expect(q.get("iss")).toBe(origin);

  const tok = await (
    await page.request.post("/api/oauth/token", {
      form: { grant_type: "authorization_code", code: q.get("code")!, redirect_uri: CALLBACK, client_id: reg.client_id, code_verifier: verifier },
    })
  ).json();
  expect(tok.access_token).toBeTruthy();
  const mcp = (token: string) =>
    page.request.post("/api/mcp", {
      headers: { Authorization: `Bearer ${token}`, Accept: "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18" },
      data: { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "today_overview", arguments: {} } },
    });
  const ok = await mcp(tok.access_token);
  expect(ok.status()).toBe(200);
  expect(JSON.parse((await ok.json()).result.content[0].text).link).toBe(`${origin}/desk`);

  // ---- Cài đặt → Tài khoản: thấy ứng dụng, thu hồi --------------------------------------------------------------
  await page.goto("/desk/cai-dat/tai-khoan");
  const section = page.getByRole("region", { name: "Ứng dụng đã kết nối" });
  await expect(section.getByText(name)).toBeVisible();
  await section.getByRole("listitem", { name }).getByRole("button", { name: "Thu hồi" }).click();
  await page.getByRole("alertdialog").or(page.getByRole("dialog")).getByRole("button", { name: "Thu hồi" }).click();
  await expect(section.getByText(name)).toHaveCount(0);
  expect((await mcp(tok.access_token)).status()).toBe(401);
});
