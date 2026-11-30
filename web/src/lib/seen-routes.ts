/**
 * Nơi xem của các ô «Hôm nay» (khoá `seen` của ô, backend `Stat.seen`): mở trang này thì ô trỏ tới đó hết dấu «mới».
 * `tab`: mục ?tab= phải khớp (`null` = không có ?tab=, tức mục mặc định của trang).
 */
type SeenRoute = { seen: string; path: string; tab?: (string | null)[]; notTab?: string[] };

export const SEEN_ROUTES: readonly SeenRoute[] = [
  { seen: "approvals", path: "/desk/duyet" },
  { seen: "ai", path: "/desk/ai-da-lam" },
  { seen: "ai", path: "/desk/tro-giup-ai/nhat-ky", notTab: ["luu-vet"] },
  { seen: "orders", path: "/desk/don-hang" },
  { seen: "cash", path: "/desk/don-hang/van-hanh", tab: [null, "tien"] },
  { seen: "stock", path: "/desk/don-hang/van-hanh", tab: ["ton"] },
  { seen: "inbox", path: "/desk/khach" },
  { seen: "reorder", path: "/desk/khach/nhac-mua-lai" },
  { seen: "sourcing", path: "/desk/san-hang" },
  { seen: "selection", path: "/desk/ban-chon" },
  { seen: "inbound", path: "/desk/nhap-hang", tab: ["lo-hang"] },
  { seen: "products", path: "/desk/san-pham" },
  { seen: "drops", path: "/desk/san-pham/dot" },
  { seen: "reviews", path: "/desk/san-pham/danh-gia" },
  { seen: "finds", path: "/desk/san-pham/nho-tim" },
  { seen: "content", path: "/desk/noi-dung" },
  { seen: "calendar", path: "/desk/noi-dung/lich" },
  { seen: "ledger", path: "/desk/so-sach" },
];

/** Nơi xem ứng với trang đang mở (đúng đường dẫn, không tính trang con). */
export function seenFor(pathname: string, tab: string | null): string | undefined {
  return SEEN_ROUTES.find(
    (r) => r.path === pathname && (!r.tab || r.tab.includes(tab)) && !(tab && r.notTab?.includes(tab)),
  )?.seen;
}
