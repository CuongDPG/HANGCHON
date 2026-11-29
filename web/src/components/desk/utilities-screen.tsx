"use client";

import { LogOut, Palette } from "lucide-react";
import Link from "next/link";
import { Button, PageHeader } from "@/components/ui";
import { useLogout, useSession } from "@/lib/api/auth";
import { DESK_PUBLIC_ROUTES, MAX_NAV_PINS } from "@/lib/desk-nav";
import { UtilitiesList } from "./utilities-list";

/** Trang «Tiện ích» (ô cuối thanh dưới trên điện thoại): mọi khu + ghim tối đa 4 lên thanh dưới; cuối trang là tài khoản. */
export function UtilitiesScreen() {
  const { user } = useSession();
  const logout = useLogout();
  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="Tiện ích" />
      <p className="-mt-2 text-[14px] text-ink-2">Ghim tiện ích hay dùng lên thanh dưới (tối đa {MAX_NAV_PINS}).</p>
      <UtilitiesList />
      <div className="flex items-center gap-3 border-t border-line pt-4">
        <div className="min-w-0 flex-1">
          <p className="truncate text-[15px] font-semibold">{user?.name ?? "—"}</p>
          <p className="truncate text-[13px] text-ink-2">{user?.email}</p>
        </div>
        <Button variant="secondary" size="sm" icon={<LogOut className="size-4" />} loading={logout.isPending} onClick={() => logout.mutate()}>
          Đăng xuất
        </Button>
      </div>
      <Link href={DESK_PUBLIC_ROUTES.kit} className="inline-flex items-center gap-1.5 self-start text-[13px] text-ink-2 hover:text-ink">
        <Palette className="size-3.5" aria-hidden /> Bộ giao diện
      </Link>
    </div>
  );
}
