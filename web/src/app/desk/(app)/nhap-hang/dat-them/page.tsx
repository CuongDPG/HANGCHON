import { Suspense } from "react";
import { RestockScreen } from "@/components/supply/restock-screen";
import { DeskPageFallback } from "@/components/desk/desk-page-fallback";

export const metadata = { title: "Đặt thêm hàng" };

/** Đơn nhập bù hàng giữ sẵn (g8). Đọc ?product=&variant= (useSearchParams) nên bọc <Suspense> (cacheComponents). */
export default function DeskRestockPage() {
  return (
    <Suspense fallback={<DeskPageFallback backHref="/desk/nhap-hang?tab=don" />}>
      <RestockScreen />
    </Suspense>
  );
}
