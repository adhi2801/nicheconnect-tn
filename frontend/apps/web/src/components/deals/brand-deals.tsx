"use client";

import Link from "next/link";
import { useState } from "react";
import { Initials } from "@/components/ui/initials";
import { Kolam } from "@/components/today/kolam";
import { ButtonLink, buttonClasses } from "@/components/ui/button";
import { ChevronDownIcon, ChevronRightIcon } from "@/components/ui/icons";
import { LoadError } from "@/components/ui/load-error";
import { Notice } from "@/components/ui/notice";
import { Pill } from "@/components/ui/pill";
import { RetryButton } from "@/components/ui/retry-button";
import { Reveal } from "@/components/ui/reveal";
import { Skeleton } from "@/components/ui/skeleton";
import { StaleNotice } from "@/components/ui/stale-notice";
import { campaignsOf, closedCount, groupsOf, todosOf, type CampaignOption, type Group, type Row, type Todo } from "@/lib/brand-deals";
import { formatDayMonth, formatPaise } from "@/lib/format";
import { tb } from "@/lib/brand-deals-messages";
import { t } from "@/lib/messages";
import { useAttention, useDeals } from "@/lib/queries";

// Brand: Deals, from Figma (file "Colyv", page "Colyv · Brands", frame 300:1095; phone 335:1581), HD-012:
// what needs the brand first, in plain sentences with one button each, then every other deal by campaign.
// Roots (frontend.md 8a): the lattice only on the to-do card, the one place the brand must act, as a kolam
// marks a threshold (TAMIL_DESIGN_ROOTS.md sections 3 and 8); the kolam again on the calm empty state.

// A brand reads each creator by handle (the API's counterparty, D-153). The API may send none.
const handle = (name: string) => (name ? `@${name}` : "");

function todoTitle(todo: Todo): string {
  if (todo.kind === "pay_creator") {
    const name = handle(todo.name) || tb("brandDeals.todo.someoneMid");
    return todo.amountPaise === null ? tb("brandDeals.todo.pay_creator.titleNoAmount", { name }) : tb("brandDeals.todo.pay_creator.title", { name, amount: formatPaise(todo.amountPaise) });
  }
  const name = handle(todo.name) || (todo.kind === "draft_memo" ? tb("brandDeals.todo.someoneMid") : tb("brandDeals.todo.someone"));
  if (todo.kind === "draft_memo" && todo.memoId === null) return tb("brandDeals.todo.draft_memo.titleUnwritten", { name });
  if (todo.kind === "review_proof" && todo.afterDraft) return tb("brandDeals.todo.review_proof.titleAfterDraft", { name });
  return tb(`brandDeals.todo.${todo.kind}.title`, { name });
}

function todoContext(todo: Todo): string {
  const parts = [todo.campaign ?? null, todo.kind === "pay_creator" ? tb("brandDeals.todo.payContext") : todo.amountPaise !== null ? formatPaise(todo.amountPaise) : null];
  return parts.filter(Boolean).join(t("common.dot"));
}

function TodoRow({ todo, first }: { todo: Todo; first: boolean }) {
  return (
    <li className={`grid grid-cols-[40px_minmax(0,1fr)] gap-4 px-4 py-4 sm:px-6 lg:grid-cols-[40px_minmax(0,1fr)_auto] lg:items-center ${first ? "" : "border-t border-line"}`}>
      <Initials name={todo.name} size={40} />
      <div className="grid justify-items-start gap-2 lg:gap-1">
        <p className="text-callout font-semibold">{todoTitle(todo)}</p>
        <p className="text-footnote text-muted">{todoContext(todo)}</p>
        {(todo.due || todo.disputed) && (
          <div className="flex flex-wrap gap-2">
            {todo.due && <Pill tone={todo.due.tone}>{tb(todo.due.key, todo.due.vars)}</Pill>}
            {todo.disputed && <Pill tone="bad">{tb("brandDeals.status.dispute")}</Pill>}
          </div>
        )}
      </div>
      {/* One button: under the words on a phone, at the right on a laptop, 184 px so every label fits on one line (Figma 300:1095, 335:1581). */}
      <ButtonLink href={todo.href} variant="secondary" className="col-start-2 w-full lg:col-start-3 lg:row-start-1 lg:w-[184px] whitespace-nowrap">{todo.kind === "draft_memo" && todo.memoId === null ? tb("brandDeals.todo.draft_memo.buttonUnwritten") : tb(`brandDeals.todo.${todo.kind}.button`)}</ButtonLink>
    </li>
  );
}

