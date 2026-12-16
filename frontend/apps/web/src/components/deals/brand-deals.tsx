"use client";

import Link from "next/link";
import { useState } from "react";
import { Initials } from "@/components/ui/initials";
import { Kolam } from "@/components/today/kolam";
import { Button, ButtonLink, buttonClasses } from "@/components/ui/button";
import { ChevronDownIcon, ChevronRightIcon } from "@/components/ui/icons";
import { Notice } from "@/components/ui/notice";
import { Pill } from "@/components/ui/pill";
import { Reveal } from "@/components/ui/reveal";
import { Skeleton } from "@/components/ui/skeleton";
import { closedCount, groupsOf, todosOf, type Group, type Row, type Todo } from "@/lib/brand-deals";
import { errorMessageKey } from "@/lib/errors";
import { formatDayMonth, formatPaise } from "@/lib/format";
import { tb, type BrandDealsKey } from "@/lib/brand-deals-messages";
import { t } from "@/lib/messages";
import { useAttention, useDeals, useMyCampaigns } from "@/lib/queries";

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
  return tb(`brandDeals.todo.${todo.kind}.title` as BrandDealsKey, { name });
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
        <p className="text-[15px] font-semibold leading-[1.2]">{todoTitle(todo)}</p>
        <p className="text-footnote text-muted">{todoContext(todo)}</p>
        {todo.due && <Pill tone={todo.due.tone}>{tb(todo.due.key, todo.due.vars)}</Pill>}
      </div>
      {/* One button: under the words on a phone, at the right on a laptop, 184 px so every label fits on one line (Figma 300:1095, 335:1581). */}
      <ButtonLink href={todo.href} variant="secondary" className="col-start-2 w-full lg:col-start-3 lg:row-start-1 lg:w-[184px] whitespace-nowrap">{tb(`brandDeals.todo.${todo.kind}.button` as BrandDealsKey)}</ButtonLink>
    </li>
  );
}

function TodoCard({ todos, failed, partial, onRetry }: { todos: Todo[]; failed: boolean; partial: boolean; onRetry: () => void }) {
  const count = todos.length;
  return (
    <section aria-labelledby="todo-title" className="lattice overflow-hidden rounded-3xl border border-line pt-5 lg:pt-6">
      <div className="flex flex-col gap-0.5 px-4 pb-3 sm:px-6 lg:flex-row lg:items-center lg:gap-4">
        <h2 id="todo-title" className="flex-1 font-display text-[20px] font-medium leading-[1.2] tracking-[-0.015em] lg:text-[24px]">
          {failed || (partial && count === 0) ? tb("brandDeals.todo.heading.unknown") : count === 1 ? tb("brandDeals.todo.heading.one") : tb("brandDeals.todo.heading.other", { count })}
        </h2>
        {count > 0 && <p className="text-caption text-muted">{tb(partial ? "brandDeals.todo.subPartial" : "brandDeals.todo.sub")}</p>}
      </div>
      {failed ? (
        <div className="px-4 pb-5 sm:px-6">
          <Notice tone="error" action={<Button variant="secondary" className="px-4 text-sm" onClick={onRetry}>{t("common.retry")}</Button>}>
            <p>{tb("brandDeals.error.todos")}</p>
          </Notice>
        </div>
      ) : count === 0 ? (
        <p className="px-4 pb-6 text-[15px] leading-[1.5] text-muted sm:px-6">{tb(partial ? "brandDeals.todo.subPartial" : "brandDeals.todo.none")}</p>
      ) : (
        <ul>{todos.map((todo, i) => <TodoRow key={todo.id} todo={todo} first={i === 0} />)}</ul>
      )}
    </section>
  );
}

