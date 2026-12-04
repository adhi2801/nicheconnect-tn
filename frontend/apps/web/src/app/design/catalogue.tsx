"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ChoiceGroup } from "@/components/ui/choice-group";
import { CodeField } from "@/components/ui/code-field";
import { Notice } from "@/components/ui/notice";
import { Pill } from "@/components/ui/pill";
import { Skeleton } from "@/components/ui/skeleton";
import { DomainLine } from "@/components/campaign/domain-line";
import { FlagNote } from "@/components/ui/flag-note";
import { SelectField } from "@/components/ui/select-field";
import { Sheet } from "@/components/ui/sheet";
import { TextAreaField } from "@/components/ui/text-area-field";
import { TextField } from "@/components/ui/text-field";
import { MissionTracker } from "@/components/deal/mission-tracker";
import { DealColumns, DealLine } from "@/components/deals/deal-line";
import { PipelineBar } from "@/components/deals/pipeline-bar";
import type { Memo } from "@/lib/deals";
import type { DealRecord } from "@/lib/deal";
import type { Step } from "@/lib/deal-list";

const swatches = ["ground", "surface", "surface-sunk", "ink", "ink-muted", "line-strong", "accent", "hero-from", "hero-to", "highlight", "highlight-deep", "highlight-soft", "gauge-deep", "gauge-mid", "ok", "ok-soft", "warn", "warn-soft", "bad", "bad-soft"];

// Sample deals for the Deals components, in each state a row can be in: the reader's move, the other side's (with a dispute), finished,
// barter, ended, and with no names from the API.
const sampleMemo = (id: string, over: Partial<Memo>): Memo => ({ id, stage: "in_progress", status: "accepted", waiting_on: "creator", counterparty_name: "Madurai Masala Co.", campaign_title: "Spice box unboxing", fee_amount_paise: 650_000, agreed_amount_paise: null, sent_at: "2026-11-01T00:00:00Z", accepted_at: "2026-11-02T00:00:00Z", work_due_on: null, content_due_on: null, draft_review: false, has_open_dispute: false, updated_at: "2026-11-02T00:00:00Z", ...over }) as Memo;
const SAMPLE_ROWS: Memo[] = [
  sampleMemo("s-1", {}),
  sampleMemo("s-2", { stage: "payment", waiting_on: "brand", counterparty_name: "Trichy Tiffins", campaign_title: "Combo meal reels", has_open_dispute: true }),
  sampleMemo("s-3", { stage: "memo_sent", status: "sent", counterparty_name: "Kovai Organics", campaign_title: "Millet snacks launch", fee_amount_paise: null, accepted_at: null }),
  sampleMemo("s-4", { stage: "finished", waiting_on: null, counterparty_name: "Anbu Sweets", campaign_title: "Mithai box reel" }),
  sampleMemo("s-5", { stage: "declined", waiting_on: null, counterparty_name: "Kaveri Silks", campaign_title: "Saree drape reel", accepted_at: null }),
  { ...sampleMemo("s-6", {}), counterparty_name: null, campaign_title: null } as unknown as Memo, // an older response with no names
];

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="grid gap-4"><h2 className="font-display text-xl font-semibold tracking-tight">{title}</h2>{children}</section>
  );
}

