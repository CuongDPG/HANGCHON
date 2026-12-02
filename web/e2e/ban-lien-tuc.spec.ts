import path from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

/**
 * Bán liên tục (dữ liệu mẫu: «Giá phơi chữ X» hết hàng nhận đặt trước 12 ngày, «Khăn tắm sợi tre» chỉ giữ sẵn,
 * «Kẹp phơi inox» vừa có sẵn vừa trong đợt đang mở, «Móc dán tường» chỉ theo đợt, đợt chưa mở):
 * kệ lọc «Có sẵn» → đặt trước → chuyển khoản → chị nhập hàng → đơn sang chờ giao; giỏ lẫn có sẵn + đợt → hai đơn;
 * món hết hẳn → «Báo mình khi có hàng»; desk hiện tồn cạnh cách bán và bật đặt trước.
 *   E2E_SHOTS=1 scripts/check.sh e2e e2e/ban-lien-tuc.spec.ts   → ảnh ở web/test-results/shots/
 */

const OWNER = { email: process.env.E2E_OWNER_EMAIL ?? "chi@hangchon.local", password: process.env.E2E_OWNER_PASSWORD ?? "doimatkhau" };

type Card = { id: string; slug: string; name: string; availability: string; stock: number };

async function shot(page: Page, name: string, project: string) {
  if (!process.env.E2E_SHOTS) return;
  await page.screenshot({ path: path.join("test-results", "shots", `${name}-${project}.png`), fullPage: true });
}

async function noOverflow(page: Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow, "trang bị tràn ngang").toBeLessThanOrEqual(0);
}

async function api<T = Record<string, unknown>>(req: APIRequestContext, method: "get" | "post" | "patch", url: string, data?: unknown): Promise<T> {
  const r = await req[method](url, data === undefined ? undefined : { data });
  expect(r.ok(), `${method.toUpperCase()} ${url} → ${r.status()} ${await r.text()}`).toBe(true);
  return (await r.json()) as T;
}

async function product(req: APIRequestContext, name: RegExp): Promise<Card> {
  const shelf = await api<{ items: Card[] }>(req, "get", "/api/store/catalog/shelf");
  const p = shelf.items.find((c) => name.test(c.name));
  expect(p, `dữ liệu mẫu có món ${name}`).toBeTruthy();
  return p!;
}

async function fillCheckout(page: Page, phone: string) {
  const main = page.getByRole("main");
  await main.getByLabel("Số điện thoại").fill(phone);
  await main.getByLabel("Họ tên").fill("Khách Bán Liên Tục");
  await main.getByLabel("Địa chỉ nhận hàng").fill("12 Ngõ Ví Dụ");
  await main.getByLabel("Tỉnh/thành").fill("Hà Nội");
}

async function payShown(page: Page) {
  const content = await page.getByText(/^HC \d{5}$/).first().textContent();
  const due = Number((await page.getByText("Số tiền").locator("..").textContent())!.replace(/\D/g, ""));
  await api(page.request, "post", "/api/desk/auth/login", OWNER);
  await api(page.request, "post", "/api/desk/orders/payments/simulate", { amount_vnd: due, content: `${content} chuyen tien` });
}

test.beforeEach(async ({ request }) => {
  const res = await request.get("/api/store/catalog/shelf").catch(() => null);
  const ok = res?.ok() ? ((await res.json()) as { total: number }).total > 0 : false;
  test.skip(!ok, "API chưa chạy hoặc chưa có dữ liệu mẫu");
});

test("kệ lọc «Có sẵn», đặt trước, hàng về thì đơn sang chờ giao", async ({ page }, info) => {
  const gia = await product(page.request, /Giá phơi chữ X/);
  expect(gia.availability).toBe("preorder");
  const main = page.getByRole("main");

  await page.goto("/");
  await expect(main.getByRole("link", { name: /Giá phơi chữ X/ }).getByText(/Đặt trước · giao ~12 ngày/)).toBeVisible();
  await shot(page, "ke-hang", info.project.name);
  await noOverflow(page);
  await main.getByRole("link", { name: /^Có sẵn/ }).click();
  await expect(page).toHaveURL(/co_san=1/);
  await expect(main.getByRole("link", { name: /Khăn tắm sợi tre/ })).toBeVisible();
  await expect(main.getByRole("link", { name: /Giá phơi chữ X/ })).toHaveCount(0);
  await shot(page, "ke-co-san", info.project.name);

  await page.goto(`/san-pham/${gia.slug}`);
  const box = page.getByRole("region", { name: "Đặt mua" }).filter({ visible: true }).first();
  await expect(box.getByText("Giao trong khoảng 12 ngày kể từ khi bạn chuyển khoản.")).toBeVisible();
  await shot(page, "san-pham-dat-truoc", info.project.name);
  await noOverflow(page);
  await box.getByRole("button", { name: "Đặt trước" }).click();
  await expect(page).toHaveURL(/\/dat-hang/);
  await fillCheckout(page, info.project.name === "mobile" ? "0900000881" : "0900000882");
  await expect(main.getByText(/Hàng đặt trước giao trong khoảng 12 ngày/).filter({ visible: true })).toBeVisible();
  await shot(page, "dat-hang-dat-truoc", info.project.name);
  await main.getByRole("button", { name: "Đặt hàng" }).filter({ visible: true }).click();
  await expect(page).toHaveURL(/\/don\/HC-\d{5}\?t=/);
  const code = decodeURIComponent(new URL(page.url()).pathname.split("/").pop()!);
  await payShown(page);
  await expect(page.getByText(/Chờ hàng đặt trước về, dự kiến giao khoảng/).first()).toBeVisible({ timeout: 15_000 });
  await shot(page, "don-dat-truoc", info.project.name);
  await noOverflow(page);

  // chị nhập đúng phần còn thiếu cho các đơn đặt trước đang chờ (dành cho đơn cũ nhất trước) → đơn này sang chờ giao;
  // nhập vừa đủ để món vẫn «Đặt trước» cho bài chạy song song ở cỡ màn hình kia
  type Row = { inventory_item_id: string; product_id: string; available: number };
  const rowOf = async () => (await api<Row[]>(page.request, "get", "/api/desk/orders/inventory")).find((r) => r.product_id === gia.id);
  const row = await rowOf();
  if (row) {
    const need = Math.max(1, -row.available);
    await api(page.request, "post", `/api/desk/orders/inventory/${row.inventory_item_id}/adjust`, { mode: "delta", quantity: need, kind: "received", reason: "Lô bổ sung về" });
  } else {
    const waiting = (await api<{ preorder_waiting: number }>(page.request, "get", `/api/desk/catalog/products/${gia.id}`)).preorder_waiting;
    const r = await page.request.post("/api/desk/orders/inventory", { data: { product_id: gia.id, on_hand: Math.max(1, waiting) } });
    if (r.status() === 409) {
      const again = (await rowOf())!;
      await api(page.request, "post", `/api/desk/orders/inventory/${again.inventory_item_id}/adjust`, { mode: "delta", quantity: Math.max(1, -again.available), kind: "received", reason: "Lô bổ sung về" });
    } else expect(r.ok(), await r.text()).toBe(true);
  }
  await expect
    .poll(async () => (await api<{ items: { status: string }[] }>(page.request, "get", `/api/desk/orders?q=${encodeURIComponent(code)}`)).items[0]?.status)
    .toBe("ready_to_ship");
});

