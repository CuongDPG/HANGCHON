import type { NextConfig } from "next";

import { SECURITY_HEADERS, SECURITY_HEADERS_SOURCE } from "./src/lib/security-headers";

// Web gọi API qua cùng origin: /api/* được chuyển tiếp sang FastAPI (cookie httpOnly đi kèm).
// Lưu ý: rewrites được tính lúc `next build`, nên API_ORIGIN phải có sẵn khi build bản chạy thật.
const API_ORIGIN = (process.env.API_ORIGIN ?? "http://localhost:8010").replace(/\/$/, "");

const nextConfig: NextConfig = {
  // Bản chạy thật chạy `server.js` của bản standalone bằng Node (web/Dockerfile).
  output: "standalone",
  // scripts/e2e.sh chạy `next dev` riêng trong `.next-e2e` để không đụng máy chủ dev (`.next`) của cùng bản làm việc
  distDir: process.env.NEXT_DIST_DIR || ".next",
  cacheComponents: true,
  partialPrefetching: true,
  poweredByHeader: false,
  async headers() {
    return [{ source: SECURITY_HEADERS_SOURCE, headers: SECURITY_HEADERS }];
  },
  async redirects() {
    // Hồ sơ chọn không còn là trang công khai (chỉ ở desk, «Sản phẩm» → «Hồ sơ chọn»): link cũ về trang sản phẩm.
    // Giỏ hàng và tra cứu đơn gộp vào «Của tôi» (27/11); link theo dõi đơn `/don/[code]` giữ nguyên.
    return [
      { source: "/san-pham/:slug/ho-so-chon", destination: "/san-pham/:slug", permanent: true },
      { source: "/gio-hang", destination: "/cua-toi", permanent: true },
      { source: "/don", destination: "/cua-toi?tab=don", permanent: true },
      // Cài đặt chung chỉ giữ phần cả hệ thống (29/11): Nguồn hàng về Săn hàng → Cài đặt, Mạng xã hội về Nội dung → Cài đặt.
      { source: "/desk/cai-dat/nguon-hang", destination: "/desk/san-hang/nguon-hang", permanent: true },
      { source: "/desk/cai-dat/mang-xa-hoi", destination: "/desk/noi-dung/kenh-ban", permanent: true },
      // Kênh bán (29/11): website + mạng xã hội + sàn chung một trang; lời website, tài khoản nhận tiền, phí giao rời Cài đặt → Cửa hàng.
      { source: "/desk/noi-dung/mang-xa-hoi", destination: "/desk/noi-dung/kenh-ban", permanent: true },
      { source: "/desk/don-hang/van-hanh", has: [{ type: "query", key: "tab", value: "mau-tin" }], destination: "/desk/don-hang/mau-tin", permanent: true },
      // Điều hướng kiểu «Tiện ích» (29/11): Nguồn cung đổi tên Nhập hàng; Báo cáo thành tab của Sổ sách;
      // Mức tự chủ, Nhật ký AI, Cài đặt → AI gom vào Trợ giúp AI. Query (?tab=, ?id=…) giữ nguyên.
      { source: "/desk/nguon-cung", destination: "/desk/nhap-hang", permanent: true },
      { source: "/desk/nguon-cung/:path*", destination: "/desk/nhap-hang/:path*", permanent: true },
      { source: "/desk/bao-cao", destination: "/desk/so-sach/bao-cao", permanent: true },
      { source: "/desk/tu-chu", destination: "/desk/tro-giup-ai", permanent: true },
      { source: "/desk/tu-chu/chi-phi-ai", destination: "/desk/tro-giup-ai/chi-phi", permanent: true },
      { source: "/desk/nhat-ky-ai", destination: "/desk/tro-giup-ai/nhat-ky", permanent: true },
      { source: "/desk/cai-dat/ai", destination: "/desk/tro-giup-ai/nha-cung-cap", permanent: true },
    ];
  },
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${API_ORIGIN}/api/:path*` },
      // Kết nối Claude (MCP + OAuth, docs/mcp.md): siêu dữ liệu OAuth phải nằm ở gốc tên miền, không dưới /api,
      // nên web chuyển tiếp sang API (đường tunnel Cloudflare chỉ đưa /api/* thẳng tới API).
      ...["oauth-protected-resource", "oauth-authorization-server"].flatMap((doc) => [
        { source: `/.well-known/${doc}`, destination: `${API_ORIGIN}/.well-known/${doc}` },
        { source: `/.well-known/${doc}/:path*`, destination: `${API_ORIGIN}/.well-known/${doc}/:path*` },
      ]),
    ];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
