"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { PageHeader, TabLinks } from "@/components/ui";
import { isOwner, useSession } from "@/lib/api/auth";
import type { SettingsArea, SettingsTab } from "@/lib/desk-sections";

/**
 * Các tab của Cài đặt chung (theo URL), xếp theo mức chị hay dùng. `owner`: người phụ giúp không thấy.
 * Cài đặt chỉ chung cho cả hệ thống; cấu hình riêng của một khu nằm sau nút bánh răng của khu đó (`*_SETTINGS_AREA`
 * trong `lib/desk-sections.ts`), vd. Nguồn hàng ở Săn hàng → Cài đặt, Kênh bán (website + mạng xã hội + sàn) ở Nội dung → Cài đặt,
 * tài khoản nhận tiền, phí giao, ngưỡng tồn ở Đơn hàng → Cài đặt.
 */
export const SETTINGS_TABS: readonly SettingsTab[] = [
  { href: "/desk/cai-dat/cua-hang", label: "Cửa hàng" },
  { href: "/desk/cai-dat/tich-hop", label: "Tích hợp" },
  { href: "/desk/cai-dat/ai", label: "AI", owner: true },
  { href: "/desk/cai-dat/nguoi-phu-giup", label: "Người phụ giúp", owner: true },
  { href: "/desk/cai-dat/tai-khoan", label: "Tài khoản" },
  { href: "/desk/cai-dat/sao-luu", label: "Sao lưu", owner: true },
];

/** Trang vào mặc định của Cài đặt (/desk/cai-dat chuyển tới đây). */
export const SETTINGS_HOME = SETTINGS_TABS[0].href;

/**
 * Đầu mỗi trang Cài đặt: tiêu đề «Cài đặt» + tab theo route (tầng 2; 6 mục > 5 nên không lên hàng tiêu đề).
 * `area`: cài đặt của một khu (tiêu đề riêng, mũi tên về khu, tab của khu). Thanh tab cuộn ngang trên điện thoại;
 * người phụ giúp không thấy mục `owner`.
 */
export function SettingsHeader({ actions, area }: { actions?: ReactNode; area?: SettingsArea }) {
  const path = usePathname();
  const { user } = useSession();
  const tabs = (area?.tabs ?? SETTINGS_TABS).filter((t) => !t.owner || !user || isOwner(user));
  const active = tabs.find((t) => path === t.href || path.startsWith(`${t.href}/`))?.href ?? "";
  return (
    <>
      <PageHeader title={area?.title ?? "Cài đặt"} backHref={area?.backHref} actions={actions} />
      <TabLinks aria-label="Mục cài đặt" items={tabs.map((t) => ({ key: t.href, href: t.href, label: t.label }))} active={active} />
    </>
  );
}
