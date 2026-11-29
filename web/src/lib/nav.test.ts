import { describe, expect, it } from "vitest";
import { DEFAULT_NAV_PINS, DESK_NAV, findDeskNav, isDefaultOrder, orderedNav, pinnedNav } from "./desk-nav";
import { STORE_NAV, isStoreNavActive } from "./store-nav";

describe("bản đồ route bàn làm việc", () => {
  it("mọi khu theo đường đi của công việc", () => {
    expect(DESK_NAV.map((i) => i.label)).toEqual([
      "Nhắc việc", "Săn hàng", "Bàn chọn", "Nhập hàng", "Sản phẩm", "Nội dung", "Đơn hàng", "Khách", "Sổ sách", "Trợ giúp AI", "Cài đặt",
    ]);
  });

  it("thanh dưới: mặc định 4 tiện ích, ghim theo thứ tự công việc, bỏ khoá lạ, tối đa 4", () => {
    expect(pinnedNav(null).map((i) => i.key)).toEqual([...DEFAULT_NAV_PINS]);
    expect(pinnedNav(["books", "reminders", "la"]).map((i) => i.key)).toEqual(["reminders", "books"]);
    expect(pinnedNav([]).length).toBe(0);
    expect(pinnedNav(DESK_NAV.map((i) => i.key)).length).toBe(4);
  });

  it("khoá và đường dẫn không trùng", () => {
    expect(new Set(DESK_NAV.map((i) => i.key)).size).toBe(DESK_NAV.length);
    expect(new Set(DESK_NAV.map((i) => i.href)).size).toBe(DESK_NAV.length);
  });

  it("thứ tự chị xếp: bỏ khoá lạ, khu thiếu nối sau theo mặc định, Cài đặt luôn cuối; thanh dưới theo thứ tự này", () => {
    const keys = orderedNav(["books", "la", "settings", "content"]).map((i) => i.key);
    expect(keys.slice(0, 2)).toEqual(["books", "content"]);
    expect(keys.slice(2, 4)).toEqual(["reminders", "sourcing"]);
    expect(keys.at(-1)).toBe("settings");
    expect(keys.length).toBe(DESK_NAV.length);
    expect(isDefaultOrder(null)).toBe(true);
    expect(isDefaultOrder(["books"])).toBe(false);
    expect(pinnedNav(null, ["content", "selection"]).map((i) => i.key)).toEqual(["content", "selection", "reminders", "sourcing"]);
  });

  it("khớp tiền tố dài nhất, /desk chỉ khớp đúng", () => {
    expect(findDeskNav("/desk")?.key).toBe("reminders");
    expect(findDeskNav("/desk/duyet")?.key).toBe("reminders");
    expect(findDeskNav("/desk/so-sach/bao-cao")?.key).toBe("books");
    expect(findDeskNav("/desk/tro-giup-ai/nhat-ky")?.key).toBe("ai");
    expect(findDeskNav("/desk/nhap-hang/don/x")?.key).toBe("supply");
    expect(findDeskNav("/desk/san-hang/abc")?.key).toBe("sourcing");
    expect(findDeskNav("/desk/san-pham")?.key).toBe("products");
    expect(findDeskNav("/desk/khong-co")).toBeUndefined();
  });
});

describe("điều hướng website", () => {
  it("Kệ hàng sáng cả ở trang sản phẩm", () => {
    expect(isStoreNavActive("/", "/")).toBe(true);
    expect(isStoreNavActive("/", "/san-pham/binh")).toBe(true);
    expect(isStoreNavActive("/", "/dot")).toBe(false);
    expect(isStoreNavActive("/dot", "/dot/dot-12")).toBe(true);
  });

  it("menu: Kệ hàng, Mua chung, Nhờ tìm, Dùng thử, Của tôi; Của tôi sáng ở đặt hàng và theo dõi đơn", () => {
    expect(STORE_NAV.map((i) => i.label)).toEqual(["Kệ hàng", "Mua chung", "Nhờ tìm", "Dùng thử", "Của tôi"]);
    expect(isStoreNavActive("/cua-toi", "/cua-toi")).toBe(true);
    expect(isStoreNavActive("/cua-toi", "/dat-hang")).toBe(true);
    expect(isStoreNavActive("/cua-toi", "/don/HC-12345")).toBe(true);
    expect(isStoreNavActive("/cua-toi", "/dot")).toBe(false);
  });
});