/** `below`: a deal further down waits on the brand though no to-do names it yet, so nothing here may count or deny. */
function TodoCard({ todos, failed, retrying, partial, filtered, below, onRetry }: { todos: Todo[]; failed: boolean; retrying: boolean; partial: boolean; filtered: boolean; below: boolean; onRetry: () => void }) {
  const count = todos.length;
  const none = partial ? "brandDeals.todo.nonePartial" : below ? "brandDeals.todo.below" : filtered ? "brandDeals.todo.noneHere" : "brandDeals.todo.none";
  return (
    <section aria-labelledby="todo-title" className="lattice overflow-hidden rounded-3xl border border-line pt-5 lg:pt-6">
      <div className="flex flex-col gap-0.5 px-4 pb-3 sm:px-6 lg:flex-row lg:items-center lg:gap-4">
        <h2 id="todo-title" className="flex-1 font-display text-title-3 lg:text-title-2">
          {failed || below || count === 0 ? tb("brandDeals.todo.heading.unknown") : count === 1 ? tb("brandDeals.todo.heading.one") : tb("brandDeals.todo.heading.other", { count })}
        </h2>
        {count > 0 && <p className="text-caption text-muted">{tb(partial ? "brandDeals.todo.subPartial" : "brandDeals.todo.sub")}</p>}
      </div>
      {failed ? (
        <div className="px-4 pb-5 sm:px-6">
          <Notice tone="error" action={<RetryButton busy={retrying} onRetry={onRetry} />}>
            <p>{tb("brandDeals.error.todos")}</p>
          </Notice>
        </div>
      ) : count === 0 ? (
        <p className="px-4 pb-6 text-callout text-muted sm:px-6">{tb(none)}</p>
      ) : (
        <ul>{todos.map((todo, i) => <TodoRow key={todo.id} todo={todo} first={i === 0} />)}</ul>
      )}
    </section>
  );
}

function RestRow({ row }: { row: Row }) {
  const status = tb(row.statusKey);
  const due = row.daysLate > 0
    ? <span className="font-semibold text-bad">{tb(row.daysLate === 1 ? "brandDeals.due.late.one" : "brandDeals.due.late.other", { days: row.daysLate })}</span>
    : row.dueOn ? tb("brandDeals.rest.due", { date: formatDayMonth(row.dueOn) }) : null;
  const name = handle(row.name) || tb("brandDeals.rest.unnamed");
  return (
    <li>
      <Link href={row.href} className="t-base grid grid-cols-[40px_minmax(0,1fr)_auto_20px] items-center gap-4 border-b border-line py-3.5 pl-4 pr-3 hover:bg-sunk sm:pl-6 sm:pr-6 lg:grid-cols-[40px_minmax(0,1fr)_180px_104px_20px]">
        <Initials name={row.name} size={40} />
        <span className="grid min-w-0 gap-0.5">
          <span className="truncate text-callout font-semibold">{name}</span>
          <span className="text-footnote text-muted">
            {status}
            {due && <span className="block lg:hidden">{due}</span>}
          </span>
          {row.counter && <span className="text-footnote text-ink">{t(row.counter.key, { amount: formatPaise(row.counter.amount) })}</span>}
        </span>
        <span className="hidden text-footnote text-muted lg:block">{row.draft ? <span className="font-semibold text-accent">{tb("brandDeals.rest.finish")}</span> : due}</span>
        <span className="text-right text-callout font-semibold">{row.amountPaise === null ? tb("brandDeals.rest.noFee") : formatPaise(row.amountPaise)}</span>
        <ChevronRightIcon aria-hidden width={20} height={20} className="text-muted" />
        <span className="sr-only">{tb("brandDeals.rest.open", { name })}</span>
      </Link>
    </li>
  );
}

function RestCard({ groups, closed, unsure, cutAt }: { groups: Group[]; closed: number; unsure: boolean; cutAt: number | null }) {
  const calm = !unsure && groups.length > 0 && groups.every((g) => g.rows.every((r) => r.calm));
  return (
    <section aria-labelledby="rest-title" className="overflow-hidden rounded-3xl border border-line bg-surface pt-5">
      <div className="flex flex-col gap-0.5 px-4 pb-4 pt-1 sm:px-6 lg:flex-row lg:items-center lg:gap-4">
        <h2 id="rest-title" className="flex-1 font-display text-title-3 lg:text-title-2">{tb("brandDeals.rest.heading")}</h2>
        {/* "Nothing for you to do" only when the to-dos are known and whole, and no row is late, disputed or waiting on the brand. */}
        <p className="text-caption text-muted">{tb(calm ? "brandDeals.rest.sub" : "brandDeals.rest.subUnsure")}</p>
      </div>
      {groups.map((group) => {
        const count = group.rows.length;
        return (
          <div key={group.id}>
            <h3 className="flex flex-wrap items-baseline justify-between gap-x-4 border-b border-line bg-sunk py-2.5 pl-4 pr-3 text-footnote font-medium text-muted sm:px-6">
              <span className="min-w-0 break-words">{group.title}</span>{" "}
              <span>{count === 1 ? tb("brandDeals.rest.group.one") : tb("brandDeals.rest.group.other", { count })}</span>
            </h3>
            <ul>{group.rows.map((row) => <RestRow key={row.id} row={row} />)}</ul>
          </div>
        );
      })}
      {closed > 0 && <Link href="/app/record" className="t-base flex min-h-14 items-center gap-3 pl-4 pr-3 text-callout hover:bg-sunk sm:px-6">
        <span className="font-semibold">{tb("brandDeals.closed")}</span>
        <span className="flex-1 text-muted">{closed}</span>
        <ChevronRightIcon aria-hidden width={20} height={20} className="text-muted" />
      </Link>}
      {cutAt !== null && <p className="border-t border-line px-4 py-4 text-footnote text-muted sm:px-6">{tb("brandDeals.more", { shown: cutAt })}</p>}
    </section>
  );
}

