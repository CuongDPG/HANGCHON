import {
  BellRing,
  BookOpenText,
  Bot,
  Factory,
  LayoutGrid,
  Megaphone,
  Package,
  ScanSearch,
  Settings,
  Stamp,
  UsersRound,
  type LucideIcon,
} from "lucide-react";

/**
 * Bản đồ route của bàn làm việc — MỘT nguồn duy nhất cho hàng menu trên (máy tính), thanh dưới + trang «Tiện ích» (điện thoại).
 * Đã khai báo đủ mọi khu: agent làm màn hình chỉ cần sửa trang trong `src/app/desk/(app)/<khu>/`,
 * KHÔNG cần sửa file này (trừ khi thêm khu mới hẳn).
 *
 * `features`: mã chức năng trong docs/features.md mà khu này phục vụ.
 * `also`: tiền tố đường dẫn khác cũng thuộc khu (vd. Nhắc việc gồm cả /desk/duyet).
 */
export type DeskNavItem = {
  key: string;
  href: string;
  label: string;
  /** Mô tả một dòng (trang giữ chỗ). */
  description: string;
  icon: LucideIcon;
  features: string[];
  also?: string[];
  /** Nhóm «Quản trị» ở cuối trang Tiện ích. */
  admin?: boolean;
};

/** Mọi khu theo đường đi của công việc: Nhắc việc → Săn hàng → Bàn chọn → Nhập hàng → Sản phẩm → Nội dung → Đơn hàng → Khách → Sổ sách → Trợ giúp AI → Cài đặt. */
export const DESK_NAV: DeskNavItem[] = [
  {
    key: "reminders",
    href: "/desk",
    label: "Nhắc việc",
    description: "Hôm nay: số liệu từng khu, dấu việc mới từ lần chị xem; Chờ duyệt: mọi thứ AI làm xong cần chị gật; AI đã làm.",
    icon: BellRing,
    features: ["i1", "i2", "i4"],
    also: ["/desk/duyet", "/desk/ai-da-lam"],
  },
  {
    key: "sourcing",
    href: "/desk/san-hang",
    label: "Săn hàng",
    description: "Ra đề bằng lời, dán link, tìm bằng ảnh; AI quét nhiều nguồn và thẩm định.",
    icon: ScanSearch,
    features: ["a1", "a2", "a3", "a4", "a5", "a6", "a7", "b1", "b2", "b3", "b4", "b5", "b6", "b7"],
  },
  {
    key: "selection",
    href: "/desk/ban-chon",
    label: "Bàn chọn",
    description: "Ứng viên, mua mẫu, đang thử, đã chọn, đã loại — kèm ghi chú thử hàng.",
    icon: Stamp,
    features: ["c1", "c2", "c3", "c4", "c5", "c6"],
  },
  {
    key: "supply",
    href: "/desk/nhap-hang",
    label: "Nhập hàng",
    description: "Nhà cung cấp, giá vốn về tay, đặt mẫu và đặt lô, lô hàng đang về.",
    icon: Factory,
    features: ["d1", "d2", "d3", "d4", "d5", "d6", "d7"],
  },
  {
    key: "products",
    href: "/desk/san-pham",
    label: "Sản phẩm",
    description: "Món đã chọn đang bán (tự tạo khi đóng dấu «Đã chọn»): giá, tồn kho, cách bán, đợt mua chung, đánh giá.",
    icon: LayoutGrid,
    features: ["e1", "e2", "e3", "e6", "e8", "e9", "e10", "g8"],
  },
  {
    key: "content",
    href: "/desk/noi-dung",
    label: "Nội dung",
    description: "Bài cho từng kênh, giọng của chị, lịch đăng, soát lời quảng cáo.",
    icon: Megaphone,
    features: ["f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8"],
  },
  {
    key: "orders",
    href: "/desk/don-hang",
    label: "Đơn hàng",
    description: "Đợt gom đang mở, đơn theo trạng thái, vận đơn, đổi trả.",
    icon: Package,
    features: ["g1", "g2", "g3", "g4", "g5", "g6", "g7", "g8", "g9"],
  },
  {
    key: "customers",
    href: "/desk/khach",
    label: "Khách",
    description: "Hộp thư gộp, sổ khách, nhóm khách quen, nhắc mua lại.",
    icon: UsersRound,
    features: ["h1", "h2", "h3", "h4", "h5", "h6", "h7", "h8"],
  },
  {
    key: "books",
    href: "/desk/so-sach",
    label: "Sổ sách",
    description: "Sổ thu chi, chi phí, hoá đơn điện tử, báo cáo tuần.",
    icon: BookOpenText,
    features: ["k1", "k5", "i5", "f7"],
  },
  {
    key: "ai",
    href: "/desk/tro-giup-ai",
    label: "Trợ giúp AI",
    description: "Mức tự chủ, chi phí AI, nhật ký AI và lưu vết duyệt, nhà cung cấp AI và khoá API.",
    icon: Bot,
    features: ["i3", "i4", "k2", "k3"],
  },
  {
    key: "settings",
    href: "/desk/cai-dat",
    label: "Cài đặt",
    description: "Cửa hàng, tích hợp, người phụ giúp, tài khoản, sao lưu.",
    icon: Settings,
    features: ["k4"],
    admin: true,
  },
];