export function Catalogue() {
  const [code, setCode] = useState("42");
  const [role, setRole] = useState<"creator" | "brand">("creator");
  const [sheet, setSheet] = useState(false);
  // A sample registration ten days old, worked out once, so the "registered recently" state always shows here.
  const [tenDaysAgo] = useState(() => new Date(Date.now() - 10 * 86_400_000).toISOString().slice(0, 10));
  const [pitch, setPitch] = useState("I make Madurai street-food reels every week.");
  const [step, setStep] = useState<Step | null>(null);
  return (
    <main className="mx-auto grid w-full max-w-5xl gap-12 px-5 py-12">
      <header className="grid gap-2">
        <p className="text-sm font-semibold uppercase tracking-widest text-muted">Colyv web · components</p>
        <h1 className="font-display text-4xl font-semibold tracking-tight">Catalogue</h1>
        <p className="max-w-[65ch] text-muted">Every component in every state. A missing component is added here first, never made one-off inside a screen.</p>
      </header>

      <Block title="Colour">
        <div className="grid grid-cols-3 gap-3 sm:grid-cols-5">
          {swatches.map((s) => (
            <div key={s} className="grid gap-1.5"><div className="h-14 rounded-2xl border border-line" style={{ background: `var(--c-${s})` }} /><span className="font-mono text-xs text-muted">{s}</span></div>
          ))}
        </div>
      </Block>

      <Block title="Type">
        <Card className="grid gap-2">
          <p className="font-display text-4xl font-semibold tracking-tight">Every deal, on the record</p>
          <p className="font-display text-2xl font-semibold tracking-tight">Display, Plus Jakarta Sans</p>
          <p className="text-[16px] leading-7">Body, Inter. Colyv records who marked a payment as sent and when, and who confirmed it arrived.</p>
          <p className="font-mono text-sm">₹1,50,000 · 17 Sep 2026 · mono, JetBrains Mono</p>
        </Card>
      </Block>

      <Block title="Button">
        <div className="flex flex-wrap items-center gap-3">
          <Button>Primary</Button><Button variant="secondary">Secondary</Button><Button variant="quiet">Quiet</Button><span className="hero on-dark rounded-3xl p-3"><Button variant="highlight">On the green card</Button></span>
          <Button disabled>Disabled</Button><Button loading>Sending code</Button>
        </div>
      </Block>

      <Block title="Pill: always a word and an icon">
        <div className="flex flex-wrap gap-2"><Pill tone="ok">Confirmed received</Pill><Pill tone="warn">Marked paid</Pill><Pill tone="bad">Late 3 days</Pill><Pill tone="neutral">Draft</Pill><Pill tone="dark">Needs you</Pill></div>
      </Block>

      <Block title="Text field">
        <div className="grid items-start gap-5 sm:grid-cols-3">
          <TextField label="Default" hint="A hint says why we ask." placeholder="Type here" />
          <TextField label="Filled" defaultValue="Lakshmi Loves" />
          <TextField label="Error" error="Enter a 10-digit Indian mobile number." defaultValue="12345" prefix="+91" />
          <TextField label="Disabled" disabled defaultValue="Not editable" />
        </div>
      </Block>

      <Block title="Text area, with its count">
        <div className="grid items-start gap-5 sm:grid-cols-2">
          <TextAreaField label="Default" hint="Who your audience is." rows={3} value={pitch} onChange={(e) => setPitch(e.target.value)} counter={`${[...pitch.trim()].length} of 1,000 characters`} />
          <TextAreaField label="Error" rows={3} defaultValue="Too short" error="Write at least 20 characters." counter="9 of 1,000 characters" />
        </div>
      </Block>

      <Block title="Select: the phone's own picker">
        <div className="grid items-start gap-5 sm:grid-cols-3">
          <SelectField label="Niche" options={[{ value: "", label: "Any niche" }, { value: "food", label: "Food" }, { value: "fashion", label: "Fashion" }]} />
          <SelectField label="Disabled" disabled options={[{ value: "", label: "Any type" }]} />
        </div>
      </Block>

      <Block title="Warning note: beside the text it is about, never hiding it">
        <div className="grid max-w-xl gap-2">
          <p className="text-[15px]">Pay a ₹500 registration fee to apply.</p>
          <FlagNote flags={["asks_for_money"]} />
          <FlagNote flags={["phone_number", "a_kind_the_app_does_not_know_yet"]} />
        </div>
      </Block>

      <Block title="A verified website: what was checked, and a recent one said plainly">
        <div className="grid items-start gap-5 sm:grid-cols-2">
          <DomainLine domain={{ domain: "chennaibakes.in", dnssec_validated: false, last_checked_at: "2026-11-20T00:00:00Z", registered_on: "2019-03-02", verified_since: "2026-10-01T00:00:00Z" }} />
          <DomainLine domain={{ domain: "chennaibakes-offers.in", dnssec_validated: false, last_checked_at: "2026-11-20T00:00:00Z", registered_on: tenDaysAgo, verified_since: "2026-11-20T00:00:00Z" }} />
        </div>
      </Block>

      <Block title="Sheet: from the bottom on a phone, in the middle on a laptop (or, as the Deals drawer, from the right)">
        <Button variant="secondary" className="justify-self-start" onClick={() => setSheet(true)}>Open a sheet</Button>
        <Sheet open={sheet} onClose={() => setSheet(false)} title="Withdraw this application?">
          <p className="text-[15px] leading-6 text-muted">The brand will no longer consider it. This is final.</p>
          <div className="flex flex-wrap gap-3"><Button onClick={() => setSheet(false)}>Withdraw application</Button><Button variant="quiet" onClick={() => setSheet(false)}>Keep it</Button></div>
        </Sheet>
      </Block>

      <Block title="Code field">
        <div className="grid max-w-md gap-5">
          <CodeField label="Typing" value={code} onChange={setCode} />
          <CodeField label="Error" value="123456" onChange={() => undefined} error="That code is wrong, has expired or was already used." />
        </div>
      </Block>

      <Block title="Choice group">
        <ChoiceGroup legend="I am a" value={role} onChange={setRole} choices={[{ value: "creator", title: "Creator", hint: "Find campaigns, do the work, confirm you were paid." }, { value: "brand", title: "Brand", hint: "Post campaigns, choose creators, keep every deal on record." }]} />
      </Block>

      <Block title="Notice">
        <div className="grid gap-3"><Notice>Information that is not urgent.</Notice><Notice tone="error" action={<Button variant="secondary" className="min-h-10 px-4 text-sm">Try again</Button>}>Colyv is busy right now. Nothing was changed.</Notice></div>
      </Block>

      <Block title="Deals: the summary and pipeline (a stage pressed fades the others' bars, never their words)">
        <PipelineBar
          counts={[{ step: "memo_sent", count: 2, yours: 1 }, { step: "agreed", count: 0, yours: 0 }, { step: "in_progress", count: 4, yours: 2 }, { step: "payment", count: 1, yours: 0 }, { step: "finished", count: 3, yours: 0 }]}
          selected={step}
          onSelect={setStep}
          figures={[{ label: "Need you", value: "3", mark: true }, { label: "Waiting on others", value: "4", mark: false }, { label: "Open deal value", value: "₹41,500", mark: false }]}
        />
      </Block>

      <Block title="Deals: a row in each state, on one grid with its headings">
        <div className="overflow-hidden rounded-[2rem] bg-surface pt-5 shadow-card">
          <DealColumns />
          <ul>{SAMPLE_ROWS.map((m) => <li key={m.id} className="border-b border-line last:border-b-0"><DealLine memo={m} role="creator" onOpen={() => undefined} /></li>)}</ul>
        </div>
      </Block>

      <Block title="Mission: under way, barter finished and sealed, and finished with the record still being read">
        <div className="grid items-start gap-6 lg:grid-cols-3">
          <MissionTracker memo={SAMPLE_ROWS[0]!} role="creator" />
          <MissionTracker memo={sampleMemo("s-7", { stage: "finished", waiting_on: null, fee_amount_paise: null })} role="creator" record={{ intact: true } as DealRecord} />
          <MissionTracker memo={SAMPLE_ROWS[3]!} role="creator" />
        </div>
      </Block>

      <Block title="Card and skeleton">
        <div className="grid items-start gap-4 sm:grid-cols-3">
          <Card className="grid gap-2"><p className="text-sm text-muted">Light card</p><p className="font-display text-3xl font-semibold tracking-tight">₹7,000</p></Card>
          <Card tone="dark" className="grid gap-2"><p className="text-sm opacity-80">The deep-green card, one per screen</p><p className="font-display text-3xl font-semibold tracking-tight">3 need you</p></Card>
          <Card className="grid gap-3" aria-busy="true"><Skeleton className="h-5 w-1/2" /><Skeleton className="h-4 w-full" /><Skeleton className="h-4 w-3/4" /></Card>
        </div>
      </Block>
    </main>
  );
}
