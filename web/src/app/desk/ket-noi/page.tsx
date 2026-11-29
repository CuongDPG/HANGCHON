import { Suspense } from "react";
import { Skeleton } from "@/components/ui";
import { ConsentScreen } from "@/components/connector/consent-screen";

export const metadata = { title: "Kết nối ứng dụng" };

/** Trang cấp quyền OAuth cho Claude (ngoài khung desk: không menu, tự kiểm đăng nhập). Đọc ?req= → cần <Suspense>. */
export default function DeskConsentPage() {
  return (
    <Suspense fallback={<Skeleton className="m-4 h-80" />}>
      <ConsentScreen />
    </Suspense>
  );
}
