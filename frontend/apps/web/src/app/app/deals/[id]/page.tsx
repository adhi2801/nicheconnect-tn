"use client";

import { useParams } from "next/navigation";
import { DealView } from "@/components/deal/deal-view";
import { ButtonLink } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { LoadError } from "@/components/ui/load-error";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/errors";
import { t } from "@/lib/app-messages";
import { useDealPage } from "@/lib/queries";
import { useSession } from "@/lib/use-session";

// One deal (screen-plan C7 and B10, D-212): the page every "open the deal" link leads to, for both sides. Four reads in parallel; a
// dispute's timeline is read only when the memo says one is open.
export default function DealPage() {
  const { id } = useParams<{ id: string }>();
  const session = useSession();
  const role = session.status === "signedIn" ? session.session.role : "creator";
  const { memo, payment, proof, record } = useDealPage(id);

  if (memo.isPending) {
    return (
      <div aria-busy="true" aria-label={t("common.loading")} className="grid gap-5">
        <Skeleton className="h-6 w-32" /><Skeleton className="h-14 w-3/4" />
        <div className="grid gap-4 lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]"><Skeleton className="h-80 rounded-[2rem]" /><Skeleton className="h-64 rounded-[2rem]" /></div>
      </div>
    );
  }
  if (memo.isError) {
    if (memo.error instanceof ApiError && (memo.error.kind === "not_found" || memo.error.kind === "withheld")) {
      return (
        <Card className="mx-auto grid max-w-lg gap-4 p-8">
          <h1 className="font-display text-2xl font-semibold tracking-tight">{t("deal.notFound.title")}</h1>
          <p className="text-[15px] leading-6 text-muted">{t("deal.notFound.body")}</p>
          <ButtonLink href="/app/deals" variant="secondary" className="justify-self-start">{t("deal.back")}</ButtonLink>
        </Card>
      );
    }
    return <LoadError title={t("deal.error")} error={memo.error} onRetry={() => void memo.refetch()} />;
  }
  return <DealView memo={memo.data} role={role} payment={payment} proof={proof} record={record} />;
}
