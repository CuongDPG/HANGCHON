"use client";

import { ChevronRight, Star } from "lucide-react";
import Link from "next/link";
import { notifyInfo } from "@/components/ui";
import { useNavPins, useSaveNavPins } from "@/lib/api/auth";
import { cn } from "@/lib/cn";
import { DESK_NAV, MAX_NAV_PINS, pinnedNav, type DeskNavItem } from "@/lib/desk-nav";

/**
 * Danh sách mọi tiện ích (khu) của bàn làm việc: icon, tên, mũi tên; ngôi sao ghim/bỏ ghim lên thanh dưới (tối đa 4).
 * Ghim lưu ở máy chủ theo từng người (`/api/desk/auth/me/nav-pins`). Dùng ở trang «Tiện ích» và Cài đặt → Tài khoản.
 */
export function UtilitiesList({ activeKey }: { activeKey?: string }) {
  const pins = useNavPins();
  const save = useSaveNavPins();
  const pinned = pinnedNav(pins).map((i) => i.key);

  function toggle(item: DeskNavItem) {
    const on = pinned.includes(item.key);
    if (!on && pinned.length >= MAX_NAV_PINS) {
      notifyInfo(`Đã ghim đủ ${MAX_NAV_PINS} tiện ích. Chị bỏ ghim một mục trước.`);
      return;
    }
    save.mutate(on ? pinned.filter((k) => k !== item.key) : [...pinned, item.key]);
  }

  const groups = [
    { label: null, items: DESK_NAV.filter((i) => !i.admin) },
    { label: "Quản trị", items: DESK_NAV.filter((i) => i.admin) },
  ];
  return (
    <div className="flex flex-col gap-3" data-testid="utilities-list">
      {groups.map((g) => (
        <section key={g.label ?? "main"} aria-label={g.label ?? "Tiện ích"} className="flex flex-col gap-1">
          {g.label ? <h2 className="px-1 pt-1 text-[12.5px] font-semibold text-ink-2">{g.label}</h2> : null}
          <ul className="overflow-hidden rounded-md border border-line bg-surface">
            {g.items.map((item) => (
              <UtilityRow
                key={item.key}
                item={item}
                active={item.key === activeKey}
                pinned={pinned.includes(item.key)}
                onToggle={() => toggle(item)}
                loading={pins === undefined}
              />
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function UtilityRow({
  item,
  active,
  pinned,
  onToggle,
  loading,
}: {
  item: DeskNavItem;
  active: boolean;
  pinned: boolean;
  onToggle: () => void;
  loading: boolean;
}) {
  const Icon = item.icon;
  return (
    <li className="flex items-center gap-2 border-b border-line pr-3 last:border-b-0">
      <Link
        href={item.href}
        aria-current={active ? "page" : undefined}
        className={cn("flex min-w-0 flex-1 items-center gap-3 py-2.5 pl-3 transition-colors hover:bg-soft-2", active && "text-accent")}
      >
        <span className={cn("grid size-9 shrink-0 place-items-center rounded-md bg-soft text-ink-2", active && "bg-accent-wash text-accent")}>
          <Icon className="size-5" aria-hidden />
        </span>
        <span className="min-w-0 flex-1 truncate text-[15px] font-semibold">{item.label}</span>
        <ChevronRight className="size-4 shrink-0 text-ink-3" aria-hidden />
      </Link>
      <button
        type="button"
        onClick={onToggle}
        disabled={loading}
        aria-pressed={pinned}
        aria-label={pinned ? `Bỏ ghim «${item.label}»` : `Ghim «${item.label}»`}
        className={cn(
          "grid size-10 shrink-0 place-items-center rounded-md border transition-colors disabled:opacity-50",
          pinned ? "border-accent text-accent" : "border-line-strong text-ink-3 hover:text-ink",
        )}
      >
        <Star className={cn("size-5", pinned && "fill-accent")} aria-hidden />
      </button>
    </li>
  );
}
