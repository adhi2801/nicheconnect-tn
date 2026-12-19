"use client";

import Link from "next/link";
import { Button } from "@/components/ui/button";
import { ChevronRightIcon } from "@/components/ui/icons";
import { Card } from "@/components/ui/card";
import { initials } from "@/lib/format";
import { t } from "@/lib/messages";
import { useProfile } from "@/lib/queries";
import { signOut } from "@/lib/session";
import { useSession } from "@/lib/use-session";

// The start of the account screen (frontend/design/screen-plan.md C14). Only signing out exists so far.
export default function MePage() {
  const state = useSession();
  const role = state.status === "signedIn" ? state.session.role : "creator";
  const profile = useProfile(role);
  const name = profile.data?.found ? profile.data.name : null;
  return (
    <Card className="mx-auto grid max-w-lg gap-6 p-8">
      <div className="flex items-center gap-4">
        <span aria-hidden className="grid size-14 place-items-center rounded-full bg-ink font-display text-lg font-semibold text-on-accent">{name ? initials(name) : ""}</span>
        <div className="min-w-0">
          <h1 className="truncate font-display text-2xl font-semibold tracking-tight">{name ?? t("me.title")}</h1>
          <p className="text-sm text-muted">{t("me.signedInAs", { role })}</p>
        </div>
      </div>
      {/* Record is not a phone tab (HD-025), so it is reached from here until the Me sheet (HD-030) is built. */}
      <Link href="/app/record" className="t-base flex min-h-14 items-center gap-3 rounded-2xl border border-line px-4 hover:bg-sunk">
        <span className="grid flex-1 gap-0.5">
          <span className="text-[15px] font-semibold leading-[1.2]">{t("me.record")}</span>
          <span className="text-footnote text-muted">{t("me.recordHint")}</span>
        </span>
        <ChevronRightIcon aria-hidden width={20} height={20} className="text-muted" />
      </Link>
      <Button variant="secondary" onClick={() => void signOut()}>{t("me.signOut")}</Button>
    </Card>
  );
}
