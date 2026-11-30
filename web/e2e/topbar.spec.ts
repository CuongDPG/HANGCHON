import { expect, test, type Page } from "@playwright/test";

/**
 * Hàng menu trên cùng của bàn làm việc (máy tính): mọi khu theo thứ tự công việc, mục đang mở được đánh dấu (cả trang con),
 * ở 1280px đủ cả 11 khu trên một hàng; hẹp hơn (1024px) các mục cuối dồn vào «⋯» (không xuống dòng, không cuộn ngang),
 * menu «⋯» dùng được bằng bàn phím. Chỉ đọc dữ liệu. Cần API thật (đăng nhập).
 */
test.skip(!process.env.E2E_API, "Cần API + dữ liệu mẫu (E2E_API=1, xem scripts/e2e.sh)");

const OWNER = { email: process.env.E2E_OWNER_EMAIL ?? "chi@hangchon.local", password: process.env.E2E_OWNER_PASSWORD ?? "doimatkhau" };
const ALL = ["Nhắc việc", "Săn hàng", "Bàn chọn", "Nhập hàng", "Sản phẩm", "Nội dung", "Đơn hàng", "Khách", "Sổ sách", "Trợ giúp AI", "Cài đặt"];
const nav = (page: Page) => page.getByRole("banner").getByRole("navigation", { name: "Điều hướng" });
const more = (page: Page) => nav(page).getByRole("button", { name: /^Tiện ích khác/ });
const link = (page: Page, name: string) => nav(page).getByRole("link", { name: new RegExp(`^${name}`) });

test.beforeEach(async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Hàng menu trên chỉ có trên máy tính");
  expect((await page.request.post("/api/desk/auth/login", { data: OWNER })).ok()).toBe(true);
});

test("1280px: đủ mọi khu trên một hàng, đánh dấu khu đang mở kể cả trang con", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/desk");
  await expect(page.getByRole("heading", { level: 1, name: "Hôm nay" })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await expect(nav(page).getByRole("link")).toHaveText(ALL.map((n) => new RegExp(`^${n}`)));
  await expect(more(page)).toHaveCount(0);
  const boxes = await Promise.all(ALL.map((n) => link(page, n).boundingBox()));
  for (const b of boxes) {
    expect(b!.y).toBe(boxes[0]!.y);
    expect(b!.x + b!.width).toBeLessThanOrEqual(1280);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  await expect(link(page, "Nhắc việc")).toHaveAttribute("aria-current", "page");

  await link(page, "Săn hàng").click();
  await expect(page.getByRole("heading", { level: 1, name: "Săn hàng" })).toBeVisible();
  await expect(link(page, "Săn hàng")).toHaveAttribute("aria-current", "page");
  await expect(link(page, "Nhắc việc")).not.toHaveAttribute("aria-current", "page");

  // trang con / mục tầng 1 đánh dấu khu cha
  for (const [url, area] of [
    ["/desk/duyet", "Nhắc việc"],
    ["/desk/ai-da-lam", "Nhắc việc"],
    ["/desk/noi-dung/lich", "Nội dung"],
    ["/desk/so-sach/bao-cao", "Sổ sách"],
    ["/desk/tro-giup-ai/nhat-ky", "Trợ giúp AI"],
    ["/desk/nhap-hang?tab=ncc", "Nhập hàng"],
  ] as const) {
    await page.goto(url);
    await expect(link(page, area), url).toHaveAttribute("aria-current", "page");
  }
});

test("menu tài khoản: Cài đặt, Bộ giao diện, Đăng xuất; không còn nút sáng/tối", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/desk");
  await expect(page.getByRole("heading", { level: 1, name: "Hôm nay" })).toBeVisible();
  const banner = page.getByRole("banner");
  await expect(banner.getByRole("button", { name: /^Giao diện/ })).toHaveCount(0);
  // logo trái, các khu + ảnh đại diện dồn về phải thành một cụm
  const account = banner.getByRole("button", { name: /^Tài khoản/ });
  const last = (await nav(page).getByRole("link").last().boundingBox())!;
  const accBox = (await account.boundingBox())!;
  expect(accBox.x - (last.x + last.width)).toBeLessThan(24);

  await account.click();
  const menu = page.getByRole("menu", { name: /^Tài khoản/ });
  await expect(menu.getByRole("menuitem")).toHaveText(["Cài đặt", "Bộ giao diện", "Đăng xuất"]);
  await menu.getByRole("menuitem", { name: "Cài đặt" }).click();
  await expect(page).toHaveURL(/\/desk\/cai-dat\/cua-hang$/);
  await expect(link(page, "Cài đặt")).toHaveAttribute("aria-current", "page");
});

test("1024px: mục cuối dồn vào «⋯», hàng menu một dòng, không cuộn ngang, «⋯» dùng bằng bàn phím", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 800 });
  await page.goto("/desk/tro-giup-ai");
  await expect(page.getByRole("heading", { level: 1, name: "Mức tự chủ" })).toBeVisible();
  await page.waitForLoadState("networkidle");
  const links = nav(page).getByRole("link");
  const n = await links.count();
  expect(n).toBeGreaterThan(3);
  expect(n).toBeLessThan(ALL.length);
  const boxes = await Promise.all(Array.from({ length: n }, (_, i) => links.nth(i).boundingBox()));
  const moreBox = (await more(page).boundingBox())!;
  for (const b of [...boxes, moreBox]) {
    expect(b!.y).toBe(boxes[0]!.y);
    expect(b!.x + b!.width).toBeLessThanOrEqual(1024);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  // «Trợ giúp AI» không đủ chỗ → nằm trong «⋯», mục đó được đánh dấu
  await expect(link(page, "Trợ giúp AI")).toHaveCount(0);
  await more(page).click();
  const menu = page.getByRole("menu", { name: /^Tiện ích khác/ });
  await expect(menu.getByRole("menuitem", { name: "Trợ giúp AI" })).toHaveAttribute("aria-current", "page");
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
  await expect(more(page)).toBeFocused();
  // bàn phím: ↓ mở và vào mục đầu, End xuống mục cuối (Cài đặt), Enter đi tới
  await page.keyboard.press("ArrowDown");
  await expect(menu).toBeVisible();
  await expect(menu.getByRole("menuitem").first()).toBeFocused();
  await page.keyboard.press("End");
  await expect(menu.getByRole("menuitem").last()).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/desk\/cai-dat/);
  // rộng ra thì mục quay lại hàng menu
  await page.setViewportSize({ width: 1440, height: 800 });
  await expect(link(page, "Cài đặt")).toHaveAttribute("aria-current", "page");
  await expect(more(page)).toHaveCount(0);
});
