import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { minutes } from "../format";
import type { CardName, Period, RewindCard } from "../types";
import RewindPicture from "./RewindPicture";

export const CARD_LABEL: Record<CardName, string> = {
  opening: "Opening", main_character: "Main character", nemesis: "Nemesis", catchphrase: "Catchphrase",
  hidden_talent: "Hidden talent", cliffhanger: "Cliffhanger", promotion: "Promotion", credits: "Credits",
};

const parse = (iso: string) => new Date(`${iso}T12:00:00`);
export const shortDay = (iso: string, month: "short" | "long" = "short") =>
  parse(iso).toLocaleDateString("en-US", { month, day: "numeric" });
const hours = (m: number) => (m >= 60 ? `${Math.round(m / 60)}h` : `${m}m`);

/** One bar for each day from the first tracked one. */
export function stripOf(p: Period): { date: string; height: number }[] {
  const days = p.days.filter((d) => !d.future && d.date >= p.rewind!.since);
  const max = Math.max(1, ...days.map((d) => d.active_min));
  return days.map((d) => ({ date: d.date, height: d.has_data ? 0.22 + 0.78 * (d.active_min / max) : 0 }));
}

/** The year as full-window cards. The strip along the bottom lights the days a card's evidence comes from. */
export default function Rewind({ cards, p, onClose }: { cards: RewindCard[]; p: Period; onClose: () => void }) {
  const [i, setI] = useState(0);
  const [open, setOpen] = useState(false);
  const [picture, setPicture] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const year = p.start.slice(0, 4);
  const c = cards[i];

  useEffect(() => {
    dialog.current?.showModal();
    dialog.current?.focus();  // not the first button: the arrow keys work from here
  }, []);
  const go = (n: number) => {
    if (n < 0 || n >= cards.length) return;
    setI(n);
    setOpen(false);
  };
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (picture || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "ArrowRight") go(i + 1);
    else if (e.key === "ArrowLeft") go(i - 1);
  };

  return (
    <dialog ref={dialog} tabIndex={-1} className={`rewind rw-card-${picture ? "picture" : c.card}`} aria-label={`Rewind ${year}`}
      onKeyDown={onKeyDown} onClose={onClose}
      onCancel={(e) => { if (picture) { e.preventDefault(); setPicture(false); } }}>
      <header data-tauri-drag-region>
        <span className="display">Rewind {year}</span>
        <button className="rewind-link" onClick={() => (picture ? setPicture(false) : onClose())}>
          {picture ? "Back to the cards" : "Back to daytrace"}
        </button>
      </header>
      {picture ? <RewindPicture cards={cards} p={p} /> : (
        <>
          <div className="rewind-main" key={i}>
            <section className="rewind-words" aria-live="polite">
              <p className="kicker">{kicker(c.card, year)}</p>
              <h1 className={`display${c.headline.length > 44 && c.card !== "promotion" ? " long" : ""}`}>
                {c.card === "promotion" ? "You have a new job title." : c.headline}
              </h1>
              <p className="line">{c.card === "promotion" ? "Effective immediately." : c.line}</p>
              {c.card === "credits" && (
                <div className="rewind-buttons">
                  <button className="solid" onClick={() => setPicture(true)}>See the picture</button>
                  <button className="outline" onClick={() => go(0)}>Watch again</button>
                </div>
              )}
            </section>
            <section className="rewind-side" aria-label={open ? "Evidence for this card" : "Picture for this card"}>
              {open ? <Receipts card={c} cards={cards} /> : <Side card={c} />}
            </section>
          </div>
          <footer>
            <Strip p={p} card={c} />
            <div className="rewind-foot">
              <div>
                <button className="outline" aria-pressed={open} onClick={() => setOpen(!open)}>
                  {open ? "Hide the receipts" : "Show the receipts"}
                </button>
                <span>{c.note}</span>
              </div>
              <div>
                <span>{i + 1} of {cards.length}</span>
                <button className="outline" disabled={i === 0} onClick={() => go(i - 1)}>Back</button>
                <button className="solid" disabled={i === cards.length - 1} onClick={() => go(i + 1)}>Next</button>
              </div>
            </div>
          </footer>
        </>
      )}
    </dialog>
  );
}

function kicker(card: CardName, year: string): string {
  if (card === "opening") return "The part of the year I saw";
  if (card === "cliffhanger") return "The cliffhanger";
  if (card === "credits") return `That was your ${year}`;
  return `Your ${CARD_LABEL[card].toLowerCase()}`;
}

function Receipts({ card, cards }: { card: RewindCard; cards: RewindCard[] }) {
  const clues = card.clues.length ? card.clues
    : cards.filter((c) => c.card === "main_character").flatMap((c) => c.clues.slice(0, 1));  // the promotion's
  return (
    <div className="receipts">
      <h2>Where this came from</h2>
      <ul>{clues.map((q) => <li key={q.id}>{q.text}</li>)}</ul>
      <p>
        {card.by
          ? `Numbers were counted on your Mac. ${card.by} picked the angle and wrote the words.`
          : "Every number was counted on your Mac. No model wrote this card."}
      </p>
    </div>
  );
}

