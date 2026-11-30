import { expect, test, type APIRequestContext } from "@playwright/test";

/**
 * Luồng chính bàn chọn (c1–c4) trên dữ liệu mẫu: chuyển một ứng viên sang Đang thử, ghi chú thử hàng,
 * đóng dấu Đã chọn, sửa lời rồi chốt; kanban 5 cột trên máy tính.
 * Cần API chạy với dữ liệu mẫu (`python -m app.seed --demo`, scripts/e2e.sh tự dựng);
 * không đăng nhập được thì bỏ qua. Đặt E2E_OWNER_EMAIL / E2E_OWNER_PASSWORD nếu khác mặc định.
 */

const EMAIL = process.env.E2E_OWNER_EMAIL ?? "chi@hangchon.local";
const PASSWORD = process.env.E2E_OWNER_PASSWORD ?? "doimatkhau";

async function login(request: APIRequestContext) {
  const r = await request.post("/api/desk/auth/login", { data: { email: EMAIL, password: PASSWORD } }).catch(() => null);
  return !!r && r.ok();
}

type Card = { id: string; title: string };

/**
 * Món riêng của từng bài trong cột «Ứng viên» của dữ liệu mẫu. Không lấy «món đầu cột»: các bài khác chạy song song
 * cũng ghi vào cột này (săn hàng, vòng đời thêm ứng viên mới; Hôm nay duyệt gợi ý mua mẫu «Cốc giữ nhiệt…»).
 */
async function seedCard(request: APIRequestContext, title: string): Promise<Card | undefined> {
  const board = await (await request.get("/api/desk/selection/board")).json();
  return (board.columns.candidate as Card[]).find((c) => c.title === title);
}

// Hai bài đầu ghi dữ liệu trên cột «Ứng viên» → chạy lần lượt, mỗi bài trả món về chỗ cũ khi xong.
test.describe.configure({ mode: "serial" });

