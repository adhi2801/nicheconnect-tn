"use client";

import { useLayoutEffect, useRef } from "react";
import { Button } from "./button";
import { t } from "@/lib/messages";

/** "Try again", which says it is trying, and stays focusable while it does so its new words are read out.
 *  When it goes because the retry worked, the keyboard's place moves to the page, not to nowhere. */
export function RetryButton({ busy, onRetry }: { busy: boolean; onRetry: () => void }) {
  const holder = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const el = holder.current;
    return () => { if (el?.contains(document.activeElement)) document.getElementById("main")?.focus(); };
  }, []);
  return (
    <span ref={holder}>
      <Button variant="secondary" className="px-4 text-sm" aria-disabled={busy || undefined} onClick={() => { if (!busy) onRetry(); }}>{t(busy ? "common.retrying" : "common.retry")}</Button>
    </span>
  );
}