test("giỏ lẫn có sẵn + mua chung tách hai đơn", async ({ page }, info) => {
  const kep = await product(page.request, /Kẹp phơi inox/);
  const main = page.getByRole("main");
  await page.goto(`/san-pham/${kep.slug}`);
  const box = page.getByRole("region", { name: "Đặt mua" }).filter({ visible: true }).first();
  const modes = box.getByRole("radiogroup", { name: "Cách mua" });
  await expect(modes.getByRole("radio", { name: "Giao ngay từ kho" })).toBeChecked();
  await shot(page, "san-pham-hai-cach", info.project.name);
  await noOverflow(page);
  await box.getByRole("button", { name: "Thêm vào giỏ" }).click();
  await modes.getByRole("radio", { name: "Mua theo đợt" }).click();
  await expect(box.getByText(/hàng về dự kiến/)).toBeVisible();
  await box.getByRole("button", { name: "Thêm vào giỏ" }).click();

  await page.goto("/cua-toi");
  await expect(main.getByRole("region", { name: "Hàng có sẵn" })).toBeVisible();
  await expect(main.getByText(/Mỗi cách giao thành một đơn riêng/)).toBeVisible();
  await shot(page, "gio-hang-lan", info.project.name);
  await noOverflow(page);
  await main.getByRole("link", { name: "Đặt hàng" }).click();
  await fillCheckout(page, info.project.name === "mobile" ? "0900000883" : "0900000884");
  const submit = main.getByRole("button", { name: "Đặt 2 đơn" }).filter({ visible: true });
  await expect(submit).toBeEnabled();
  await shot(page, "dat-hang-hai-don", info.project.name);
  await submit.click();
  await expect(page).toHaveURL(/\/don\/HC-\d{5}\?t=/);
  await expect(main.getByRole("heading", { name: "Đặt cùng lần" })).toBeVisible();
  await expect(main.getByText(/· Mua chung/)).toBeVisible();
  await shot(page, "don-tach", info.project.name);
  await noOverflow(page);
});

test("món hết hẳn: «Báo mình khi có hàng»", async ({ page }, info) => {
  const moc = await product(page.request, /Móc dán tường/);
  expect(moc.availability).toBe("sold_out");
  await page.goto(`/san-pham/${moc.slug}`);
  const box = page.getByRole("region", { name: "Đặt mua" }).filter({ visible: true }).first();
  await box.getByRole("button", { name: "Báo mình khi có hàng" }).click();
  const sheet = page.getByRole("dialog");
  await sheet.getByLabel("Số điện thoại hoặc Zalo").fill(info.project.name === "mobile" ? "0900000885" : "0900000886");
  await shot(page, "bao-khi-co-hang", info.project.name);
  await sheet.getByRole("button", { name: "Báo mình" }).click();
  await expect(box.getByText("Có hàng mình sẽ nhắn bạn")).toBeVisible();
});

test("desk: tồn cạnh cách bán, bật đặt trước", async ({ page }, info) => {
  await api(page.request, "post", "/api/desk/auth/login", OWNER);
  const khan = await product(page.request, /Khăn tắm sợi tre/);
  const main = page.getByRole("main");
  await page.goto(`/desk/san-pham/${khan.id}?tab=gia`);
  await expect(main.getByTestId("stock-line")).toContainText(/Tồn kho \d+ · còn bán \d+/);
  const toggle = main.getByRole("switch", { name: /Cho đặt trước khi hết hàng/ });
  await expect(toggle).toBeVisible();
  if (!(await toggle.isChecked())) await toggle.click();
  await expect(main.getByLabel("Giao trong khoảng (ngày)")).toBeVisible();
  await shot(page, "desk-gia-cach-ban", info.project.name);
  await noOverflow(page);
});