function RestRow({ row }: { row: Row }) {
  const status = tb(row.statusKey);
  const due = row.dueOn ? tb("brandDeals.rest.due", { date: formatDayMonth(row.dueOn) }) : null;
  const name = handle(row.name) || tb("brandDeals.rest.unnamed");
  return (
    <li>
      <Link href={row.href} className="t-base grid grid-cols-[40px_minmax(0,1fr)_auto_20px] items-center gap-4 border-b border-line py-3.5 pl-4 pr-3 hover:bg-sunk sm:pl-6 sm:pr-6 lg:grid-cols-[40px_minmax(0,1fr)_180px_104px_20px]">
        <Initials name={row.name} size={40} />
        <span className="grid min-w-0 gap-0.5">
          <span className="truncate text-[15px] font-semibold leading-[1.2]">{name}</span>
          <span className="text-footnote text-muted">
            {status}
            {due && <span className="lg:hidden">{tb("brandDeals.rest.dueInline", { date: due })}</span>}
          </span>
          {row.counter && <span className="text-footnote text-ink">{t(row.counter.key, { amount: formatPaise(row.counter.amount) })}</span>}
        </span>
        <span className="hidden text-footnote text-muted lg:block">{row.draft ? <span className="font-semibold text-accent">{tb("brandDeals.rest.finish")}</span> : due}</span>
        <span className="text-right text-[15px] font-semibold leading-[1.2]">{row.amountPaise === null ? tb("brandDeals.rest.noFee") : formatPaise(row.amountPaise)}</span>
        <ChevronRightIcon aria-hidden width={20} height={20} className="text-muted" />
        <span className="sr-only">{tb("brandDeals.rest.open", { name })}</span>
      </Link>
    </li>
  );
}

function RestCard({ groups, closed, unsure }: { groups: Group[]; closed: number; unsure: boolean }) {
  return (
    <section aria-labelledby="rest-title" className="overflow-hidden rounded-3xl border border-line bg-surface pt-5">
      <div className="flex flex-col gap-0.5 px-4 pb-4 pt-1 sm:px-6 lg:flex-row lg:items-center lg:gap-4">
        <h2 id="rest-title" className="flex-1 font-display text-[20px] font-medium leading-[1.2] tracking-[-0.015em] lg:text-[24px]">{tb("brandDeals.rest.heading")}</h2>
        {/* "Nothing for you to do" only when the to-dos are known and whole. */}
        <p className="text-caption text-muted">{tb(unsure ? "brandDeals.rest.subUnsure" : "brandDeals.rest.sub")}</p>
      </div>
      {groups.map((group) => {
        const label = group.campaign ?? tb("brandDeals.rest.noCampaign");
        const count = group.rows.length;
        return (
          <div key={group.campaign === null ? "\u0000none" : `c:${group.campaign}`}>
            <h3 className="border-b border-line bg-sunk py-2.5 pl-4 pr-3 text-[13px] font-medium leading-[1.333] text-muted sm:px-6">
              {count === 1 ? tb("brandDeals.rest.group.one", { campaign: label }) : tb("brandDeals.rest.group.other", { campaign: label, count })}
            </h3>
            <ul>{group.rows.map((row) => <RestRow key={row.id} row={row} />)}</ul>
          </div>
        );
      })}
      {closed > 0 && <Link href="/app/record" className="t-base flex min-h-14 items-center gap-1.5 pl-4 pr-3 text-[14px] hover:bg-sunk sm:px-6">
        <span className="font-semibold">{tb("brandDeals.closed")}</span>
        <span className="flex-1 text-muted">{tb("brandDeals.closedCount", { count: closed })}</span>
        <ChevronRightIcon aria-hidden width={20} height={20} className="text-muted" />
      </Link>}
    </section>
  );
}

function CampaignSelect({ value, onChange, enabled }: { value: string | null; onChange: (id: string | null) => void; enabled: boolean }) {
  const campaigns = useMyCampaigns(enabled);
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
    <label className="flex items-center gap-3">
      <span className="text-[14px] font-medium leading-[1.333] text-muted">{tb("brandDeals.show")}</span>
      <span className="relative">
        {/* The browser's own select: keyboard, screen reader and the phone's native picker, in the pill's look. */}
        <select
          value={value ?? ""}
          onChange={(e) => onChange(e.target.value || null)}
          className="t-base min-h-12 cursor-pointer appearance-none rounded-full border border-line bg-surface py-3 pl-4 pr-10 text-[15px] font-semibold leading-[1.2] hover:bg-sunk"
        >
          <option value="">{tb("brandDeals.allCampaigns")}</option>
          {(campaigns.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.title}</option>)}
        </select>
        <ChevronDownIcon aria-hidden width={16} height={16} className="pointer-events-none absolute right-3.5 top-1/2 -translate-y-1/2" />
      </span>
    </label>
    {/* If the list fails, say so rather than offer only "All campaigns" as if there were no others. */}
    {campaigns.isError && <p role="status" className="text-footnote text-bad">{tb("brandDeals.error.campaigns")}</p>}
    </div>
  );
}

