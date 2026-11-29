import { expect, test, type Page } from "@playwright/test";

/**
 * Điều hướng kiểu «Tiện ích» (29/11): điện thoại có thanh dưới = 4 tiện ích ghim + ô «Tiện ích»; trang Tiện ích liệt kê mọi khu,
 * ngôi sao ghim/bỏ ghim (tối đa 4), ghim lưu ở máy chủ theo từng người (tải lại vẫn giữ, người khác không bị đổi).
 * Bài ghim dùng một người phụ giúp mới tạo để không đổi thanh dưới của chị khi các bài khác chạy song song.
 * Kèm: link cũ (Nguồn cung, Báo cáo, Mức tự chủ, Nhật ký AI, Cài đặt → AI) chuyển đúng chỗ, giữ query.
 */
test.skip(!process.env.E2E_API, "Cần API + dữ liệu mẫu (E2E_API=1, xem scripts/e2e.sh)");

const OWNER = { email: process.env.E2E_OWNER_EMAIL ?? "chi@hangchon.local", password: process.env.E2E_OWNER_PASSWORD ?? "doimatkhau" };
const bar = (page: Page) => page.getByRole("navigation", { name: "Điều hướng" }).last();
const star = (page: Page, label: string, pinned: boolean) =>
  page.getByRole("main").getByRole("button", { name: `${pinned ? "Bỏ ghim" : "Ghim"} «${label}»`, exact: true });