test("chọn một món: thử → ghi chú → đóng dấu → chốt lời", async ({ page }, info) => {
  test.skip(info.project.name !== "mobile", "Một luồng ghi dữ liệu, chạy ở khung điện thoại");
  test.skip(!(await login(page.request)), "API chưa chạy hoặc chưa có dữ liệu mẫu");

  const card = await seedCard(page.request, "Giá phơi giày ban công");
  expect(card, "dữ liệu mẫu có «Giá phơi giày ban công» ở cột Ứng viên").toBeTruthy();
  await page.request.post(`/api/desk/selection/candidates/${card!.id}/stage`, { data: { to: "trial" } });

  try {
    await page.goto("/desk/ban-chon?tab=trial");
    await expect(page.getByRole("heading", { level: 1, name: "Bàn chọn" })).toBeVisible();
    await page.getByRole("main").getByRole("link", { name: new RegExp(card!.title) }).first().click();
    await expect(page.getByRole("heading", { level: 1, name: card!.title })).toBeVisible();

    const cm = 40 + (Date.now() % 50); // mỗi lần chạy một số đo khác để không lẫn ghi chú cũ
    await page.getByLabel("Ghi chú thử hàng").fill(`Lắp nhanh, chắc tay. Rộng ${cm} cm. Hơi nặng khi xách.`);
    await page.getByRole("button", { name: "Lưu ghi chú" }).click();
    const point = page.getByRole("listitem").filter({ hasText: `Rộng ${cm} cm.` }).first();
    await expect(point).toBeVisible();
    await expect(point.getByText("Số đo")).toBeVisible();

    await page.getByRole("button", { name: "Đóng dấu Đã chọn" }).click();
    await expect(page.getByRole("heading", { name: "Vì sao mình chọn", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Sửa lời rồi chốt" }).click();
    const sheet = page.getByRole("dialog", { name: "Sửa lời của chị" });
    await expect(sheet).toBeVisible();
    await sheet.getByLabel("Ý 1").fill("Lắp nhanh, chắc tay.");
    await sheet.getByRole("button", { name: "Chốt lời" }).click();
    await expect(page.getByText("Chị đã chốt lời")).toBeVisible();
  } finally {
    await page.request.post(`/api/desk/selection/candidates/${card!.id}/stage`, { data: { to: "candidate" } });
  }
});

test("loại một món phải ghi lý do", async ({ page }, info) => {
  test.skip(info.project.name !== "mobile", "Một luồng ghi dữ liệu, chạy ở khung điện thoại");
  test.skip(!(await login(page.request)), "API chưa chạy hoặc chưa có dữ liệu mẫu");
  const card = await seedCard(page.request, "Cây phơi đứng 3 tầng");
  expect(card, "dữ liệu mẫu có «Cây phơi đứng 3 tầng» ở cột Ứng viên").toBeTruthy();
  try {
    await page.goto(`/desk/ban-chon/${card!.id}`);
    await page.getByRole("button", { name: "Loại, ghi lý do" }).click();
    const sheet = page.getByRole("dialog", { name: "Loại món này" });
    await sheet.getByRole("button", { name: "Loại món này" }).click();
    await expect(sheet.getByText("Chị ghi vài chữ vì sao loại nhé.")).toBeVisible();
    const reason = `Rò nước ở nắp sau ${2 + (Date.now() % 7)} ngày, lần thử ${Date.now() % 10000}`;
    await sheet.getByLabel("Vì sao loại?").fill(reason);
    await sheet.getByRole("button", { name: "Loại món này" }).click();
    await expect(page.getByRole("main").getByText(reason, { exact: true }).first()).toBeVisible();
    await expect(page.getByRole("main").getByText("Lý do loại", { exact: true })).toBeVisible();
    // dữ liệu mẫu: cùng đề có món đã chọn → link sang hồ sơ chọn của món đó
    await expect(page.getByRole("main").getByText("Cùng đề, chị đã chọn")).toBeVisible();
  } finally {
    await page.request.post(`/api/desk/selection/candidates/${card!.id}/stage`, { data: { to: "candidate" } });
  }
});

test("kanban 5 cột trên máy tính, nhập hàng mở được", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Kanban chỉ có trên máy tính");
  test.skip(!(await login(page.request)), "API chưa chạy hoặc chưa có dữ liệu mẫu");
  await page.goto("/desk/ban-chon");
  for (const col of ["Ứng viên", "Mua mẫu", "Đang thử", "Đã chọn", "Đã loại"]) {
    await expect(page.getByRole("region", { name: col })).toBeVisible();
  }
  await page.goto("/desk/nhap-hang?tab=ncc");
  await expect(page.getByRole("heading", { level: 1, name: "Nhà cung cấp" })).toBeVisible();
  await expect(page.getByText("Xưởng inox Phật Sơn (ví dụ)")).toBeVisible();
});

test("xếp thẻ theo từng cột: nhớ khi tải lại, cột khác giữ nguyên, thả trong cột mời về «Tự xếp»", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Kéo thả chỉ có trên máy tính");
  test.skip(!(await login(page.request)), "API chưa chạy hoặc chưa có dữ liệu mẫu");
  const reset = () =>
    page.request.patch("/api/desk/selection/board/prefs", { data: { sort: { candidate: "manual", trial: "manual" } } });
  await reset();
  try {
    await page.goto("/desk/ban-chon");
    const main = page.getByRole("main");
    const saved = page.waitForResponse((r) => r.url().includes("/selection/board/prefs") && r.request().method() === "PATCH");
    const newest = page.waitForResponse((r) => decodeURIComponent(r.url()).includes("col_sort=candidate:newest"));
    await main.getByRole("button", { name: "Xếp cột Ứng viên: Tự xếp" }).click();
    await page.getByRole("menuitemradio", { name: "Mới nhất" }).click();
    await Promise.all([saved, newest]);
    await page.reload();
    await expect(main.getByRole("button", { name: "Xếp cột Ứng viên: Mới nhất" })).toBeVisible();
    await expect(main.getByRole("button", { name: "Xếp cột Đang thử: Tự xếp" })).toBeVisible();

    // thả một thẻ xuống dưới trong cùng cột → không đổi chỗ, thông báo kèm nút chuyển về «Tự xếp»
    const cards = main.getByRole("region", { name: "Ứng viên" }).locator("[data-card-id]");
    await expect(cards.nth(2)).toBeVisible();
    await cards.first().dragTo(cards.nth(2), { targetPosition: { x: 20, y: 60 } });
    await page.getByRole("button", { name: "Chuyển sang Tự xếp" }).click();
    await expect(main.getByRole("button", { name: "Xếp cột Ứng viên: Tự xếp" })).toBeVisible();
  } finally {
    await reset();
  }
});

test("đầu trang Bàn chọn một hàng, không tràn ngang", async ({ page }, info) => {
  test.skip(!(await login(page.request)), "API chưa chạy hoặc chưa có dữ liệu mẫu");
  await page.goto("/desk/ban-chon");
  const header = page.locator("main [data-page-header]");
  await expect(header.getByRole("button", { name: "Hiện cột" })).toBeVisible();
  await expect(header.getByRole("combobox", { name: "Đề tìm" })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Xếp cột/ }).filter({ visible: true }).first()).toBeVisible();
  const h1 = header.getByRole("heading", { level: 1 });
  expect(await h1.evaluate((e) => e.scrollWidth <= e.clientWidth)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  if (process.env.SHOT_DIR) await page.screenshot({ path: `${process.env.SHOT_DIR}/ban-chon-${info.project.name}.png` });
});