/** Thanh dưới điện thoại: tối đa 4 tiện ích ghim (chị đổi ở trang Tiện ích) + ô «Tiện ích». */
export const MAX_NAV_PINS = 4;
export const DEFAULT_NAV_PINS: readonly string[] = ["reminders", "sourcing", "selection", "content"];
export const UTILITIES_HREF = "/desk/tien-ich";

/** Khu chị xếp được thứ tự (Cài đặt luôn cuối, nhóm «Quản trị»). */
export const ORDERABLE_NAV = DESK_NAV.filter((i) => !i.admin);

/**
 * Mọi khu theo thứ tự chị xếp: khoá lạ bị bỏ, khu chưa có trong thứ tự (khu mới) nối vào sau theo thứ tự mặc định,
 * mục «Quản trị» (Cài đặt) luôn cuối. `null`/rỗng → thứ tự công việc mặc định.
 */
export function orderedNav(order: readonly string[] | null | undefined): DeskNavItem[] {
  if (!order?.length) return DESK_NAV;
  const rank = new Map(order.map((k, i) => [k, i]));
  const sorted = [...ORDERABLE_NAV].sort(
    (a, b) => (rank.get(a.key) ?? order.length + ORDERABLE_NAV.indexOf(a)) - (rank.get(b.key) ?? order.length + ORDERABLE_NAV.indexOf(b)),
  );
  return [...sorted, ...DESK_NAV.filter((i) => i.admin)];
}

/** Thứ tự đang dùng có khác mặc định không. */
export function isDefaultOrder(order: readonly string[] | null | undefined): boolean {
  return orderedNav(order).every((item, i) => item === DESK_NAV[i]);
}

/** Khoá đã ghim → mục điều hướng theo thứ tự chị xếp (bỏ khoá lạ, tối đa 4); chưa ghim bao giờ (`null`) → mặc định. */
export function pinnedNav(pins: readonly string[] | null | undefined, order?: readonly string[] | null): DeskNavItem[] {
  const keys = new Set(pins ?? DEFAULT_NAV_PINS);
  return orderedNav(order).filter((i) => keys.has(i.key)).slice(0, MAX_NAV_PINS);
}

/** Trang ngoài khung (không cần đăng nhập / không có điều hướng). */
export const DESK_PUBLIC_ROUTES = {
  login: "/desk/dang-nhap",
  kit: "/desk/kit",
} as const;

/** Mục điều hướng ứng với đường dẫn hiện tại (khớp tiền tố dài nhất; `/desk` chỉ khớp đúng). */
export function findDeskNav(pathname: string): DeskNavItem | undefined {
  let best: DeskNavItem | undefined;
  let bestLen = 0;
  for (const item of DESK_NAV) {
    for (const href of [item.href, ...(item.also ?? [])]) {
      const hit = href === "/desk" ? pathname === "/desk" : pathname === href || pathname.startsWith(`${href}/`);
      if (hit && href.length > bestLen) {
        best = item;
        bestLen = href.length;
      }
    }
  }
  return best;
}