const pct = (n: number, max: number) => `${max ? (n / max) * 100 : 0}%`;

/** The card's figures, drawn from local counts. */
function Side({ card }: { card: RewindCard }): ReactNode {
  const d = card.data;
  switch (card.card) {
    case "opening":
      return (
        <dl className="side-stats">
          {([["active", hours(d.active_min!)], ["commits", (d.commits as number).toLocaleString()],
            ["meetings", d.meetings!.toLocaleString()],
            ...(d.focus_min ? [["longest focus", minutes(d.focus_min)]] : [])] as [string, string][])
            .map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="display">{value}</dd></div>)}
        </dl>
      );
    case "main_character": {
      const max = Math.max(...d.bars!.map((b) => b.minutes!));
      return (
        <div className="side-weeks">
          <div className="bars">
            {d.bars!.map((b) => (
              <div key={b.label} title={`From ${b.label}: ${minutes(b.minutes!)}`}>
                <span>{b.minutes ? hours(b.minutes) : ""}</span><i style={{ height: pct(b.minutes! * 0.88, max) }} />
              </div>
            ))}
          </div>
          {d.acts!.length > 0 && (
            <div className="acts">
              {d.acts!.map((a, n) => <span key={n} style={{ flexGrow: a.span }}>Act {["one", "two", "three"][n]}<b>{a.title}</b>{a.detail}</span>)}
            </div>
          )}
        </div>
      );
    }
    case "nemesis": {
      const max = Math.max(...d.enders!.map((e) => e.count));
      return (
        <div className="side-enders">
          <h2>What ended your {d.total} focus stretches</h2>
          {d.enders!.map((e) => (
            <div key={e.name}><p><span>{e.name}</span><b>{e.count}</b></p><i style={{ width: pct(e.count, max) }} /></div>
          ))}
        </div>
      );
    }
    case "catchphrase":
      return (
        <ul className="side-list mono">
          {(d.commits as { date: string; title: string }[]).map((m) => (
            <li key={m.date + m.title}><span>{shortDay(m.date)}</span><span>{m.title}</span></li>
          ))}
        </ul>
      );
    case "hidden_talent": {
      const max = Math.max(...d.bars!.map((b) => b.count!));
      return (
        <div className="side-pair">
          {d.bars!.map((b) => (
            <div key={b.label}><span className="display">{b.count}</span><i style={{ height: Math.max(4, (b.count! / max) * 210) }} /><span>{b.label}</span></div>
          ))}
        </div>
      );
    }
    case "cliffhanger":
      return (
        <div className="side-open">
          <span className="display">{d.days}</span>
          <p>days open, and counting</p>
          <ul className="side-list">
            {d.sightings!.map((s) => <li key={s.date}><span>{shortDay(s.date)}</span><span>{s.text}</span></li>)}
          </ul>
        </div>
      );
    case "promotion":
      return (
        <div className="nameplate"><div><span>Acting</span><b className="display">{card.headline}</b><span>{card.line}</span></div></div>
      );
    case "credits":
      return (
        <dl className="side-credits">
          {d.roles!.map((r) => (
            <div key={r.role}><dt>{r.role}</dt><dd>{r.names.map((n) => <span key={n}>{n}</span>)}</dd></div>
          ))}
        </dl>
      );
  }
}

/** Every tracked day as a bar, the card's own lit. */
function Strip({ p, card }: { p: Period; card: RewindCard }) {
  const days = useMemo(() => stripOf(p), [p]);
  const lit = new Set(card.dates);
  const months: { label: string; n: number }[] = [];
  for (const d of days) {
    const label = parse(d.date).toLocaleDateString("en-US", { month: "long" });
    if (months[months.length - 1]?.label === label) months[months.length - 1].n += 1;
    else months.push({ label, n: 1 });
  }
  return (
    <div className="strip" role="img"
      aria-label={`${shortDay(days[0].date)} to ${shortDay(days[days.length - 1].date)}, one bar per day. Lit: ${card.note}, ${lit.size} days`}>
      <div className="strip-days">
        {days.map((d) => (
          <i key={d.date} className={lit.has(d.date) ? "lit" : undefined} title={shortDay(d.date)}
            style={{ "--h": `${4 + d.height * 48}px` } as CSSProperties} />
        ))}
      </div>
      <div className="strip-months">
        {months.map((m, n) => (
          <span key={m.label} style={{ flexGrow: m.n }}>{n === 0 && !days[0].date.endsWith("-01") ? shortDay(days[0].date)
            : months.length > 4 ? m.label.slice(0, 3) : m.label}</span>
        ))}
      </div>
    </div>
  );
}
