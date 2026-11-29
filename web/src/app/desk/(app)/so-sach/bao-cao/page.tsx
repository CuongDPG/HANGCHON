import { Suspense } from "react";
import { ReportScreen } from "@/components/finance/report-screen";
import { DeskPageFallback } from "@/components/desk/desk-page-fallback";
import { BOOKS_SECTIONS } from "@/lib/desk-sections";

export const metadata = { title: "Báo cáo tuần" };

export default function DeskReportsPage() {
  return (
    <Suspense fallback={<DeskPageFallback sections={BOOKS_SECTIONS} active="bao-cao" />}>
      <ReportScreen />
    </Suspense>
  );
}
