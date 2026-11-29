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

  await bar(page).getByRole("link", { name: "Tiện ích" }).click();
  await expect(page).toHaveURL(/\/desk\/tien-ich$/);
  await expect(page.getByRole("heading", { level: 1, name: "Tiện ích" })).toBeVisible();
  const list = page.getByRole("main").getByTestId("utilities-list");
  await expect(list.getByRole("link")).toHaveText([
    "Nhắc việc", "Săn hàng", "Bàn chọn", "Nhập hàng", "Sản phẩm", "Nội dung", "Đơn hàng", "Khách", "Sổ sách", "Trợ giúp AI", "Cài đặt",
  ]);
  await expect(list.getByRole("region", { name: "Quản trị" }).getByRole("link")).toHaveText(["Cài đặt"]);

  // đã đủ 4 → ghim thêm bị từ chối, thanh dưới không đổi
  await star(page, "Sổ sách", false).click();
  await expect(page.getByText("Đã ghim đủ 4 tiện ích")).toBeVisible();
  await expect(star(page, "Sổ sách", false)).toHaveAttribute("aria-pressed", "false");

  // bỏ ghim Săn hàng, ghim Sổ sách → thanh dưới theo thứ tự công việc
  const saved = () => page.waitForResponse((r) => r.url().endsWith("/api/desk/auth/me/nav-pins") && r.request().method() === "PATCH" && r.ok());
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
  expect(await (await page.request.get("/api/desk/auth/me/nav-pins")).json()).toEqual({ pins: ["reminders", "selection", "content", "books"] });

  // của riêng người này: chị vẫn theo ghim của chị
  await page.context().clearCookies();
  expect((await page.request.post("/api/desk/auth/login", { data: OWNER })).ok()).toBe(true);
  const ownerPins = (await (await page.request.get("/api/desk/auth/me/nav-pins")).json()) as { pins: string[] | null };
  expect(ownerPins.pins ?? []).not.toContain("books");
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
