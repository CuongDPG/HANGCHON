import type { PageSection } from "@/components/ui/page-sections";

/**
 * Tầng 1 «tiêu đề là tab» của từng khu desk (xem docs/frontend-guide.md, mục «Ba tầng điều hướng»):
 * các mục lớn, mỗi mục một trang/URL, hiện thẳng trên hàng tiêu đề. Tối đa 5 mục; cấu hình của khu đi sau nút bánh răng.
 */

export const PRODUCT_SECTIONS = [
  { key: "products", href: "/desk/san-pham", label: "Sản phẩm" },
  { key: "drops", href: "/desk/san-pham/dot", label: "Đợt bán" },
  { key: "reviews", href: "/desk/san-pham/danh-gia", label: "Đánh giá" },
  { key: "finds", href: "/desk/san-pham/nho-tim", label: "Nhờ tìm" },
] as const satisfies readonly PageSection[];

export const CONTENT_SECTIONS = [
  { key: "studio", href: "/desk/noi-dung", label: "Xưởng" },
  { key: "calendar", href: "/desk/noi-dung/lich", label: "Lịch đăng" },
  { key: "video", href: "/desk/noi-dung/video", label: "Video" },
  { key: "livestream", href: "/desk/noi-dung/livestream", label: "Livestream" },
  { key: "performance", href: "/desk/noi-dung/so-lieu", label: "Ra đơn" },
] as const satisfies readonly PageSection[];

export const KHACH_SECTIONS = [
  { key: "inbox", href: "/desk/khach", label: "Hộp thư" },
  { key: "book", href: "/desk/khach/so-khach", label: "Sổ khách" },
  { key: "care", href: "/desk/khach/khach-quen", label: "Chăm khách" },
  { key: "trial", href: "/desk/khach/dung-thu", label: "Dùng thử" },
] as const satisfies readonly PageSection[];

/** Tầng 2 của «Chăm khách» (mỗi bước một trang). */
export const KHACH_CARE_TABS = [
  { key: "regulars", href: "/desk/khach/khach-quen", label: "Khách quen" },
  { key: "reorder", href: "/desk/khach/nhac-mua-lai", label: "Nhắc mua lại" },
  { key: "referral", href: "/desk/khach/gioi-thieu", label: "Giới thiệu" },
] as const;

/** Tầng 2 của «Dùng thử»: hai tab của /desk/khach/dung-thu (?tab=) + trang thử hàng. */
export const KHACH_TRIAL_TABS = [
  { key: "offers", href: "/desk/khach/dung-thu", label: "Lời mời" },
  { key: "testers-book", href: "/desk/khach/dung-thu?tab=so", label: "Sổ người thử" },
  { key: "testers", href: "/desk/khach/thu-hang", label: "Thử hàng" },
] as const;

/** Bốn mục sau là tab của /desk/don-hang/van-hanh (?tab=) — giữ nguyên link cũ. */
export const ORDER_SECTIONS = [
  { key: "orders", href: "/desk/don-hang", label: "Đơn" },
  { key: "tien", href: "/desk/don-hang/van-hanh?tab=tien", label: "Tiền về" },
  { key: "doi-tra", href: "/desk/don-hang/van-hanh?tab=doi-tra", label: "Đổi trả" },
  { key: "ton", href: "/desk/don-hang/van-hanh?tab=ton", label: "Tồn kho" },
  { key: "san", href: "/desk/don-hang/van-hanh?tab=san", label: "Sàn" },
] as const satisfies readonly PageSection[];

/** Nhập hàng theo thứ tự công việc; mỗi mục là ?tab= của /desk/nhap-hang (không có tab = Đơn đặt, như cũ). */
export const SUPPLY_SECTIONS = [
  { key: "ncc", href: "/desk/nhap-hang?tab=ncc", label: "Nhà cung cấp" },
  { key: "gia-von", href: "/desk/nhap-hang?tab=gia-von", label: "Giá vốn" },
  { key: "don", href: "/desk/nhap-hang?tab=don", label: "Đơn đặt" },
  { key: "lo-hang", href: "/desk/nhap-hang?tab=lo-hang", label: "Hàng về" },
  { key: "chung-tu", href: "/desk/nhap-hang?tab=chung-tu", label: "Chứng từ" },
] as const satisfies readonly PageSection[];

/** Nhắc việc: Hôm nay (/desk, trang vào: các ô số liệu) · Chờ duyệt (kèm số việc đang chờ) · AI đã làm. */
export const REMINDER_SECTIONS = [
  { key: "today", href: "/desk", label: "Hôm nay" },
  { key: "approvals", href: "/desk/duyet", label: "Chờ duyệt" },
  { key: "ai", href: "/desk/ai-da-lam", label: "AI đã làm" },
] as const satisfies readonly PageSection[];

export function reminderSections(pending?: number): PageSection[] {
  return REMINDER_SECTIONS.map((s) => (s.key === "approvals" ? { ...s, count: pending || undefined } : s));
}