test("thanh dưới: 4 tiện ích ghim + «Tiện ích»; ghim/bỏ ghim tối đa 4, lưu theo người", async ({ page }, info) => {
  test.skip(info.project.name !== "mobile", "thanh dưới chỉ có trên điện thoại; ghi dữ liệu nên chạy một lần");
  expect((await page.request.post("/api/desk/auth/login", { data: OWNER })).ok()).toBe(true);
  const email = `phu-ghim-${Date.now()}@hangchon.local`;
  const password = "matkhau-phu-e2e-123";
  expect((await page.request.post("/api/desk/users", { data: { email, name: "Phụ ghim e2e", password, role: "helper" } })).status()).toBe(201);
  await page.context().clearCookies();
  expect((await page.request.post("/api/desk/auth/login", { data: { email, password } })).ok()).toBe(true);

  // mặc định: Nhắc việc, Săn hàng, Bàn chọn, Nội dung + Tiện ích
  await page.goto("/desk");
  await expect(page.getByRole("heading", { level: 1, name: "Hôm nay" })).toBeVisible();
  await expect(bar(page).getByRole("link")).toHaveText(["Nhắc việc", "Săn hàng", "Bàn chọn", "Nội dung", "Tiện ích"]);
  await expect(bar(page).getByRole("link", { name: "Nhắc việc" })).toHaveAttribute("aria-current", "page");

  // khu chưa ghim → ô «Tiện ích» sáng
  await page.goto("/desk/so-sach");
  await expect(bar(page).getByRole("link", { name: "Tiện ích" })).toHaveAttribute("aria-current", "page");

  const saved = () => page.waitForResponse((r) => r.url().endsWith("/api/desk/auth/me/nav-pins") && r.request().method() === "PATCH" && r.ok());
  await bar(page).getByRole("link", { name: "Tiện ích" }).click();
  await expect(page).toHaveURL(/\/desk\/tien-ich$/);
  await expect(page.getByRole("heading", { level: 1, name: "Tiện ích" })).toBeVisible();
  await expect(page.getByRole("main").getByTestId("utilities-list").getByRole("link")).toHaveText([
    "Nhắc việc", "Săn hàng", "Bàn chọn", "Nhập hàng", "Sản phẩm", "Nội dung", "Đơn hàng", "Khách", "Sổ sách", "Trợ giúp AI", "Cài đặt",
  ]);
  await expect(page.getByRole("main").getByTestId("utilities-list").getByRole("region", { name: "Quản trị" }).getByRole("link")).toHaveText(["Cài đặt"]);

  // đã đủ 4 → ghim thêm bị từ chối, thanh dưới không đổi
  await star(page, "Sổ sách", false).click();
  await expect(page.getByText("Đã ghim đủ 4 tiện ích")).toBeVisible();
  await expect(star(page, "Sổ sách", false)).toHaveAttribute("aria-pressed", "false");

  // bỏ ghim Săn hàng, ghim Sổ sách → thanh dưới theo thứ tự công việc
  let done = saved();
  await star(page, "Săn hàng", true).click();
  await done;
  done = saved();
  await star(page, "Sổ sách", false).click();
  await done;
  await expect(bar(page).getByRole("link")).toHaveText(["Nhắc việc", "Bàn chọn", "Nội dung", "Sổ sách", "Tiện ích"]);

  // lưu ở máy chủ: tải lại vẫn giữ; Cài đặt → Tài khoản cùng danh sách, cùng trạng thái
  await page.reload();
  await expect(bar(page).getByRole("link")).toHaveText(["Nhắc việc", "Bàn chọn", "Nội dung", "Sổ sách", "Tiện ích"]);
  await page.goto("/desk/cai-dat/tai-khoan");
  await expect(star(page, "Sổ sách", true)).toHaveAttribute("aria-pressed", "true");
  await expect(star(page, "Săn hàng", false)).toHaveAttribute("aria-pressed", "false");
  expect(await (await page.request.get("/api/desk/auth/me/nav-pins")).json()).toEqual({ pins: ["reminders", "selection", "content", "books"], order: null });

  // xếp thứ tự (trang Tiện ích): Sổ sách lên đầu → thanh dưới theo thứ tự mới; tải lại vẫn giữ; về mặc định
  await page.goto("/desk/tien-ich");
  const list = page.getByRole("main").getByTestId("utilities-list");
  await list.getByRole("button", { name: "Sắp xếp" }).click();
  await expect(list.getByRole("button", { name: "Về thứ tự mặc định" })).toBeDisabled();
  for (let i = 0; i < 8; i++) {
    const done = saved();
    await list.getByRole("button", { name: "Đưa «Sổ sách» lên" }).click();
    await done;
  }
  await expect(list.getByRole("button", { name: "Đưa «Sổ sách» lên" })).toBeDisabled();
  await expect(list.getByRole("link").first()).toHaveText("Sổ sách");
  await expect(list.getByRole("button", { name: /Đưa «Cài đặt»/ })).toHaveCount(0); // Cài đặt luôn cuối
  await expect(bar(page).getByRole("link")).toHaveText(["Sổ sách", "Nhắc việc", "Bàn chọn", "Nội dung", "Tiện ích"]);
  await page.reload();
  await expect(bar(page).getByRole("link")).toHaveText(["Sổ sách", "Nhắc việc", "Bàn chọn", "Nội dung", "Tiện ích"]);
  await expect(list.getByRole("link").first()).toHaveText("Sổ sách");
  await list.getByRole("button", { name: "Sắp xếp" }).click();
  const reset = saved();
  await list.getByRole("button", { name: "Về thứ tự mặc định" }).click();
  await reset;
  await expect(bar(page).getByRole("link")).toHaveText(["Nhắc việc", "Bàn chọn", "Nội dung", "Sổ sách", "Tiện ích"]);
  expect(((await (await page.request.get("/api/desk/auth/me/nav-pins")).json()) as { order: unknown }).order).toBeNull();

  // của riêng người này: chị vẫn theo ghim của chị
  await page.context().clearCookies();
  expect((await page.request.post("/api/desk/auth/login", { data: OWNER })).ok()).toBe(true);
  const ownerPins = (await (await page.request.get("/api/desk/auth/me/nav-pins")).json()) as { pins: string[] | null };
  expect(ownerPins.pins ?? []).not.toContain("books");
});