export function BrandDeals() {
  const [campaignId, setCampaignId] = useState<string | null>(null);
  const attention = useAttention();
  const deals = useDeals(campaignId);
  // While another campaign loads, the last list stays in view (keepPreviousData); the to-dos must follow the deals
  // on screen, not the choice, or one campaign's to-dos would sit beside another's deals.
  const [shown, setShown] = useState<string | null>(null);
  const switching = deals.isPlaceholderData;
  if (deals.isSuccess && !switching && shown !== campaignId) setShown(campaignId);
  const todos = todosOf(attention.data?.items ?? [], switching ? shown : campaignId);
  const memos = deals.data ?? [];
  const groups = groupsOf(memos, todos);
  const closed = closedCount(memos);
  // Until the to-dos are known and whole, no line may say there is nothing to do.
  const unsure = attention.isError || attention.data?.truncated === true;

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:gap-6">
      <Reveal>
        <header className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
          <div className="grid gap-2">
            <p className="hidden text-caption uppercase text-muted lg:block">{tb("brandDeals.eyebrow")}</p>
            <h1 className="font-display text-[32px] font-normal leading-[1.04] tracking-[-0.03em] lg:text-[40px]">{tb("brandDeals.title")}</h1>
            <p className="text-[14px] leading-[1.5] text-muted lg:text-[16px]">{tb("brandDeals.lede")}</p>
          </div>
          <ButtonLink href="/app/creators" className="order-last w-full lg:order-none lg:w-auto">{tb("brandDeals.hire")}</ButtonLink>
        </header>
      </Reveal>
      <Reveal index={1}><CampaignSelect value={campaignId} onChange={setCampaignId} enabled={deals.isSuccess} /></Reveal>

      {deals.isPending || attention.isPending ? (
        <div aria-busy="true" aria-label={t("common.loading")} className="grid gap-4 lg:gap-6">
          <Skeleton className="h-64 rounded-3xl" />
          <Skeleton className="h-96 rounded-3xl" />
        </div>
      ) : deals.isError ? (
        <Notice tone="error" action={<Button variant="secondary" className="px-4 text-sm" onClick={() => void deals.refetch()}>{t("common.retry")}</Button>}>
          <p className="font-semibold">{tb("brandDeals.error.title")}</p>
          <p>{t(errorMessageKey(deals.error))}</p>
        </Notice>
      ) : memos.length === 0 && todos.length === 0 ? (
        <Reveal index={2}>
          <section className="grid justify-items-center gap-4 rounded-3xl border border-line bg-surface px-6 py-14 text-center">
            <Kolam />
            <h2 className="font-display text-[24px] font-medium leading-[1.2] tracking-[-0.015em]">{tb(campaignId ? "brandDeals.empty.filteredTitle" : "brandDeals.empty.title")}</h2>
            <p className="max-w-[44ch] text-[15px] leading-[1.5] text-muted">{tb(campaignId ? "brandDeals.empty.filteredBody" : "brandDeals.empty.body")}</p>
            <Link href="/app/creators" className={buttonClasses("primary")}>{tb("brandDeals.hire")}</Link>
          </section>
        </Reveal>
      ) : (
        <div aria-busy={switching || undefined} className={`t-base grid grid-cols-[minmax(0,1fr)] gap-4 lg:gap-6 ${switching ? "opacity-60" : ""}`}>
          <Reveal index={2}><TodoCard todos={todos} failed={attention.isError} partial={attention.data?.truncated === true} onRetry={() => void attention.refetch()} /></Reveal>
          {/* Shown while any deal is open or any has ended, so ended deals never vanish without a trace. */}
          {(groups.length > 0 || closed > 0) && <Reveal index={3}><RestCard groups={groups} closed={closed} unsure={unsure} /></Reveal>}
        </div>
      )}
    </div>
  );
}