/** Trợ giúp AI: phần AI chung cả hệ thống — AI được tự làm tới đâu, tốn bao nhiêu, đã làm gì, dùng nhà cung cấp nào. */
export const AI_SECTIONS = [
  { key: "autonomy", href: "/desk/tro-giup-ai", label: "Mức tự chủ" },
  { key: "costs", href: "/desk/tro-giup-ai/chi-phi", label: "Chi phí AI" },
  { key: "ai", href: "/desk/tro-giup-ai/nhat-ky", label: "AI đã làm" },
  { key: "audit", href: "/desk/tro-giup-ai/nhat-ky?tab=luu-vet", label: "Lưu vết duyệt" },
  { key: "provider", href: "/desk/tro-giup-ai/nha-cung-cap", label: "Nhà cung cấp" },
] as const satisfies readonly PageSection[];

export const BOOKS_SECTIONS = [
  { key: "so", href: "/desk/so-sach", label: "Thu chi" },
  { key: "chi-phi", href: "/desk/so-sach?tab=chi-phi", label: "Chi phí" },
  { key: "hoa-don", href: "/desk/so-sach?tab=hoa-don", label: "Hoá đơn" },
  { key: "bao-cao", href: "/desk/so-sach/bao-cao", label: "Báo cáo" },
] as const satisfies readonly PageSection[];

/** Một tab cài đặt (theo URL). `owner`: người phụ giúp không thấy. */
export type SettingsTab = { href: string; label: string; owner?: boolean };

/** Cài đặt của một khu: trang sau nút bánh răng, mũi tên về khu, các tab cấu hình riêng của khu (`SettingsHeader area`). */
export type SettingsArea = { title: string; backHref: string; tabs: readonly SettingsTab[] };

/** Săn hàng → Cài đặt. */
export const SOURCING_SETTINGS_AREA: SettingsArea = {
  title: "Cài đặt săn hàng",
  backHref: "/desk/san-hang",
  tabs: [
    { href: "/desk/san-hang/khung-cham", label: "Khung chấm điểm" },
    { href: "/desk/san-hang/nguon-hang", label: "Nguồn hàng", owner: true },
  ],
};

/** Nội dung → Cài đặt. «Kênh bán» = mọi kênh khách mua: website (lời giới thiệu) + mạng xã hội + sàn (tài khoản, khoá webhook hộp thư). */
export const CONTENT_SETTINGS_AREA: SettingsArea = {
  title: "Cài đặt nội dung",
  backHref: "/desk/noi-dung",
  tabs: [
    { href: "/desk/noi-dung/giong", label: "Giọng của chị" },
    { href: "/desk/noi-dung/kenh-ban", label: "Kênh bán" },
  ],
};

/** Thẻ một kênh trong Nội dung → Cài đặt → Kênh bán (lối tắt từ Khách, Đơn hàng → Sàn). */
export const channelSettingsHref = (channel: string) => `/desk/noi-dung/kenh-ban#kenh-${channel}`;

/** Đơn hàng → Cài đặt, theo thứ tự các mục của khu (Tiền về, giao, Tồn kho). Kết nối sàn ở Kênh bán (Nội dung → Cài đặt). */
export const ORDER_SETTINGS_AREA: SettingsArea = {
  title: "Cài đặt đơn hàng",
  backHref: "/desk/don-hang",
  tabs: [
    { href: "/desk/don-hang/mau-tin", label: "Mẫu tin" },
    { href: "/desk/don-hang/nhan-tien", label: "Nhận tiền" },
    { href: "/desk/don-hang/phi-giao", label: "Giao hàng" },
    { href: "/desk/don-hang/nguong-ton", label: "Tồn kho" },
  ],
};

/** Bàn chọn → Cài đặt: nguyên tắc chọn hàng, gu AI hiểu, số ngày thử của bàn chọn. */
export const SELECTION_SETTINGS_AREA: SettingsArea = {
  title: "Cài đặt bàn chọn",
  backHref: "/desk/ban-chon",
  tabs: [
    { href: "/desk/ban-chon/nguyen-tac", label: "Nguyên tắc" },
    { href: "/desk/ban-chon/gu", label: "Gu của chị" },
    { href: "/desk/ban-chon/cai-dat", label: "Bàn chọn" },
  ],
};

/** Nút bánh răng của khu: mở tab đầu của cài đặt khu. Khách: kênh nhắn (Facebook, Instagram, Zalo OA) nằm ở Kênh bán. */
export const SELECTION_SETTINGS = { href: SELECTION_SETTINGS_AREA.tabs[0].href, label: "Cài đặt" };
export const SOURCING_SETTINGS = { href: SOURCING_SETTINGS_AREA.tabs[0].href, label: "Cài đặt" };
export const CONTENT_SETTINGS = { href: CONTENT_SETTINGS_AREA.tabs[0].href, label: "Cài đặt" };
export const KHACH_SETTINGS = { href: channelSettingsHref("facebook"), label: "Kênh nhắn" };
export const ORDER_SETTINGS = { href: ORDER_SETTINGS_AREA.tabs[0].href, label: "Cài đặt" };

/** Mục tầng 1 của Đơn hàng kèm số việc cần xem (khoản tiền, yêu cầu đổi trả). */
export function orderSections(c?: { payments_to_review?: number; returns_open?: number }): PageSection[] {
  return ORDER_SECTIONS.map((s) =>
    s.key === "tien" ? { ...s, count: c?.payments_to_review || undefined } : s.key === "doi-tra" ? { ...s, count: c?.returns_open || undefined } : s,
  );
}
