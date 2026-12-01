import { CheckIcon } from "@/components/ui/icons";
import type { Journey } from "@/lib/deal";
import { t } from "@/lib/app-messages";

/** The five steps of a deal, joined by a line: done ones in lime with a check, the current one in black, the rest still to come. The
 *  state of each is also said in words, so colour is never the only signal. */
export function JourneyStrip({ journey }: { journey: Journey }) {
  return (
    <ol aria-label={t("deal.journey.label")} className="grid grid-cols-5">
      {journey.steps.map(({ step, state }, i) => (
        <li key={step} aria-current={state === "current" ? "step" : undefined} className="relative grid justify-items-center gap-2 text-center">
          {i > 0 && <span aria-hidden className={`absolute right-1/2 top-5 h-0.5 w-full -translate-y-1/2 ${state === "ahead" ? "bg-line" : "bg-accent"}`} />}
          <span aria-hidden className={`relative grid size-10 place-items-center rounded-full ${state === "done" ? "bg-lime text-on-lime" : state === "current" ? "bg-accent text-on-accent" : "bg-sunk text-muted ring-1 ring-line"}`}>
            {state === "done" ? <CheckIcon width={16} height={16} strokeWidth={3} /> : <span className={`size-2 rounded-full ${state === "current" ? "bg-lime" : "bg-line-strong"}`} />}
          </span>
          <span className={`text-[12px] leading-4 sm:text-[13px] ${state === "ahead" ? "text-muted" : "font-semibold"}`}>
            {t(`deals.stage.${step}.label`)}
            <span className="sr-only">, {t(`deal.journey.${state}`)}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}