function CampaignSelect({ value, options, onChange }: { value: string | null; options: CampaignOption[]; onChange: (id: string | null) => void }) {
  return (
    <label className="flex items-center gap-3">
      <span className="text-footnote font-medium text-muted">{tb("brandDeals.show")}</span>
      <span className="relative min-w-0">
        {/* The browser's own select: keyboard, screen reader and the phone's native picker, in the pill's look. */}
        <select
          value={value ?? ""}
          onChange={(e) => onChange(e.target.value || null)}
          className="t-base min-h-12 max-w-full cursor-pointer appearance-none truncate rounded-full border border-line bg-surface py-3 pl-4 pr-10 text-callout font-semibold hover:bg-sunk"
        >
          <option value="">{tb("brandDeals.allCampaigns")}</option>
          {options.map((c) => <option key={c.id} value={c.id}>{c.title}</option>)}
        </select>
        <ChevronDownIcon aria-hidden width={16} height={16} className="pointer-events-none absolute right-3.5 top-1/2 -translate-y-1/2" />
      </span>
    </label>
  );
}

export function BrandDeals() {
  const [chosen, setChosen] = useState<string | null>(null);
  const attention = useAttention();
  const deals = useDeals();
  const all = deals.data?.memos ?? [];
  const items = attention.data?.items ?? [];
  const options = campaignsOf(all, items);
  // A campaign whose last deal has gone after a refresh is no longer a choice, so all campaigns show again.
  const campaignId = options.some((c) => c.id === chosen) ? chosen : null;
  const memos = campaignId === null ? all : all.filter((m) => m.campaign_id === campaignId);
  const todos = todosOf(items, campaignId, all);
  const groups = groupsOf(memos, todos, attention.data?.as_of ?? null);
  const closed = closedCount(memos);
  // Until the to-dos are known and whole, no line may say there is nothing to do.
  const unsure = attention.data === undefined || attention.data.truncated;
  const todoCard = <TodoCard todos={todos} failed={attention.data === undefined} retrying={attention.isFetching} partial={attention.data?.truncated === true} filtered={campaignId !== null} below={groups.some((g) => g.rows.some((r) => r.yours))} onRetry={() => void attention.refetch()} />;

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:gap-6">
      <Reveal>
        <header className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
          <div className="grid gap-2">
            <p className="hidden text-caption uppercase text-muted lg:block">{tb("brandDeals.eyebrow")}</p>
            <h1 className="font-display text-title-1 lg:text-display-s">{tb("brandDeals.title")}</h1>
            <p className="text-callout text-muted lg:text-body">{tb("brandDeals.lede")}</p>
          </div>
          <ButtonLink href="/app/creators" className="order-last w-full lg:order-none lg:w-auto">{tb("brandDeals.hire")}</ButtonLink>
        </header>
      </Reveal>
      {options.length > 1 && <CampaignSelect value={campaignId} options={options} onChange={setChosen} />}

      {/* A later refresh that fails (a dropped connection) keeps what is on screen and says it may be old. */}
      <StaleNotice of={[deals, attention]} />

      {/* The to-dos hold the page back only until they first answer or fail: asking again never hides the deals. */}
      {!deals.isFetched || !attention.isFetched ? (
        <div aria-busy="true" aria-label={t("common.loading")} className="grid gap-4 lg:gap-6">
          <Skeleton className="h-64 rounded-3xl" />
          <Skeleton className="h-96 rounded-3xl" />
        </div>
      ) : deals.data === undefined ? (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:gap-6">
          {/* A payment that is late is late whether or not the deals load. */}
          {todos.length > 0 && todoCard}
          <LoadError query={deals} title={tb("brandDeals.error.title")} />
        </div>
      ) : memos.length === 0 && todos.length === 0 && !unsure ? (
          <section className="grid justify-items-center gap-4 rounded-3xl border border-line bg-surface px-6 py-14 text-center">
            <Kolam />
            <h2 className="font-display text-title-2">{tb("brandDeals.empty.title")}</h2>
            <p className="max-w-[44ch] text-callout text-muted">{tb("brandDeals.empty.body")}</p>
            <Link href="/app/creators" className={buttonClasses("primary")}>{tb("brandDeals.hire")}</Link>
          </section>
      ) : (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:gap-6">
          {todoCard}
          {/* Shown while any deal is open or any has ended, so ended deals never vanish without a trace. */}
          {(groups.length > 0 || closed > 0) && <RestCard groups={groups} closed={closed} unsure={unsure} cutAt={deals.data.more ? all.length : null} />}
        </div>
      )}
    </div>
  );
}
