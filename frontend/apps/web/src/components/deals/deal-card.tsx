import Link from "next/link";
import { ArrowUpRightIcon, UserIcon } from "@/components/ui/icons";
import { Pill } from "@/components/ui/pill";
import { amountOf, counterNote, moveOf, type Memo, type Who } from "@/lib/deals";
import { formatDayMonth, formatPaise, initials } from "@/lib/format";
import { t } from "@/lib/messages";
import type { Role } from "@/lib/session";

/** One deal. Where it is the person's move the card is dark, so what needs them stands out across the whole board.
 *  A `preview` (the landing page's example board) is the same card, linking nowhere. */
export function DealCard({ memo, who, role, preview = false }: { memo: Memo; who: Who; role: Role; preview?: boolean }) {
  const move = moveOf(memo, role);
  const yours = move === "yours";
  const amount = amountOf(memo);
  const counter = counterNote(memo);
  // Muted text stays at 7:1 on the hover background too (bg-line is darker than bg-sunk): it turns full ink on hover.
  const muted = preview ? "text-muted" : "text-muted group-hover:text-ink";
  const name = who.name;
  const tone = yours ? "on-dark bg-ink text-on-accent" : preview ? "bg-sunk" : "bg-sunk hover:bg-line";
  const className = `t-base group grid gap-3 rounded-2xl p-3.5 ${preview ? "" : "hover:-translate-y-0.5"} ${tone}`;
  const body = (
    <>
      <div className="flex items-start gap-3">
        <span aria-hidden className={`grid size-9 shrink-0 place-items-center rounded-full text-[12px] font-semibold ${yours ? "bg-highlight text-on-highlight" : "bg-accent text-on-accent"}`}>{name ? initials(name) : <UserIcon width={16} height={16} />}</span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold">{name ?? t("deals.card.someone")}</p>
          <p className={`truncate text-xs ${yours ? "text-on-accent/75" : muted}`}>{who.title ?? t("deals.card.untitled")}</p>
        </div>
        {yours && !preview && <span aria-hidden className="grid size-7 shrink-0 place-items-center rounded-full bg-white/15"><ArrowUpRightIcon width={14} height={14} /></span>}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="grid">
          <span className="font-display text-lg font-semibold tabular-nums">{amount === null ? "" : formatPaise(amount)}</span>
          {counter && <span className={`text-xs tabular-nums ${yours ? "text-on-accent/75" : muted}`}>{t(counter.key, { amount: formatPaise(counter.amount) })}</span>}
        </span>
        {memo.content_due_on && <Pill tone="neutral">{t("deals.card.due", { date: formatDayMonth(memo.content_due_on) })}</Pill>}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className={`inline-flex items-center gap-1.5 font-semibold ${yours ? "text-highlight" : muted}`}>
          {yours && <span aria-hidden className="size-1.5 rounded-full bg-highlight-deep" />}
          {move === "yours" ? t("deals.yourMove") : move === "theirs" ? t(memo.waiting_on === "brand" ? "deals.waitingOn.brand" : "deals.waitingOn.creator") : t(move === "open" ? "deals.notSettled" : "deals.ended")}
        </span>
        {memo.has_open_dispute && <Pill tone="bad">{t("deals.dispute")}</Pill>}
      </div>
    </>
  );
  if (preview) return <div className={className}>{body}</div>;
  return (
    // No aria-label: it would replace the card's words, so a screen reader would hear the title and
    // name but never the amount, the due date or whose move it is (WCAG 2.5.3, label in name).
    <Link href={`/app/deals/${memo.id}`} className={className}>
      {body}
    </Link>
  );
}
