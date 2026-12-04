"use client";

import { useId } from "react";
import type { PipelineCount, Step } from "@/lib/deal-list";
import { t, type MessageKey } from "@/lib/app-messages";

/**
 * The summary card (HD-011, "Pipeline + list"): three figures, then the pipeline as one slim segmented track, each segment as wide as
 * the deals at that stage, its name and count set exactly under it on one shared grid, so labels and segments always line up. A
 * segment filters the list; pressed again, it shows every stage. Finished is lime; a stage with deals is ink; an empty one grey.
 * While one stage is shown, the others' bars fade, never their words (they stay readable and pressable).
 */
export function PipelineBar({ counts, selected, onSelect, figures }: { counts: PipelineCount[]; selected: Step | null; onSelect: (step: Step | null) => void; figures: { label: string; value: string; mark: boolean }[] }) {
  const titleId = useId();
  const total = counts.reduce((n, c) => n + c.count, 0);
  const columns = counts.map((c) => `minmax(0,${total === 0 ? 1 : Math.max(c.count, total * 0.08)}fr)`).join(" ");
  return (
    <section aria-labelledby={titleId} className="grid gap-7 rounded-[2rem] bg-surface p-5 shadow-card sm:p-8">
      <dl className="flex flex-wrap gap-x-12 gap-y-5">
        {figures.map((f) => (
          <div key={f.label} className="grid gap-1.5">
            <dt className="flex items-center gap-2 text-[13px] text-muted">{f.mark && <span aria-hidden className="size-2 rounded-full bg-lime ring-2 ring-accent" />}{f.label}</dt>
            <dd className="type-figure text-[2.25rem] sm:text-[2.75rem]">{f.value}</dd>
          </div>
        ))}
      </dl>
      <div className="flex items-baseline justify-between gap-3 border-t border-line pt-6">
        <h2 id={titleId} className="text-[15px] font-medium">{t("dealsPage.pipeline.title")}</h2>
        {selected && <button type="button" onClick={() => onSelect(null)} className="t-base text-[13px] font-medium text-muted underline-offset-4 hover:text-ink hover:underline">{t("dealsPage.pipeline.showAll")}</button>}
      </div>
      {/* Equal columns on a phone (every name readable); on a laptop each as wide as its deals. */}
      <div role="group" aria-label={t("dealsPage.pipeline.label")} className="grid gap-x-1.5 [grid-template-columns:var(--phone)] sm:[grid-template-columns:var(--cols)]" style={{ "--phone": `repeat(${counts.length}, minmax(0, 1fr))`, "--cols": columns } as React.CSSProperties}>
        {counts.map(({ step, count, yours }) => {
          const pressed = selected === step;
          const dim = selected !== null && !pressed;
          const label = step === "finished" ? t("dealsPage.pipeline.done") : t(`deals.stage.${step}.label` as MessageKey);
          const fill = step === "finished" ? "bg-lime" : count === 0 ? "bg-sunk" : "bg-accent";
          return (
            <button key={step} type="button" aria-pressed={pressed} disabled={count === 0} onClick={() => onSelect(pressed ? null : step)} className="t-base group grid min-w-0 content-start gap-3 text-left disabled:cursor-default">
              <span aria-hidden className={`t-base block h-2.5 rounded-full ${fill} ${dim ? "opacity-25" : ""} ${pressed ? "ring-2 ring-accent ring-offset-2 ring-offset-surface" : count > 0 ? "group-hover:opacity-80" : ""}`} />
              <span className="grid gap-0.5 pr-1">
                <span className="min-h-[2.5em] text-[11px] font-medium leading-tight text-muted sm:min-h-0 sm:truncate sm:text-[13px]">{label}</span>
                <span className={`type-figure text-[1.6rem] sm:text-[2.25rem] ${dim ? "text-muted" : ""}`}>{count}</span>
                {yours > 0 && <>
                  <span aria-hidden className="mt-1 size-2.5 rounded-full bg-lime ring-2 ring-accent sm:hidden" />
                  <span className="sr-only sm:not-sr-only sm:mt-0.5 sm:inline-flex sm:w-fit sm:items-center sm:rounded-full sm:bg-lime sm:px-2 sm:py-0.5 sm:text-[11px] sm:font-semibold sm:text-on-lime">{t("dealsPage.pipeline.yours", { count: yours })}</span>
                </>}
              </span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
