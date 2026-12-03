"use client";

import { Chip, ChipRow } from "@/components/ui";
import { platformLabel, usePlatformOptions } from "@/lib/api/sourcing";

/** «Tìm trên»: chip «Tự động» (AI chọn sàn theo xuất xứ) + một chip mỗi sàn đã kết nối. Bấm một sàn = chị tự chọn
 *  (luôn còn ít nhất một sàn). `value` là các sàn đang chọn; `manual` = chị đã tự chọn. `onChange(null)` = về Tự động. */
export function PlatformChips({
  value,
  manual,
  onChange,
  disabled,
}: {
  value: string[];
  manual: boolean;
  onChange: (platforms: string[] | null) => void;
  disabled?: boolean;
}) {
  const { data: options } = usePlatformOptions();
  const usable = (options ?? []).filter((o) => o.usable);
  // sàn đang chọn nhưng chưa kết nối vẫn hiện để chị bỏ chọn được
  const stale = value.filter((p) => !usable.some((o) => o.platform === p));
  const shown = [...usable.map((o) => ({ platform: o.platform, label: o.label, ok: true })), ...stale.map((p) => ({ platform: p, label: platformLabel(p), ok: false }))];

  function toggle(p: string) {
    const on = value.includes(p);
    if (on && value.length <= 1) return;
    onChange(on ? value.filter((x) => x !== p) : [...value, p]);
  }

  return (
    <div className="flex flex-col gap-1.5" role="group" aria-label="Tìm trên">
      <ChipRow className="md:flex-wrap">
        <span className="flex h-9 shrink-0 items-center text-[13px] text-ink-2">Tìm trên</span>
        <Chip selected={!manual} disabled={disabled} onClick={() => manual && onChange(null)} title="AI chọn sàn theo xuất xứ chị dặn">
          Tự động
        </Chip>
        {shown.map((o) => {
          const on = value.includes(o.platform);
          return (
            <Chip
              key={o.platform}
              selected={on}
              disabled={disabled}
              className={manual ? undefined : on ? "border-ink-3 bg-ink-3" : undefined}
              aria-label={o.ok ? o.label : `${o.label} (chưa kết nối)`}
              title={on && value.length <= 1 ? "Cần ít nhất một sàn" : o.ok ? undefined : "Chưa kết nối ở Cài đặt → Nguồn hàng, lượt tìm sẽ bỏ qua"}
              onClick={() => toggle(o.platform)}
            >
              {o.label}
              {o.ok ? null : <span className="text-[12px] opacity-70">· chưa kết nối</span>}
            </Chip>
          );
        })}
      </ChipRow>
    </div>
  );
}
