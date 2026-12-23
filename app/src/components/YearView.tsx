import { useState, type ReactNode } from "react";
import { summarizePeriod, usePeriod } from "../api";
import { ago, minutes } from "../format";
import type { CardName, Period, Rewind as RewindData, RewindCard, RewindExclusion } from "../types";
import { bounds, coverage } from "./PeriodView";
import Rewind, { CARD_LABEL, shortDay } from "./Rewind";
import "./rewind.css";

/** A year: its totals, the Rewind that plays it back, and the review of what a model would write that from. */
export default function YearView({ date }: { date: string }) {
  const { data: p, error } = usePeriod("year", date);
  const [start] = bounds("year", date);
  const ready = p?.start === start ? p : null;
  return (
    <>
      <header className="day-head">
        <h1>{start.slice(0, 4)}</h1>
        {ready && <p className="subline">{yearCoverage(ready)}</p>}
      </header>
      {error && <div className="notice error">Couldn't load this year: {error}</div>}
      {!ready && !error && <p className="muted">Adding up the year…</p>}
      {ready && <Body key={ready.start} p={ready} />}
    </>
  );
}

/** Counted from the first tracked day: days before it can't have data. */
function yearCoverage(p: Period): string {
  const since = p.rewind!.since;
  const tracked = { ...p, days: p.days.filter((d) => d.date >= since) };
  tracked.elapsed = tracked.days.filter((d) => !d.future).length;
  if (!tracked.elapsed) return "Before tracking started";
  return `${coverage(tracked)}${since > p.start ? ` · starting ${shortDay(since, "long")}` : ""}`;
}

function Body({ p }: { p: Period }) {
  const r = p.rewind!;
  const [playing, setPlaying] = useState<RewindCard[] | null>(null);  // kept as they were when it started
  const wiki = p.shipped.filter((s) => s.category === "wiki").length;
  const year = p.start.slice(0, 4);
  return (
    <>
      <section className="card year-totals" aria-label="Year totals">
        <Total color="active" label="Active">{hours(p.totals.active_min)}</Total>
        <Total color="blue" label="Meetings">{p.totals.meetings.toLocaleString()}</Total>
        <Total color="orange" label="Longest focus" note={p.focus ? `· ${shortDay(p.focus.date)}` : ""}>
          {p.focus ? minutes(p.focus.minutes) : "—"}
        </Total>
        <Total color="green" label="Commits">{(p.commits?.count ?? 0).toLocaleString()}</Total>
        <Total color="pink" label="Wiki edits">{wiki.toLocaleString()}</Total>
      </section>

      {r.cards.length ? (
        <>
          <section className="rewind-banner" aria-label="Rewind">
            <div>
              <h2>Rewind {year}</h2>
              <p>{banner(r.story?.cards ?? r.cards)}</p>
            </div>
            <div className="rewind-banner-actions">
              {r.story && <button className="outline" onClick={() => setPlaying(r.cards)}>Numbers only</button>}
              <button className="solid" onClick={() => setPlaying(r.story?.cards ?? r.cards)}>
                {r.story ? "Play Rewind" : "Play with numbers only"}
              </button>
            </div>
          </section>
          <Words p={p} r={r} />
        </>
      ) : r.days > 0 && (
        <section className="card" aria-label="Rewind">
          <h2>Rewind {year}</h2>
          <p className="review-note">
            Your year as a story needs {r.min_days} days with data. {year} has {r.days} so far.
          </p>
        </section>
      )}
      {playing && <Rewind cards={playing} p={p} onClose={() => setPlaying(null)} />}
    </>
  );
}

export const hours = (m: number) => (m >= 60 ? `${Math.round(m / 60)}h` : `${m}m`);

const NUMBER = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight"];
const PART: Partial<Record<CardName, string>> = {
  main_character: "a main character", nemesis: "a nemesis", catchphrase: "a catchphrase", hidden_talent: "a hidden talent",
  cliffhanger: "a cliffhanger", promotion: "a promotion you didn't ask for",
};

function banner(cards: RewindCard[]): string {
  const parts = cards.flatMap((c) => PART[c.card] ?? []);
  const list = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}` : parts[0];
  return `${NUMBER[cards.length]} cards about your year${list ? `: ${list}` : ""}.`;
}

function Total({ color, label, note, children }: { color: string; label: string; note?: string; children: ReactNode }) {
  return (
    <div>
      <div className="stats-tile-label"><span className={`swatch rw-${color}`} />{label}</div>
      <div className="stats-tile-value"><b>{children}</b> {note}</div>
    </div>
  );
}

/** The model's part: build a request, review it, send it; or what came back. */
function Words({ p, r }: { p: Period; r: RewindData }) {
  const [busy, setBusy] = useState<"build" | "send" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = (send: boolean, exclude: RewindExclusion[] = []) => {
    setBusy(send ? "send" : "build");
    setError(null);
    summarizePeriod("year", p.start, send, exclude).catch((e) => setError(String(e))).finally(() => setBusy(null));
  };
  const s = r.story;
  return (
    <section className="card period-story" aria-label={r.request ? "Review before sending" : "Who writes the words"}>
      {r.request ? (
        <Review key={r.audit} request={r.request} audit={r.audit} busy={busy} onSend={(x) => run(true, x)} onRebuild={() => run(false)} />
      ) : (
        <>
          <div className="card-head">
            <h2>{s ? "Written by a model" : "Let a model write the words"}</h2>
            <div className="actions">
              <button className={s ? "quiet" : "primary"} disabled={!!busy} onClick={() => run(false)}>
                {busy ? "Building…" : s ? "Write again" : "See what would be sent"}
              </button>
            </div>
          </div>
          <p className="muted">
            {s
              ? `${s.model} wrote it ${ago(s.generated_at)}, from the clues you reviewed. Every figure was counted on your Mac.`
              : "Rewind plays with counted cards. A model can turn the same clues into a story. You'll see every clue first and can take any of them out."}
          </p>
          {s && s.replaced.length > 0 && (
            <p className="muted">
              Kept as counted: {s.replaced.map((x) => `${CARD_LABEL[x.card].toLowerCase()} (${x.why})`).join(", ")}.
            </p>
          )}
        </>
      )}
      {error && <div className="notice error">{error}</div>}
    </section>
  );
}

/** The year's request as it would leave, card by card. Untick a card, or click a clue, to keep it out. */
function Review({ request, audit, busy, onSend, onRebuild }: {
  request: NonNullable<RewindData["request"]>; audit: string | null; busy: "build" | "send" | null;
  onSend: (exclude: RewindExclusion[]) => void; onRebuild: () => void;
}) {
  const [out, setOut] = useState<Set<string>>(new Set());
  const toggle = (k: string) => setOut((s) => {
    const next = new Set(s);
    if (!next.delete(k)) next.add(k);
    return next;
  });
  // As egress.without_cards decides it: a card needs a clue left, and the promotion needs another card's.
  const own = request.cards.filter((c) => !out.has(c.card) && c.clues.some((q) => !out.has(q.id)));
  const kept = own.length + (own.length && request.cards.some((c) => c.card === "promotion") && !out.has("promotion") ? 1 : 0);
  const exclude = [...out].map((k): RewindExclusion =>
    request.cards.some((c) => c.card === k) ? { card: k as CardName } : { clue: k });
  return (
    <>
      <div className="card-head">
        <h2>Review before sending</h2>
        <div className="actions">
          <button className="quiet" disabled={!!busy} onClick={onRebuild}>{busy === "build" ? "Building…" : "Rebuild"}</button>
          <button className="primary" disabled={!!busy || !kept} onClick={() => onSend(exclude)}>
            {busy === "send" ? "Sending…" : `Send ${kept} of ${request.cards.length} cards`}
          </button>
        </div>
      </div>
      <p className="review-note">
        Nothing has left your Mac. These are the clues the model would write from. Untick a card to skip it, or click a
        clue to keep just that one out.
      </p>
      <ul className="review-list rewind-review">
        {request.cards.map((c) => {
          const off = out.has(c.card);
          return (
            <li key={c.card} className={off ? "off" : undefined}>
              <label className="review-entry">
                <input type="checkbox" checked={!off} onChange={() => toggle(c.card)} />
                <span className={`swatch rw-${c.card}`} />
                <span className="review-name">{CARD_LABEL[c.card]}</span>
              </label>
              <div className="review-values">
                {c.clues.map((q) => (
                  <button key={q.id} className={`review-chip${off || out.has(q.id) ? " off" : ""}`} disabled={off}
                    onClick={() => toggle(q.id)} aria-pressed={!out.has(q.id)}
                    title={out.has(q.id) ? "Left out. Click to include" : "Click to leave out"}>{q.text}</button>
                ))}
                {!c.clues.length && <span className="muted">Written from the other cards' clues</span>}
              </div>
            </li>
          );
        })}
      </ul>
      <p className="review-note muted">
        Not in it: message text, mail subjects, the rest of your meeting notes, and anything private, not even as a
        total. Names your notes mention are replaced by [person]; click out any that were missed. The first and last
        cards are counted here and need no model.
        {audit && <> The full request is saved at <code className="path inline">{audit}</code>.</>}
      </p>
    </>
  );
}
