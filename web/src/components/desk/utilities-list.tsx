"use client";

import { ArrowDown, ArrowUp, ChevronRight, Star } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { Button, notifyInfo } from "@/components/ui";
import { useNavPrefs, useSaveNavPrefs } from "@/lib/api/auth";
import { cn } from "@/lib/cn";
import { DESK_NAV, MAX_NAV_PINS, isDefaultOrder, orderedNav, pinnedNav, type DeskNavItem } from "@/lib/desk-nav";

/**
 * Danh sách mọi tiện ích (khu) của bàn làm việc theo thứ tự chị xếp: icon, tên, mũi tên (cả cụm là liên kết) và nút ngôi sao
 * ghim/bỏ ghim lên thanh dưới (tối đa 4). «Sắp xếp» đổi sang chế độ xếp: mỗi dòng có nút lên/xuống, kèm «Về thứ tự mặc định».
 * Thứ tự này dùng cho thanh dưới, trang này và menu trên máy tính; Cài đặt (nhóm «Quản trị») luôn cuối.
 * Ghim + thứ tự lưu ở máy chủ theo từng người (`/api/desk/auth/me/nav-pins`). Dùng ở trang «Tiện ích» và Cài đặt → Tài khoản.
 */
export function UtilitiesList({ activeKey }: { activeKey?: string }) {
  const prefs = useNavPrefs();
  const save = useSaveNavPrefs();
  const [sorting, setSorting] = useState(false);
  const loading = prefs === undefined;
  const main = orderedNav(prefs?.order).filter((i) => !i.admin);
  const pinned = pinnedNav(prefs?.pins, prefs?.order).map((i) => i.key);

  function toggle(item: DeskNavItem) {
    const on = pinned.includes(item.key);
    if (!on && pinned.length >= MAX_NAV_PINS) {
      notifyInfo(`Đã ghim đủ ${MAX_NAV_PINS} tiện ích. Chị bỏ ghim một mục trước.`);
      return;
    }
    save.mutate({ pins: on ? pinned.filter((k) => k !== item.key) : [...pinned, item.key] });
  }

  function move(index: number, by: -1 | 1) {
    const keys = main.map((i) => i.key);
    [keys[index], keys[index + by]] = [keys[index + by], keys[index]];
    save.mutate({ order: keys });
  }

  const groups = [
    { label: null, items: main },
    { label: "Quản trị", items: DESK_NAV.filter((i) => i.admin) },
  ];
  return (
    <div className="flex flex-col gap-3" data-testid="utilities-list">
      <div className="flex flex-wrap items-center justify-end gap-2">
        {sorting ? (
          <Button size="sm" variant="ghost" disabled={loading || isDefaultOrder(prefs?.order)} onClick={() => save.mutate({ order: [] })}>
            Về thứ tự mặc định
          </Button>
        ) : null}
        <Button size="sm" variant={sorting ? "primary" : "secondary"} disabled={loading} aria-pressed={sorting} onClick={() => setSorting((v) => !v)}>
          {sorting ? "Xong" : "Sắp xếp"}
        </Button>
      </div>
      {groups.map((g) => (
        <section key={g.label ?? "main"} aria-label={g.label ?? "Tiện ích"} className="flex flex-col gap-1">
          {g.label ? <h2 className="px-1 pt-1 text-[12.5px] font-semibold text-ink-2">{g.label}</h2> : null}
          <ul className="overflow-hidden rounded-md border border-line bg-surface">
            {g.items.map((item, i) => {
              const active = item.key === activeKey;
              const on = pinned.includes(item.key);
              return (
                <li key={item.key} className="flex items-center gap-2 border-b border-line pr-3 last:border-b-0">
                  <Link
                    href={item.href}
                    aria-current={active ? "page" : undefined}
                    className={cn("flex min-w-0 flex-1 items-center gap-3 py-2.5 pl-3 transition-colors hover:bg-soft-2", active && "text-accent")}
                  >
                    <span className={cn("grid size-9 shrink-0 place-items-center rounded-md bg-soft text-ink-2", active && "bg-accent-wash text-accent")}>
                      <item.icon className="size-5" aria-hidden />
                    </span>
                    <span className="min-w-0 flex-1 truncate text-[15px] font-semibold">{item.label}</span>
                    {sorting ? null : <ChevronRight className="size-4 shrink-0 text-ink-3" aria-hidden />}
                  </Link>
                  {!sorting ? (
                    <SquareButton label={on ? `Bỏ ghim «${item.label}»` : `Ghim «${item.label}»`} pressed={on} disabled={loading} onClick={() => toggle(item)}>
                      <Star className={cn("size-5", on && "fill-accent")} aria-hidden />
                    </SquareButton>
                  ) : !item.admin ? (
                    <>
                      <SquareButton label={`Đưa «${item.label}» lên`} disabled={i === 0} onClick={() => move(i, -1)}>
                        <ArrowUp className="size-5" aria-hidden />
                      </SquareButton>
                      <SquareButton label={`Đưa «${item.label}» xuống`} disabled={i === g.items.length - 1} onClick={() => move(i, 1)}>
                        <ArrowDown className="size-5" aria-hidden />
                      </SquareButton>
                    </>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}

/** Nút vuông 40px có viền ở cuối dòng (ghim, lên, xuống). */
function SquareButton({
  label,
  pressed,
  disabled,
  onClick,
  children,
}: {
  label: string;
  pressed?: boolean;
  disabled?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-pressed={pressed}
      aria-label={label}
      className={cn(
        "grid size-10 shrink-0 place-items-center rounded-md border transition-colors disabled:opacity-40",
        pressed ? "border-accent text-accent" : "border-line-strong text-ink-3 hover:text-ink",
      )}
    >
      {children}
    </button>
  );
}
