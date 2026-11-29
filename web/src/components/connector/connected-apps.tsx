"use client";

import { Button, Card, DateTime, SectionLabel, SkeletonList, notifySuccess, useConfirm } from "@/components/ui";
import { useConnectedApps, useRevokeApp, type ConnectedApp } from "@/lib/api/connector";

/** Cài đặt → Tài khoản: ứng dụng đã được cho phép truy cập (Claude qua MCP), thu hồi được từng cái. */
export function ConnectedAppsSection() {
  const apps = useConnectedApps();
  const revoke = useRevokeApp();
  const confirm = useConfirm();

  async function onRevoke(a: ConnectedApp) {
    const ok = await confirm({
      title: `Thu hồi ${a.client_name}?`,
      message: "Ứng dụng sẽ mất quyền truy cập ngay. Muốn dùng lại, chị kết nối lại từ ứng dụng đó.",
      confirmLabel: "Thu hồi",
      tone: "danger",
    });
    if (!ok) return;
    await revoke.mutateAsync(a.id);
    notifySuccess(`Đã thu hồi ${a.client_name}`);
  }

  const list = apps.data ?? [];
  return (
    <section className="flex flex-col gap-3" aria-label="Ứng dụng đã kết nối">
      <SectionLabel>Ứng dụng đã kết nối</SectionLabel>
      {apps.isPending ? (
        <SkeletonList rows={1} />
      ) : list.length === 0 ? (
        <p className="-mt-1 text-[13px] text-ink-2">
          Chưa có ứng dụng nào. Muốn trò chuyện với Hàng Chọn trong Claude: thêm kết nối tuỳ chỉnh với địa chỉ{" "}
          <span className="font-mono break-all">https://hangchon.vn/api/mcp</span>.
        </p>
      ) : (
        <Card flush>
          <ul className="divide-y divide-line">
            {list.map((a) => (
              <li key={a.id} aria-label={a.client_name} className="flex items-center gap-3 px-4 py-3">
                <div className="min-w-0 flex-1">
                  <p className="truncate font-semibold">{a.client_name}</p>
                  <p className="text-[12.5px] text-ink-2">
                    {a.mine ? "" : `${a.user_name} · `}
                    {a.redirect_host ? `${a.redirect_host} · ` : ""}
                    kết nối <DateTime value={a.created_at} />
                    {a.last_used_at ? (
                      <>
                        {" "}
                        · dùng gần nhất <DateTime value={a.last_used_at} format="relative" />
                      </>
                    ) : null}
                  </p>
                </div>
                <Button size="sm" variant="secondary" onClick={() => onRevoke(a)} loading={revoke.isPending && revoke.variables === a.id}>
                  Thu hồi
                </Button>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </section>
  );
}
