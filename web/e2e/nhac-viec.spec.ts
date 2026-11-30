import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

/**
 * Nhắc việc (30/11): «Hôm nay» chỉ còn các ô số liệu, mỗi ô mở nơi chứa dữ liệu và mang dấu việc mới từ lần chị mở nơi đó
 * (mốc lưu ở máy chủ theo từng người); tab «AI đã làm» sau «Chờ duyệt». Bài dấu «mới» dùng một người phụ giúp mới tạo
 * để mốc «đã xem» không bị các bài khác (cùng tài khoản chị, chạy song song) đặt lại.
 */
test.skip(!process.env.E2E_API, "Cần API + dữ liệu mẫu (E2E_API=1, xem scripts/e2e.sh)");

const OWNER = { email: process.env.E2E_OWNER_EMAIL ?? "chi@hangchon.local", password: process.env.E2E_OWNER_PASSWORD ?? "doimatkhau" };
type Today = { stats: { key: string; new: number | null; href: string | null }[] };
const main = (page: Page) => page.getByRole("main");
const tile = (page: Page) => main(page).getByRole("region", { name: "Số liệu" }).getByRole("link", { name: /Việc chờ chị/ });

async function pendingNew(page: Page): Promise<number> {
  const t = (await (await page.request.get("/api/desk/control/today")).json()) as Today;
  return t.stats.find((s) => s.key === "control.pending")?.new ?? -1;
}

test("ô «Việc chờ chị» hiện số việc mới; mở Chờ duyệt thì hết dấu mới", async ({ page }, info) => {
  test.skip(info.project.name !== "mobile", "tạo tài khoản nên chạy một lần");
  expect((await page.request.post("/api/desk/auth/login", { data: OWNER })).ok()).toBe(true);
  const email = `phu-moi-${Date.now()}@hangchon.local`;
  const password = "matkhau-phu-e2e-123";
  expect((await page.request.post("/api/desk/users", { data: { email, name: "Phụ xem e2e", password, role: "helper" } })).status()).toBe(201);
  await page.context().clearCookies();
  expect((await page.request.post("/api/desk/auth/login", { data: { email, password } })).ok()).toBe(true);

  // chưa mở Chờ duyệt bao giờ → việc chờ tạo hôm nay (dữ liệu mẫu) đều là «mới»
  const before = await pendingNew(page);
  expect(before).toBeGreaterThan(0);
  await page.goto("/desk");
  await expect(page.getByRole("heading", { level: 1, name: "Hôm nay" })).toBeVisible();
  await expect(tile(page)).toHaveAttribute("href", "/desk/duyet");
  await expect(tile(page).locator("[data-fresh]")).toBeVisible();

  const marked = page.waitForResponse((r) => r.url().endsWith("/api/desk/control/seen/approvals") && r.status() === 204);
  await tile(page).click();
  await expect(page.getByRole("heading", { level: 1, name: "Chờ duyệt" })).toBeVisible();
  await marked;

  // quay lại «Hôm nay»: ô hết dấu (hoặc chỉ còn việc vừa tới sau lúc mở — bài khác chạy song song)
  await page.getByRole("link", { name: "Hôm nay" }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: "Hôm nay" })).toBeVisible();
  const after = await pendingNew(page);
  expect(after).toBeLessThan(before);
  if (after === 0) await expect(tile(page).locator("[data-fresh]")).toHaveCount(0);
  else await expect(tile(page).locator("[data-fresh]")).toContainText(String(after));
});

const shot = async (page: Page, name: string, project: string) => {
  if (process.env.E2E_SHOTS) await page.screenshot({ path: path.join("test-results", "shots", "nhac-viec", `v2-${name}-${project}.png`), fullPage: true });
};

test("Hôm nay chỉ còn số liệu; tab «AI đã làm» có việc AI làm và link «Xem tất cả»", async ({ page }, info) => {
  expect((await page.request.post("/api/desk/auth/login", { data: OWNER })).ok()).toBe(true);
  await page.goto("/desk");
  await expect(page.getByRole("heading", { level: 1, name: "Hôm nay" })).toBeVisible();
  await expect(main(page).getByRole("region", { name: "Số liệu" }).getByRole("link").first()).toBeVisible();
  // nhóm theo đường đi công việc, «Cần chị» đầu tiên; danh sách việc chờ / khối AI không còn ở đây
  await expect(main(page).getByRole("heading", { level: 2 }).first()).toHaveText(/Cần chị/i);
  await expect(main(page).getByRole("heading", { name: /việc chờ chị/i })).toHaveCount(0);
  // ô bằng 0 và không có gì mới gom vào dòng «Đang trống» (mỗi tên là link), không thành ô
  const t = (await (await page.request.get("/api/desk/control/today")).json()) as {
    stats: { label: string; value: number | string; new: number | null; group: string }[];
  };
  const emptyOne = t.stats.find((s) => s.value === 0 && !s.new && s.group !== "need");
  if (emptyOne) {
    const line = main(page).getByText(/^Đang trống:/);
    await expect(line.getByRole("link", { name: emptyOne.label, exact: true })).toBeVisible();
  }
  const sections = main(page).getByRole("navigation", { name: "Mục trong khu" });
  await expect(sections.getByRole("link", { name: "AI đã làm" })).toHaveAttribute("href", "/desk/ai-da-lam");
  await shot(page, "hom-nay", info.project.name);
  // ô «Việc AI đã làm hôm nay» trỏ về tab mới
  await expect(main(page).getByRole("link", { name: /Việc AI đã làm hôm nay/ })).toHaveAttribute("href", "/desk/ai-da-lam");

  await sections.getByRole("link", { name: "AI đã làm" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "AI đã làm" })).toBeVisible();
  await expect(main(page).getByText(/AI đã tự làm hôm nay · \d+ việc/)).toBeVisible();
  await expect(main(page).getByRole("link", { name: "Xem tất cả →" })).toHaveAttribute("href", "/desk/tro-giup-ai/nhat-ky");
  await expect(main(page).getByRole("listitem").filter({ hasText: /Tự làm|Chị đã duyệt/ }).first()).toBeVisible();
  await shot(page, "ai-da-lam", info.project.name);
});
