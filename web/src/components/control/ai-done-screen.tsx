"use client";

import { History, RotateCw } from "lucide-react";
import Link from "next/link";
import { Button, Card, EmptyState, LevelTag, PageHeader, SkeletonList } from "@/components/ui";
import { usePendingCount, useActivity, useToday, type Activity } from "@/lib/api/control";
import { reminderSections } from "@/lib/desk-sections";
import { formatDate, formatWeekday } from "@/lib/format";
import { ActivityItem } from "./activity-screen";

const LOG_HREF = "/desk/tro-giup-ai/nhat-ky";

/** Nhắc việc → «AI đã làm» (i4): việc AI tự làm hôm nay gom theo loại + các việc gần nhất (hoàn tác, mở chi tiết). Nhật ký đủ ở Trợ giúp AI. */
export function AiDoneScreen() {
  const sections = reminderSections(usePendingCount());
  const today = useToday();
  const { data, isPending, error, refetch } = useActivity({ page: 1 });

  const byDay = new Map<string, Activity[]>();
  for (const a of data?.items ?? []) {
    const key = formatDate(a.created_at);
    byDay.set(key, [...(byDay.get(key) ?? []), a]);
  }
  const done = today.data?.ai_done;

  return (
    <div className="flex flex-col gap-4">
      <PageHeader sections={sections} active="ai" />

      <Card tone="soft" className="flex flex-col gap-2">
        <div className="flex items-center justify-between gap-3">
          <LevelTag level="auto">AI đã tự làm hôm nay · {done?.auto_total ?? "…"} việc</LevelTag>
          <Link href={LOG_HREF} className="shrink-0 text-[14px] font-semibold text-accent">
            Xem tất cả →
          </Link>
        </div>
        {done?.groups.length ? (
          <ul className="flex flex-col">
            {done.groups.map((g) => (
              <li key={g.action}>
                <Link
                  href={`${LOG_HREF}?ngay=hom-nay&action=${encodeURIComponent(g.action)}`}
                  className="flex items-baseline justify-between gap-3 py-1.5 text-[15px] hover:text-accent"
                >
                  <span className="min-w-0">{g.label}</span>
                  <span className="shrink-0 font-semibold tabular-nums">{g.count}</span>
                </Link>
              </li>
            ))}
          </ul>
        ) : done ? (
          <p className="text-[14px] text-ink-2">Hôm nay AI chưa tự làm việc nào.</p>
        ) : null}
      </Card>

      {isPending ? (
        <SkeletonList rows={4} />
      ) : error ? (
        <EmptyState
          tone="error"
          title="Chưa tải được việc AI đã làm"
          description={error.message}
          action={
            <Button variant="secondary" icon={<RotateCw className="size-4" />} onClick={() => refetch()}>
              Thử lại
            </Button>
          }
        />
      ) : !data.items.length ? (
        <EmptyState icon={<History />} title="AI chưa làm việc nào" />
      ) : (
        <>
          {[...byDay.entries()].map(([day, items]) => (
            <section key={day} className="flex flex-col gap-2" aria-label={day}>
              <h2 className="font-sans text-[13px] font-semibold text-ink-2">{formatWeekday(items[0].created_at)}</h2>
              <ul className="flex flex-col gap-2">
                {items.map((a) => (
                  <li key={a.id}>
                    <ActivityItem a={a} />
                  </li>
                ))}
              </ul>
            </section>
          ))}
          {data.pages > 1 ? (
            <Link href={LOG_HREF} className="self-start text-[14px] font-semibold text-accent">
              Xem tất cả {data.total} việc →
            </Link>
          ) : null}
        </>
      )}
    </div>
  );
}
