"use client";

import { Check, CircleAlert, X } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { Brand } from "@/components/layout/brand";
import { Button, ButtonLink, Card, EmptyState, SectionLabel, Skeleton } from "@/components/ui";
import { useSession } from "@/lib/api/auth";
import { useConsentDecision, useConsentRequest } from "@/lib/api/connector";

export const CONSENT_PATH = "/desk/ket-noi";

/**
 * Trang cấp quyền OAuth: Claude (hoặc ứng dụng MCP khác) chuyển chị tới đây sau khi bấm «Kết nối».
 * Chị đăng nhập bàn làm việc như thường, xem ứng dụng xin làm gì rồi bấm Cho phép / Từ chối; trình duyệt quay về
 * ứng dụng kèm mã (hoặc lời từ chối). Ngoài khung desk (không menu), như cửa sổ «Gửi sang Hàng Chọn».
 */
export function ConsentScreen() {
  const req = useSearchParams().get("req");
  const { status } = useSession();
  const request = useConsentRequest(req, status === "authenticated");
  const decide = useConsentDecision();
  const [leaving, setLeaving] = useState(false);
  const next = `${CONSENT_PATH}?req=${encodeURIComponent(req ?? "")}`;

  function choose(allow: boolean) {
    if (!req) return;
    decide.mutate(
      { req, allow },
      {
        onSuccess: (res) => {
          setLeaving(true);
          window.location.assign(res.redirect_url);
        },
      },
    );
  }

  const r = request.data;
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col gap-4 px-4 py-8">
      <div className="flex justify-center">
        <Brand sub="Bàn làm việc" />
      </div>
      {!req ? (
        <EmptyState tone="error" title="Thiếu yêu cầu kết nối" description="Chị mở lại từ nút «Kết nối» trong Claude nhé." />
      ) : status === "loading" || (status === "authenticated" && request.isPending) ? (
        <Skeleton className="h-80 w-full" />
      ) : status === "unauthenticated" ? (
        <EmptyState
          title="Chị đăng nhập bàn làm việc trước nhé"
          description="Sau khi đăng nhập, chị quay lại đây để cho phép kết nối."
          action={<ButtonLink href={`/desk/dang-nhap?next=${encodeURIComponent(next)}`}>Đăng nhập</ButtonLink>}
        />
      ) : status === "error" ? (
        <EmptyState tone="error" title="Chưa kết nối được máy chủ" />
      ) : request.isError || !r ? (
        <EmptyState tone="error" title="Yêu cầu kết nối không dùng được" description={request.error?.message} />
      ) : (
        <Card className="flex flex-col gap-4">
          <div>
            <h1 className="text-[22px] leading-tight font-bold">Cho {r.client_name} truy cập Hàng Chọn?</h1>
            <p className="mt-1.5 text-[14px] text-ink-2">
              Ứng dụng sẽ làm việc thay tài khoản <span className="font-semibold text-ink">{r.user_name}</span>
              {r.role === "owner" ? " (chủ cửa hàng)" : " (người phụ giúp)"}. Xong, chị quay về{" "}
              <span className="font-semibold text-ink">{r.redirect_host}</span>.
            </p>
          </div>
          {r.loopback ? (
            <p role="alert" className="flex items-start gap-2 rounded-md bg-seal-wash px-3 py-2.5 text-[13.5px] text-seal">
              <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
              Ứng dụng này chạy trên máy tính ({r.redirect_host}), vd Claude Code. Chỉ cho phép nếu chị vừa tự bấm kết nối
              trên máy của mình.
            </p>
          ) : null}
          <section className="flex flex-col gap-2" aria-label="Được làm">
            <SectionLabel>Được làm</SectionLabel>
            <ul className="flex flex-col gap-1.5 text-[14px]">
              {r.can.map((c) => (
                <li key={c} className="flex gap-2">
                  <Check className="mt-0.5 size-4 shrink-0 text-accent" aria-hidden />
                  {c}
                </li>
              ))}
            </ul>
          </section>
          <section className="flex flex-col gap-2" aria-label="Không làm">
            <SectionLabel>Giới hạn</SectionLabel>
            <ul className="flex flex-col gap-1.5 text-[14px] text-ink-2">
              {r.limits.map((c) => (
                <li key={c} className="flex gap-2">
                  <X className="mt-0.5 size-4 shrink-0" aria-hidden />
                  {c}
                </li>
              ))}
            </ul>
          </section>
          {decide.error ? <p className="text-[13.5px] text-seal">{decide.error.message}</p> : null}
          <div className="flex gap-2">
            <Button block size="lg" onClick={() => choose(true)} loading={decide.isPending && decide.variables?.allow} disabled={leaving}>
              Cho phép
            </Button>
            <Button block size="lg" variant="secondary" onClick={() => choose(false)} disabled={leaving || decide.isPending}>
              Từ chối
            </Button>
          </div>
        </Card>
      )}
    </main>
  );
}
