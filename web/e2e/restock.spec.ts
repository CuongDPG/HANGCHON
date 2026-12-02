import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

/**
 * g8 bán liên tục: ở tab Tồn chị bấm «Đặt thêm» → form đơn nhập bù điền sẵn (nhà cung cấp theo đơn nhập trước, số lượng
 * gợi ý, giá lần trước) → soạn đơn → đơn nhập bù chờ chị duyệt đặt hàng → duyệt.
 * Cần API thật với dữ liệu mẫu (`app.seed --demo`); không có API thì bỏ qua.
 *   scripts/check.sh e2e e2e/restock.spec.ts   ·   E2E_SHOTS=1 để chụp ảnh
 */

const OWNER = { email: process.env.E2E_OWNER_EMAIL ?? "chi@hangchon.local", password: process.env.E2E_OWNER_PASSWORD ?? "doimatkhau" };

async function shot(page: Page, name: string, project: string) {
  if (!process.env.E2E_SHOTS) return;
  await page.screenshot({ path: path.join("test-results", "shots", `${name}-${project}.png`), fullPage: true });
}

async function noOverflow(page: Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow, "trang bị tràn ngang").toBeLessThanOrEqual(0);
}

async function login(page: Page): Promise<boolean> {
  const r = await page.request.post("/api/desk/auth/login", { data: OWNER }).catch(() => null);
  return !!r && r.ok();
}

test("chị bấm «Đặt thêm» ở tab Tồn, form điền sẵn, soạn đơn nhập bù rồi duyệt", async ({ page }, info) => {
  test.skip(!(await login(page)), "Cần API đang chạy với tài khoản chị");
  const rows = (await (await page.request.get("/api/desk/orders/inventory")).json()) as { product_id: string; name: string; low: boolean }[];
  const row = rows.find((r) => r.low) ?? rows[0];
  test.skip(!row, "Chưa có món giữ sẵn (chạy lại seed)");

  await page.goto("/desk/don-hang/van-hanh?tab=ton");
  await expect(page.getByRole("heading", { level: 1, name: "Tồn kho" })).toBeVisible();
  const item = page.getByRole("listitem").filter({ hasText: row.name }).first();
  await shot(page, "dat-them-ton", info.project.name);
  await item.getByRole("link", { name: "Đặt thêm" }).click();

  await expect(page).toHaveURL(new RegExp(`/desk/nhap-hang/dat-them\\?product=${row.product_id}`));
  await expect(page.getByRole("heading", { level: 1, name: "Đặt thêm hàng" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Món" })).toContainText(row.name);
  await expect(page.getByRole("combobox", { name: "Nhà cung cấp" })).not.toContainText("Chọn nhà cung cấp");
  await expect(page.getByText(/^Gợi ý: Bán \d+ cái trong 30 ngày qua/)).toBeVisible();
  await page.getByRole("button", { name: "Thêm một" }).click();
  await page.getByLabel("Giá mỗi cái").fill("8,5");
  await page.getByLabel("Ghi chú").fill("Giữ sẵn cho tháng tới (thử)");
  await shot(page, "dat-them-form", info.project.name);
  await noOverflow(page);
  await page.getByRole("button", { name: "Soạn đơn, gửi chị duyệt" }).click();

  await expect(page).toHaveURL(/\/desk\/nhap-hang\/don\/[0-9a-f-]{36}$/);
  await expect(page.getByText(/^Nhập bù · BS-/)).toBeVisible();
  await expect(page.getByText("Chờ chị duyệt").first()).toBeVisible();
  await shot(page, "dat-them-don", info.project.name);
  await noOverflow(page);
  await page.getByRole("button", { name: "Duyệt đặt hàng" }).click();
  await expect(page.getByText("Đã duyệt đơn, chị gửi cho bên bán rồi bấm «Đã gửi»")).toBeVisible();
  await expect(page.getByRole("button", { name: "Đã gửi cho bên bán" })).toBeVisible();

  await page.goto("/desk/nhap-hang?tab=don");
  await expect(page.getByRole("link", { name: "Đặt thêm hàng" })).toBeVisible();
  await expect(page.getByText(/^Nhập bù · BS-/).first()).toBeVisible();
  await shot(page, "dat-them-danh-sach", info.project.name);
  await noOverflow(page);
});
