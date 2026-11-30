"use client";

import { Grid2x2, RotateCw, WifiOff } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Suspense, useEffect, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { EmptyState, Skeleton } from "@/components/ui/feedback";
import { useNavPrefs, useSession } from "@/lib/api/auth";
import { ApiError } from "@/lib/api/client";
import { cn } from "@/lib/cn";
import { DESK_PUBLIC_ROUTES, UTILITIES_HREF, findDeskNav, pinnedNav } from "@/lib/desk-nav";
import { CommandProvider } from "./command-sheet";
import { DESK_FRAME, DeskTopBar } from "./desk-topbar";
import { SeenTracker } from "./seen-tracker";

/**
 * Khung bàn làm việc: chặn khi chưa đăng nhập, điều hướng dưới (điện thoại) / hàng menu trên (máy tính), nút «Nói với AI»
 * (nút nổi chỉ có icon; trang có thanh thao tác dính đáy thì nút nằm trong thanh — `AiActionButton`).
 * Trang con chỉ lo nội dung của mình; người dùng hiện tại lấy bằng `useSession().user`.
 */
export function DeskShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, status, error, refetch } = useSession();
  const active = findDeskNav(pathname);
  const prefs = useNavPrefs(status === "authenticated");

  useEffect(() => {
    if (status === "unauthenticated") {
      router.replace(`${DESK_PUBLIC_ROUTES.login}?next=${encodeURIComponent(pathname)}`);
    }
  }, [status, pathname, router]);

  // Trang con luôn được render (ẩn + inert khi chưa xác nhận phiên) để Next.js dựng sẵn và kiểm được
  // điều hướng tức thì; dữ liệu vẫn an toàn vì API tự chặn khi chưa đăng nhập (401).
  const ready = status === "authenticated";
  let gate: ReactNode = null;
  if (status === "error") {
    gate = (
      <EmptyState
        tone="error"
        icon={<WifiOff />}
        title="Chưa kết nối được máy chủ"
        description={
          error && !(error instanceof ApiError && error.isNetwork)
            ? error.message
            : "Kiểm tra mạng, hoặc máy chủ đang khởi động. Đợi vài giây rồi thử lại."
        }
        action={
          <Button variant="secondary" icon={<RotateCw className="size-4" />} onClick={() => refetch()}>
            Thử lại
          </Button>
        }
        className="mt-6"
      />
    );
  } else if (!ready) {
    gate = <ContentLoading />;
  }

  return (
    <div className="min-h-dvh">
      <CommandProvider enabled={ready}>
        <DeskTopBar activeKey={active?.key} user={user} ready={ready} order={prefs?.order} />
        <main id="noi-dung" data-desk className={MAIN_CLASS}>
          {gate}
          <div hidden={!ready} inert={!ready}>
            {children}
          </div>
        </main>
        <DeskTabBar activeKey={active?.key} pins={prefs?.pins} order={prefs?.order} />
        <Suspense fallback={null}>
          <SeenTracker enabled={ready} />
        </Suspense>
      </CommandProvider>
    </div>
  );
}

/**
 * Mọi màn bàn làm việc cùng một bề rộng (DESK_FRAME: hết bề ngang màn, thẳng mép với hàng menu trên) để chuyển màn không nhảy khung.
 * `data-desk` bật kiểu đầu trang gọn của PageHeader. Đáy chừa chỗ cho nút nổi «Nói với AI» (44px) để nút không che dòng cuối.
 */
const MAIN_CLASS = cn(
  DESK_FRAME,
  "px-4 pt-[max(16px,env(safe-area-inset-top))] pb-[calc(var(--spacing-tabbar)+env(safe-area-inset-bottom,0px)+72px)] md:pt-5 md:pb-24",
);

function ContentLoading() {
  return (
    <div className="flex flex-col gap-4" role="status" aria-label="Đang tải">
      <Skeleton className="h-8 w-48" />
      <Skeleton className="h-24 w-full" />
      <Skeleton className="h-24 w-full" />
    </div>
  );
}

/** Khung tạm khi chưa biết đường dẫn/phiên (fallback của <Suspense> trong desk/(app)/layout.tsx). */
export function DeskShellFallback() {
  return (
    <div className="min-h-dvh">
      <DeskTopBar ready={false} />
      <main data-desk className={MAIN_CLASS}>
        <ContentLoading />
      </main>
      <DeskTabBar />
    </div>
  );
}

/**
 * Thanh dưới điện thoại (theo thứ tự chị xếp): tối đa 4 tiện ích chị ghim (mặc định Nhắc việc, Săn hàng, Bàn chọn, Nội dung) + ô «Tiện ích»
 * mở trang mọi khu. Đang ở khu chưa ghim (hoặc trang Tiện ích) thì ô «Tiện ích» sáng.
 */
function DeskTabBar({ activeKey, pins, order }: { activeKey?: string; pins?: string[] | null; order?: string[] | null }) {
  const items = pinnedNav(pins, order);
  const utilitiesActive = !items.some((i) => i.key === activeKey);
  const cell = "relative flex h-full w-full flex-col items-center justify-center gap-1 px-0.5 text-[11px] leading-none transition-colors";
  const cells = [
    ...items.map((i) => ({ key: i.key, href: i.href, label: i.label, Icon: i.icon, on: i.key === activeKey })),
    { key: "utilities", href: UTILITIES_HREF, label: "Tiện ích", Icon: Grid2x2, on: utilitiesActive },
  ];
  return (
    <nav aria-label="Điều hướng" className="fixed inset-x-0 bottom-0 z-20 border-t border-line bg-surface pb-safe md:hidden">
      <ul className="flex h-tabbar">
        {cells.map(({ key, href, label, Icon, on }) => (
          <li key={key} className="min-w-0 flex-1">
            <Link href={href} aria-current={on ? "page" : undefined} className={cn(cell, on ? "font-semibold text-accent" : "text-ink-2")}>
              {on ? <span aria-hidden className="absolute inset-x-3 top-0 h-0.5 bg-accent" /> : null}
              <Icon className="size-[22px]" strokeWidth={on ? 2.2 : 1.8} aria-hidden />
              <span className="whitespace-nowrap">{label}</span>
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
