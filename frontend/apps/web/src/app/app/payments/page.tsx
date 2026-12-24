"use client";

import { PaymentsTable } from "@/components/deals/payments-table";
import { StaleNotice } from "@/components/ui/stale-notice";
import { t } from "@/lib/messages";
import { usePayments } from "@/lib/queries";
import { useSession } from "@/lib/use-session";

// Payments: the list that sat under the old Deals board, so neither side loses it while Brand: Payments is built from its Figma
// frame (HD-032, the next page). Facts only, as each side marked them; Colyv never holds the money (CLAUDE.md constraint 1).
// Root: a plain ledger, as the Chettiar merchants kept (TAMIL_DESIGN_ROOTS.md section 8); no pattern and no gold on it.
export default function PaymentsPage() {
  const state = useSession();
  const payments = usePayments();
  const role = state.status === "signedIn" ? state.session.role : "creator";
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:gap-6">
      <header className="grid gap-2">
        <h1 className="font-display text-title-1 lg:text-display-s">{t("deals.payments.title")}</h1>
        <p className="text-callout text-muted lg:text-body">{t("deals.payments.lede")}</p>
      </header>
      <StaleNotice of={[payments]} />
      <PaymentsTable role={role} page />
    </div>
  );
}
