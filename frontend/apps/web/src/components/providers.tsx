"use client";

import { useEffect, useState, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { retryDelayMs, shouldRetry } from "@/lib/errors";
import { getSessionState, subscribeToSession } from "@/lib/session";

export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(() => new QueryClient({ defaultOptions: { queries: { staleTime: 15_000, refetchOnWindowFocus: true, retry: shouldRetry, retryDelay: (_failures, error) => retryDelayMs(error) } } }));
  // Nothing sensitive stays cached once the person signs out (docs/standards/frontend.md section 9), nor once a different account is
  // signed in. Defensive: today a different account can only arrive after a sign-out (the sign-in page sends anyone signed in to /app),
  // which already clears; if that ever changes, signed in to signed in as someone else still leaves nothing behind (review finding L5).
  useEffect(() => {
    let account: string | null = null;
    return subscribeToSession(() => {
      const state = getSessionState();
      const now = state.status === "signedIn" ? state.session.accountId : null;
      if (state.status !== "signedIn" || (account !== null && now !== account)) client.clear();
      account = now;
    });
  }, [client]);
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