test("máy tính: menu trên theo thứ tự chị xếp ở Cài đặt → Tài khoản, «⋯» cũng theo", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "menu trên chỉ có trên máy tính; ghi dữ liệu nên chạy một lần");
  expect((await page.request.post("/api/desk/auth/login", { data: OWNER })).ok()).toBe(true);
  const email = `phu-xep-${Date.now()}@hangchon.local`;
  const password = "matkhau-phu-e2e-123";
  expect((await page.request.post("/api/desk/users", { data: { email, name: "Phụ xếp e2e", password, role: "helper" } })).status()).toBe(201);
  await page.context().clearCookies();
  expect((await page.request.post("/api/desk/auth/login", { data: { email, password } })).ok()).toBe(true);

  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/desk/cai-dat/tai-khoan");
  const top = page.getByRole("banner").getByRole("navigation", { name: "Điều hướng" });
  const list = page.getByRole("main").getByTestId("utilities-list");
  await list.getByRole("button", { name: "Sắp xếp" }).click();
  const saved = page.waitForResponse((r) => r.url().endsWith("/api/desk/auth/me/nav-pins") && r.request().method() === "PATCH" && r.ok());
  await list.getByRole("button", { name: "Đưa «Nhắc việc» xuống" }).click();
  await saved;
  await expect(top.getByRole("link").nth(0)).toHaveText(/^Săn hàng/);
  await expect(top.getByRole("link").nth(1)).toHaveText(/^Nhắc việc/);
  await page.reload();
  await expect(top.getByRole("link").nth(0)).toHaveText(/^Săn hàng/);
  // hẹp lại: mục cuối dồn vào «⋯», vẫn theo thứ tự (Cài đặt cuối menu)
  await page.setViewportSize({ width: 1024, height: 800 });
  await top.getByRole("button", { name: /^Tiện ích khác/ }).click();
  await expect(page.getByRole("menu", { name: /^Tiện ích khác/ }).getByRole("menuitem").last()).toHaveText("Cài đặt");
});

test("link cũ chuyển sang chỗ mới, giữ query", async ({ page }) => {
  expect((await page.request.post("/api/desk/auth/login", { data: OWNER })).ok()).toBe(true);
  const cases: [string, RegExp][] = [
    ["/desk/nguon-cung?tab=ncc", /\/desk\/nhap-hang\?tab=ncc$/],
    ["/desk/nguon-cung/cai-dat", /\/desk\/nhap-hang\/cai-dat$/],
    ["/desk/bao-cao", /\/desk\/so-sach\/bao-cao$/],
    ["/desk/tu-chu", /\/desk\/tro-giup-ai$/],
    ["/desk/tu-chu/chi-phi-ai", /\/desk\/tro-giup-ai\/chi-phi$/],
    ["/desk/nhat-ky-ai?tab=luu-vet", /\/desk\/tro-giup-ai\/nhat-ky\?tab=luu-vet$/],
    ["/desk/cai-dat/ai", /\/desk\/tro-giup-ai\/nha-cung-cap$/],
  ];
  for (const [from, to] of cases) {
    await page.goto(from);
    await expect(page, from).toHaveURL(to);
    await expect(page.getByRole("main").locator("h1:visible").first(), from).toBeVisible();
  }
  // Báo cáo là tab của Sổ sách; Bàn chọn → Cài đặt có 3 tab
  await page.goto("/desk/so-sach/bao-cao");
  const sections = page.getByRole("main").getByRole("navigation", { name: "Mục trong khu" });
  await expect(sections.getByRole("heading", { level: 1 })).toHaveText("Báo cáo");
  await expect(sections.getByRole("link")).toHaveText(["Thu chi", "Chi phí", "Hoá đơn"]);
  await page.goto("/desk/ban-chon");
  await page.getByRole("main").getByRole("link", { name: "Cài đặt" }).click();
  await expect(page).toHaveURL(/\/desk\/ban-chon\/nguyen-tac$/);
  await expect(page.getByRole("main").getByRole("navigation", { name: "Mục cài đặt" }).getByRole("link")).toHaveText(["Nguyên tắc", "Gu của chị", "Bàn chọn"]);
});
