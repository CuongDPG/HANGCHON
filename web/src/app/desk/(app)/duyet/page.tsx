import { Suspense } from "react";
import { ApprovalsScreen } from "@/components/control/approvals-screen";
import { DeskPageFallback } from "@/components/desk/desk-page-fallback";
import { REMINDER_SECTIONS } from "@/lib/desk-sections";

export const metadata = { title: "Chờ duyệt" };

export default function DeskApprovalsPage() {
  return (
    <Suspense fallback={<DeskPageFallback sections={REMINDER_SECTIONS} active="approvals" rows={4} />}>
      <ApprovalsScreen />
    </Suspense>
  );
}
