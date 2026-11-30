"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { useEffect } from "react";
import { useMarkSeen } from "@/lib/api/control";
import { seenFor } from "@/lib/seen-routes";

/** Mở trang đích của một ô «Hôm nay» → ghi mốc «đã xem» ở máy chủ (mỗi lần vào trang một lần). Đặt trong <Suspense>. */
export function SeenTracker({ enabled }: { enabled: boolean }) {
  const seen = seenFor(usePathname(), useSearchParams().get("tab"));
  const { mutate } = useMarkSeen();
  useEffect(() => {
    if (enabled && seen) mutate(seen);
  }, [enabled, seen, mutate]);
  return null;
}
