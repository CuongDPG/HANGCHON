import { expect, test, type Page } from "@playwright/test";

/**
 * Lời trên website (Nội dung → Cài đặt → Kênh bán → Website) và tài khoản nhận tiền (Đơn hàng → Cài đặt → Nhận tiền):
 * sửa rồi bấm «Lưu thay đổi» phải lưu thật và hiện ra website.
 * (Lỗi cũ: tên ô dạng «store.picker_name» bị react-hook-form hiểu là đường dẫn lồng nhau → bấm Lưu báo «Không có gì thay đổi».)
 * Đổi xong trả lại giá trị cũ để không ảnh hưởng bài khác.
 */
test.skip(!process.env.E2E_API, "Cần API + dữ liệu mẫu (E2E_API=1, xem scripts/e2e.sh)");
test.describe.configure({ mode: "serial" });

const main = (page: Page) => page.getByRole("main");

async function login(page: Page) {
  await page.goto("/desk/dang-nhap");
  await page.getByLabel("Email").fill(process.env.E2E_EMAIL ?? "chi@hangchon.local");
  await page.getByLabel("Mật khẩu").fill(process.env.E2E_PASSWORD ?? "doimatkhau");
  await page.getByRole("button", { name: "Đăng nhập" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Hôm nay" })).toBeVisible();
}

const WEBSITE = "/desk/noi-dung/kenh-ban";
const PAYMENT = "/desk/don-hang/nhan-tien";

async function save(page: Page, path: string, label: string, value: string, done: string) {
  await page.goto(path);
  await main(page).getByLabel(label, { exact: true }).fill(value);
  await main(page).getByRole("button", { name: "Lưu thay đổi" }).click();
  await expect(page.getByText(done)).toBeVisible();
}

test("đổi tên người chọn và chủ tài khoản ở cài đặt của khu → lưu thật, trang «Về người chọn» đổi theo", async ({ page }, info) => {
  test.skip(info.project.name !== "mobile", "luồng ghi dữ liệu chỉ chạy một lần");
  await login(page);
  await page.goto(WEBSITE);
  const nameBox = main(page).getByLabel("Tên người chọn", { exact: true });
  await expect(nameBox).not.toHaveValue("");
  const beforeName = await nameBox.inputValue();
  await page.goto(PAYMENT);
  const beforeHolder = await main(page).getByLabel("Tên chủ tài khoản", { exact: true }).inputValue();

  try {
    await save(page, WEBSITE, "Tên người chọn", "Lan Thử", "Đã lưu lời trên website");
    await save(page, PAYMENT, "Tên chủ tài khoản", "NGUYEN THI LAN THU", "Đã lưu tài khoản nhận tiền");
    await page.reload();
    await expect(main(page).getByLabel("Tên chủ tài khoản", { exact: true })).toHaveValue("NGUYEN THI LAN THU");
    await page.goto(WEBSITE);
    await expect(main(page).getByLabel("Tên người chọn", { exact: true })).toHaveValue("Lan Thử");

    await page.goto("/ve-nguoi-chon");
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Mình là Lan Thử");
  } finally {
    await save(page, WEBSITE, "Tên người chọn", beforeName, "Đã lưu lời trên website");
    await save(page, PAYMENT, "Tên chủ tài khoản", beforeHolder, "Đã lưu tài khoản nhận tiền");
  }
});