test("lọc theo đề tìm: cả bàn chỉ còn món của đề, URL giữ ?de=", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Kanban chỉ có trên máy tính");
  test.skip(!(await login(page.request)), "API chưa chạy hoặc chưa có dữ liệu mẫu");
  const all = await (await page.request.get("/api/desk/selection/board")).json();
  const total = Object.values(all.counts as Record<string, number>).reduce((a, b) => a + b, 0);
  const briefs = all.briefs as { id: string; title: string; count: number }[];
  const at = briefs.findIndex((b) => b.count > 0 && b.count < total);
  const brief = briefs[at];
  expect(brief, "dữ liệu mẫu có ít nhất hai đề trên bàn").toBeTruthy();

  await page.goto("/desk/ban-chon");
  const main = page.getByRole("main");
  const box = main.getByRole("combobox", { name: "Đề tìm" });
  await expect(box).toHaveText(/Tất cả đề/);
  await box.click();
  const prefix = brief!.title.slice(0, 20).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  // đề trùng tên được (AI thử đặt tên giống nhau): chọn theo vị trí, sau «Tất cả đề»
  await page.getByRole("option").nth(at + 1).click();
  await expect(page).toHaveURL(new RegExp(`de=${brief!.id}`));
  await page.reload();
  await expect(main.getByRole("combobox", { name: "Đề tìm" })).toHaveText(new RegExp(`^${prefix}`));

  // mọi thẻ đang hiện (ở mọi cột) đều thuộc đề đã chọn
  const mine = await (await page.request.get(`/api/desk/selection/board?brief=${brief!.id}`)).json();
  const ids = new Set(Object.values(mine.columns as Record<string, { id: string }[]>).flat().map((c) => c.id));
  const cards = main.locator("[data-card-id]:visible");
  await expect(cards.first()).toBeVisible();
  const shown = await cards.evaluateAll((els) => els.map((e) => e.getAttribute("data-card-id")));
  expect(shown.length).toBeLessThan(total);
  expect(shown.every((id) => id && ids.has(id))).toBe(true);
  await expect(main.getByRole("region", { name: "Ứng viên" }).getByRole("heading", { level: 2 })).toHaveText(
    `Ứng viên${mine.counts.candidate}`,
  );

  await main.getByRole("combobox", { name: "Đề tìm" }).click();
  await page.getByRole("option", { name: "Tất cả đề" }).click();
  await expect(page).not.toHaveURL(/de=/);
});

