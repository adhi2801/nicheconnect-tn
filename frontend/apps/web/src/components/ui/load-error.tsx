"use client";

import { useState } from "react";
import { ButtonLink } from "./button";
import { Notice } from "./notice";
import { RetryButton } from "./retry-button";
import { ApiError, errorMessageKey } from "@/lib/errors";
import { t } from "@/lib/messages";

type Failed = { error: unknown; isFetching: boolean; refetch: () => unknown };

/** Nothing loaded: what happened and the way out. A new account has no profile yet, and trying again would never help it.
 *  Shown until the query has data: asking again clears the query's own error, so the last one is kept while it tries. */
export function LoadError({ query, title }: { query: Failed; title?: string }) {
  const [last, setLast] = useState(query.error);
  if (query.error && query.error !== last) setLast(query.error);
  const error = query.error ?? last;
  if (error instanceof ApiError && error.kind === "no_profile") {
    return (
      <Notice action={<ButtonLink href="/app/onboarding" variant="secondary" className="px-4 text-sm">{t("common.setUpProfile")}</ButtonLink>}>
        <p>{t(errorMessageKey(error))}</p>
      </Notice>
    );
  }
  return (
    <Notice tone="error" action={<RetryButton busy={query.isFetching} onRetry={() => void query.refetch()} />}>
      {title && <p className="font-semibold">{title}</p>}
      <p>{t(errorMessageKey(error))}</p>
      {error instanceof ApiError && error.requestId && <p className="mt-1 font-mono text-xs">{t("common.reference", { id: error.requestId })}</p>}
    </Notice>
  );
}
