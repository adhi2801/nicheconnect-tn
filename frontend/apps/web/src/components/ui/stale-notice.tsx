import { Notice } from "./notice";
import { RetryButton } from "./retry-button";
import { errorMessageKey } from "@/lib/errors";
import { t } from "@/lib/messages";

type Loaded = { data: unknown; error: unknown; isError: boolean; isFetching: boolean; errorUpdateCount: number; refetch: () => unknown };

/** A refresh failed over something already loaded: what is on screen stays, and this says it may be old (frontend.md section 5).
 *  Given every query the page shows, it speaks once for all of them, and asks again only for those that failed. */
export function StaleNotice({ of }: { of: Loaded[] }) {
  const stale = of.filter((q) => q.isError && q.data !== undefined);
  if (stale.length === 0) return null;
  return (
    <Notice tone="error" action={<RetryButton busy={stale.some((q) => q.isFetching)} onRetry={() => { for (const q of stale) void q.refetch(); }} />}>
      {/* A new failure is new text, so a screen reader says it again. */}
      <div key={stale.reduce((sum, q) => sum + q.errorUpdateCount, 0)}>
        <p className="font-semibold">{t("common.stale")}</p>
        <p>{t(errorMessageKey(stale[0].error))}</p>
      </div>
    </Notice>
  );
}
