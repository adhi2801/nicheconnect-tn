"use client";

import Link from "next/link";
import { MissionTracker } from "@/components/deal/mission-tracker";
import { Sheet } from "@/components/ui/sheet";
import { amountOf, type Memo } from "@/lib/deals";
import { formatPaise } from "@/lib/format";
import { t } from "@/lib/app-messages";
import { useDealPage } from "@/lib/queries";
import type { Role } from "@/lib/session";

function Body({ memo, role }: { memo: Memo; role: Role }) {
  // The list's memo shows the mission at once; the work, payment and record arrive and fill in the checkpoints they decide.
  const deal = useDealPage(memo.id, memo);
  const amount = amountOf(memo);
  return (
    <div className="grid gap-5">
      <p className="-mt-2 text-[15px] text-muted">{t("deal.with", { name: memo.counterparty_name ?? t("deals.card.someone") })}{amount !== null ? ` · ${formatPaise(amount)}` : ""}</p>
      <MissionTracker memo={deal.memo.data ?? memo} role={role} proofs={deal.proof.data} payment={deal.payment.data} record={deal.record.data} recordFailed={deal.record.isError} />
      <Link href={`/app/deals/${memo.id}`} className="t-base inline-flex min-h-12 items-center justify-center justify-self-start rounded-full border border-line-strong px-6 text-[15px] font-semibold hover:bg-sunk">{t("mission.openFull")}</Link>
    </div>
  );
}

/** A deal's mission in a drawer over the Deals page (HD-011): slides in from the right on a laptop, up from the bottom on a phone. */
export function MissionDrawer({ memo, role, onClose }: { memo: Memo | null; role: Role; onClose: () => void }) {
  return (
    <Sheet side="right" open={!!memo} onClose={onClose} title={memo ? memo.campaign_title ?? t("deals.card.untitled") : ""}>
      {memo && <Body memo={memo} role={role} />}
    </Sheet>
  );
}