test("thu gọn cột «Đã loại»: tải lại vẫn gọn, bấm dải dọc thì mở lại", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Kanban chỉ có trên máy tính");
  test.skip(!(await login(page.request)), "API chưa chạy hoặc chưa có dữ liệu mẫu");
  await page.request.patch("/api/desk/selection/board/prefs", { data: { hidden: [] } });
  try {
    await page.goto("/desk/ban-chon");
    const main = page.getByRole("main");
    const col = main.getByRole("region", { name: "Đã loại" });
    const saved = page.waitForResponse((r) => r.url().includes("/selection/board/prefs") && r.request().method() === "PATCH");
    await col.getByRole("button", { name: "Thu gọn cột Đã loại" }).click();
    await saved;
    await expect(col).toHaveAttribute("data-collapsed", "true");
    expect((await col.boundingBox())!.width).toBeLessThan(48);
    await expect(col.locator("[data-card-id]")).toHaveCount(0);

    await page.reload();
    const strip = main.getByRole("button", { name: /^Mở cột Đã loại \(\d+\)$/ });
    await expect(strip).toBeVisible();
    // menu «Cột»: bàn phím đi được, «Đã loại» đang bỏ dấu
    await main.getByRole("button", { name: "Hiện cột" }).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("menuitemcheckbox", { name: /Đã loại/ })).toHaveAttribute("aria-checked", "false");
    await expect(page.getByRole("menuitemcheckbox", { name: /Ứng viên/ })).toBeFocused();
    await page.keyboard.press("Escape");

    await strip.click();
    await expect(main.getByRole("region", { name: "Đã loại" })).not.toHaveAttribute("data-collapsed");
    await expect(main.getByRole("region", { name: "Đã loại" }).getByRole("button", { name: "Thu gọn cột Đã loại" })).toBeVisible();
  } finally {
    await page.request.patch("/api/desk/selection/board/prefs", { data: { hidden: [] } });
  }
});

test("xếp thứ tự cột trong menu «Cột»: tải lại vẫn giữ, «Về mặc định» trả lại", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Kanban chỉ có trên máy tính");
  test.skip(!(await login(page.request)), "API chưa chạy hoặc chưa có dữ liệu mẫu");
  await page.request.patch("/api/desk/selection/board/prefs", { data: { hidden: [], order: [] } });
  const DEFAULT = ["Ứng viên", "Mua mẫu", "Đang thử", "Đã chọn", "Đã loại"];
  try {
    await page.goto("/desk/ban-chon");
    const main = page.getByRole("main");
    const columns = () => main.locator("section[aria-label]:visible").evaluateAll((els) => els.map((e) => e.getAttribute("aria-label")));
    await expect.poll(columns).toEqual(DEFAULT);

    await main.getByRole("button", { name: "Hiện cột" }).click();
    const up = page.getByRole("menuitem", { name: "Đưa «Đã chọn» lên" });
    await up.click();
    await expect(up).toBeFocused(); // menu vẫn mở, tiêu điểm ở nút vừa bấm → bấm tiếp bằng bàn phím
    const saved = page.waitForResponse((r) => r.url().includes("/selection/board/prefs") && r.request().method() === "PATCH");
    await page.keyboard.press("Enter");
    await saved;
    await expect.poll(columns).toEqual(["Ứng viên", "Đã chọn", "Mua mẫu", "Đang thử", "Đã loại"]);
    await page.keyboard.press("Escape");

    await page.reload();
    await expect.poll(columns).toEqual(["Ứng viên", "Đã chọn", "Mua mẫu", "Đang thử", "Đã loại"]);
    await main.getByRole("button", { name: "Hiện cột" }).click();
    await page.getByRole("menuitem", { name: "Về mặc định" }).click();
    await expect.poll(columns).toEqual(DEFAULT);
  } finally {
    await page.request.patch("/api/desk/selection/board/prefs", { data: { hidden: [], order: [] } });
  }
});
