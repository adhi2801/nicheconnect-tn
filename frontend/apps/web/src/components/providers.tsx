"use client";

import { useEffect, useState, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { retryDelayMs, shouldRetry } from "@/lib/errors";
import { getSessionState, subscribeToSession } from "@/lib/session";

export function Providers({ children }: { children: ReactNode }) {
  // networkMode "always": the library's default holds a call back while the device is offline, so a screen opened offline showed its
  // skeleton for ever. Asked anyway, it fails at once and the screen says so (frontend.md section 5). It asks again on reconnecting.
  const [client] = useState(() => new QueryClient({ defaultOptions: { queries: { networkMode: "always", refetchOnReconnect: true, staleTime: 15_000, refetchOnWindowFocus: true, retry: shouldRetry, retryDelay: (_failures, error) => retryDelayMs(error) } } }));
  // Nothing sensitive stays cached once the person signs out (docs/standards/frontend.md section 9).
  useEffect(() => subscribeToSession(() => { if (getSessionState().status !== "signedIn") client.clear(); }), [client]);
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
