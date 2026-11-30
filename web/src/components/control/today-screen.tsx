"use client";

import { Gauge, RotateCw } from "lucide-react";
import Link from "next/link";
import { Button, Card, EmptyState, PageHeader, Skeleton, StatTile } from "@/components/ui";
import { usePendingCount, useToday, type Stat } from "@/lib/api/control";
import { reminderSections } from "@/lib/desk-sections";
import { formatNumber, formatVndCompact } from "@/lib/format";

const GRID = "grid grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6";

function statValue(s: Stat): string {
  if (typeof s.value === "string") return s.value;
  if (s.format === "vnd") return formatVndCompact(s.value);
  if (s.format === "percent") return `${formatNumber(s.value)}%`;
  return formatNumber(s.value);
}

function fresh(s: Stat): number | "dot" | undefined {
  if (!s.new) return undefined;
  return s.new_dot ? "dot" : s.new;
}

/** Nhắc việc → «Hôm nay» (i1): các ô số liệu của mọi khu, mỗi ô mở nơi chứa dữ liệu và mang dấu việc mới từ lần chị xem. */
export function TodayScreen() {
  const { data, isPending, error, refetch, isRefetching } = useToday();
  const sections = reminderSections(usePendingCount());

  if (isPending) {
    return (
      <div className="flex flex-col gap-4">
        <PageHeader sections={sections} active="today" />
        <div className={GRID} role="status" aria-label="Đang tải">
          {Array.from({ length: 8 }, (_, i) => (
            <Skeleton key={i} className="h-[74px] w-full" />
          ))}
        </div>
      </div>
    );
  }
  if (error) {
    return (
      <div className="flex flex-col gap-4">
        <PageHeader sections={sections} active="today" />
        <EmptyState
          tone="error"
          title="Chưa tải được màn hình Hôm nay"
          description={error.message}
          action={
            <Button variant="secondary" icon={<RotateCw className="size-4" />} loading={isRefetching} onClick={() => refetch()}>
              Thử lại
            </Button>
          }
        />
      </div>
    );
  }

  const cost = data.ai_cost;
  const costWarn = cost.budget_vnd > 0 && cost.used_pct >= 80;

  return (
    <div className="flex flex-col gap-4">
      <PageHeader sections={sections} active="today" />

      <section aria-label="Số liệu" className={GRID}>
        {data.stats.map((s) => (
          <StatTile key={s.key} value={statValue(s)} label={s.label} hint={s.hint ?? undefined} href={s.href ?? undefined} fresh={fresh(s)} />
        ))}
      </section>

      {costWarn ? (
        <Card tone={cost.used_pct >= 100 ? "danger" : "accent"} className="flex items-start gap-3">
          <Gauge className="mt-0.5 size-5 shrink-0 text-review" aria-hidden />
          <div className="min-w-0 flex-1 text-[14px]">
            <p className="font-semibold">
              {cost.used_pct >= 100 ? "AI đã chạm trần chi phí tháng này" : `Chi phí AI đã dùng ${formatNumber(cost.used_pct)}% trần tháng`}
            </p>
            <p className="text-ink-2">
              {formatVndCompact(cost.spent_vnd)} / {formatVndCompact(cost.budget_vnd)}.{" "}
              <Link href="/desk/tro-giup-ai/chi-phi" className="font-semibold text-accent">
                Xem chi tiết →
              </Link>
            </p>
          </div>
        </Card>
      ) : null}
    </div>
  );
}
