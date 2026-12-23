import { useEffect, useMemo, useRef, useState } from "react";
import { savePicture } from "../api";
import { minutes } from "../format";
import type { CardName, Period, RewindCard } from "../types";
import { CARD_LABEL, shortDay, stripOf } from "./Rewind";

const W = 1080, H = 1350, SCALE = 2;
const INK = "#1c1c1a", WHITE = "#ffffff";
const LOOK: Record<CardName, [ground: string, ink: string]> = {
  opening: ["#ce7fa4", INK], main_character: ["#d2764b", INK], nemesis: ["#5077ce", WHITE],
  catchphrase: ["#6332a2", WHITE], hidden_talent: ["#d6a348", INK], cliffhanger: ["#ce7fa4", INK],
  promotion: ["#3b7844", WHITE], credits: [INK, WHITE],
};
const ORDER: CardName[] = ["opening", "main_character", "nemesis", "catchphrase", "hidden_talent", "promotion", "credits", "cliffhanger"];
const TEXT = '-apple-system, BlinkMacSystemFont, "SF Pro Text", system-ui, sans-serif';
const MONO = 'ui-monospace, "SF Mono", Menlo, monospace';

/** The picture to share: every card on one page. What you see is the picture that gets saved. */
export default function RewindPicture({ cards, p }: { cards: RewindCard[]; p: Period }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [names, setNames] = useState(false);
  const [state, setState] = useState<{ busy?: boolean; saved?: string; error?: string }>({});
  const year = p.start.slice(0, 4);
  const shown = useMemo(() => ORDER.flatMap((n) => cards.find((c) => c.card === n) ?? []), [cards]);

  useEffect(() => {
    const el = canvas.current!;
    const display = getComputedStyle(el).getPropertyValue("--display");
    let live = true;
    const paint = () => { if (live) draw(el.getContext("2d")!, shown, p, year, names, display); };
    paint();
    document.fonts.ready.then(paint);  // again once the display font is in
    setState({});
    return () => { live = false; };
  }, [shown, p, year, names]);

  const save = () => {
    setState({ busy: true });
    canvas.current!.toBlob(async (blob) => {
      try {
        if (!blob) throw new Error("the picture could not be drawn");
        setState({ saved: await savePicture(Number(year), new Uint8Array(await blob.arrayBuffer())) });
      } catch (e) {
        setState({ error: String(e) });
      }
    }, "image/png");
  };

  return (
    <div className="picture">
      <canvas ref={canvas} width={W * SCALE} height={H * SCALE} role="img"
        aria-label={`Rewind ${year}: ${shown.map((c) => (c.card === "credits" ? `Longest focus, ${longest(p)}`
          : `${CARD_LABEL[c.card]}, ${headline(c, names)}`)).join(". ")}`} />
      <div className="picture-side">
        <h1 className="display">All your cards on one page</h1>
        <p className="line">This is exactly what gets saved. Read it before you share it: a headline can still give something away.</p>
        <label>
          <input type="checkbox" checked={names} onChange={(e) => setNames(e.target.checked)} />
          Show project, meeting and site names
        </label>
        <div><button className="solid" disabled={state.busy} onClick={save}>{state.busy ? "Saving…" : "Save the picture"}</button></div>
        <p role="status">{state.saved ? `Saved to ${state.saved}` : state.error ? `Couldn't save it: ${state.error}` : ""}</p>
      </div>
    </div>
  );
}

const longest = (p: Period) => (p.focus ? minutes(p.focus.minutes) : "—");

function headline(c: RewindCard, names: boolean): string {
  if (c.card === "opening") return c.anonymous.headline;
  return names ? c.headline : c.anonymous.headline;
}

function draw(g: CanvasRenderingContext2D, cards: RewindCard[], p: Period, year: string, names: boolean, display: string) {
  g.setTransform(SCALE, 0, 0, SCALE, 0, 0);
  g.textBaseline = "alphabetic";
  g.fillStyle = "#f7f7f5";
  g.fillRect(0, 0, W, H);
  g.fillStyle = INK;
  g.font = `800 48px ${display}`;
  g.fillText(`Rewind ${year}`, 40, 78);
  g.font = `22px ${TEXT}`;
  g.textAlign = "right";
  g.fillStyle = "#4a4945";
  g.fillText("Made with daytrace", W - 40, 78);
  g.textAlign = "left";

  const gap = 14, top = 106, rows = Math.ceil(cards.length / 2);
  const h = (H - top - 40 - gap * (rows - 1)) / rows, half = (W - 80 - gap) / 2;
  const wide = cards.length % 2;  // an odd number: the first card takes a whole row
  cards.forEach((c, i) => {
    const cell = i + (wide && i > 0 ? 1 : 0);
    const w = wide && i === 0 ? W - 80 : half;
    drawCard(g, c, p, names, display, 40 + (cell % 2) * (half + gap), top + Math.floor(cell / 2) * (h + gap), w, h);
  });
}

function drawCard(g: CanvasRenderingContext2D, c: RewindCard, p: Period, names: boolean, display: string,
  x: number, y: number, w: number, h: number) {
  const [ground, ink] = LOOK[c.card];
  g.save();
  g.beginPath();
  g.roundRect(x, y, w, h, 18);
  g.clip();
  g.fillStyle = ground;
  g.fillRect(x, y, w, h);
  g.fillStyle = ink;
  const left = x + 26, right = x + w - 26, bottom = y + h - 26, inner = right - left;
  const text = (s: string, at: number, base: number, font = `20px ${TEXT}`) => { g.font = font; g.fillText(clip(g, s, right - at), at, base); };
  const bar = (bx: number, by: number, bw: number, bh: number, r = 5) => { g.beginPath(); g.roundRect(bx, by, bw, bh, Math.min(r, bw / 2, bh / 2)); g.fill(); };

  const focus = c.card === "credits";
  text(focus ? "Longest focus" : c.card === "opening" ? "The part of the year daytrace saw" : CARD_LABEL[c.card], left, y + 42);
  const said = focus ? longest(p) : headline(c, names);
  const lines = fit(g, said, inner, display, focus ? 64 : 44);
  lines.text.forEach((s, n) => g.fillText(s, left, y + 56 + lines.size * (0.82 + n)));
  const below = y + 56 + lines.size * lines.text.length;  // the picture under it must start after this

  const d = c.data, caption = names ? c.caption : c.anonymous.caption;
  const height = (want: number) => Math.min(want, bottom - below - 14);
  if (c.card === "opening") {
    const facts: [string, string][] = [[`${Math.round(d.active_min! / 60)}h`, "active"], [`${d.commits}`, "commits"], [`${d.meetings}`, "meetings"]];
    facts.forEach(([n, label], i) => {
      text(n, left + (inner / 3) * i, bottom - 26, `800 40px ${display}`);
      text(label, left + (inner / 3) * i, bottom);
    });
  } else if (c.card === "main_character") {
    const max = Math.max(...d.bars!.map((b) => b.minutes!)), step = (inner + 7) / d.bars!.length, tall = height(104);
    d.bars!.forEach((b, i) => { const bh = Math.max(3, (b.minutes! / max) * tall); bar(left + step * i, bottom - bh, step - 7, bh, 6); });
  } else if (c.card === "nemesis") {
    const said = wrap(g, caption, inner, `600 20px ${TEXT}`).slice(0, 3);
    said.forEach((s, i) => g.fillText(s, left, bottom - 26 * (said.length - 1 - i)));
  } else if (c.card === "catchphrase") {
    if (names) {
      const commits = d.commits as { title: string }[];
      const room = Math.max(1, Math.min(3, Math.floor((bottom - below - 8) / 32)));
      commits.slice(-room).forEach((m, i, all) => text(m.title, left, bottom - 32 * (all.length - 1 - i), `20px ${MONO}`));
    } else text(caption, left, bottom);
  } else if (c.card === "hidden_talent") {
    const max = Math.max(...d.bars!.map((b) => b.count!));
    d.bars!.forEach((b, i) => {
      const base = bottom - 36 * (d.bars!.length - 1 - i);
      text(`${b.count}`, left, base, `600 20px ${TEXT}`);
      const bw = Math.max(4, (b.count! / max) * (inner - 220));
      bar(left + 56, base - 19, bw, 24);
      text(b.label, left + 56 + bw + 14, base);
    });
  } else if (c.card === "cliffhanger") {
    const size = height(88) < 60 ? 56 : 88;
    text(`${d.days}`, left, bottom, `800 ${size}px ${display}`);
    const at = left + g.measureText(`${d.days}`).width + 16;
    text("days open,", at, bottom - 26);
    text("and counting", at, bottom);
  } else if (c.card === "promotion") {
    const said = wrap(g, names ? c.line : caption, inner - 32, `20px ${TEXT}`).slice(0, 2);
    const box = 32 + 26 * said.length;
    g.fillStyle = "#f3f2ee";
    bar(left, bottom - box + 4, inner, box, 8);
    g.fillStyle = INK;
    g.textAlign = "center";
    said.forEach((s, i) => g.fillText(s, left + inner / 2, bottom - box + 41 + 26 * i));
  } else {
    const days = stripOf(p), step = inner / days.length, tall = height(94) - 34;
    days.forEach((s, i) => {
      const bh = Math.max(3, s.height * tall);
      g.globalAlpha = s.height ? 1 : 0.4;
      bar(left + step * i, bottom - 34 - bh, Math.max(1, step - Math.min(2, step / 3)), bh, 2);
    });
    g.globalAlpha = 1;
    text(shortDay(days[0].date), left, bottom);
    g.textAlign = "right";
    g.fillText(shortDay(days[days.length - 1].date), right, bottom);
  }
  g.restore();
}

function clip(g: CanvasRenderingContext2D, s: string, width: number): string {
  if (g.measureText(s).width <= width) return s;
  let n = s.length;
  while (n > 1 && g.measureText(`${s.slice(0, n)}…`).width > width) n -= 1;
  return `${s.slice(0, n).trimEnd()}…`;
}

/** Lines of at most `width`; sets the font. */
function wrap(g: CanvasRenderingContext2D, s: string, width: number, font: string): string[] {
  g.font = font;
  const lines: string[] = [];
  let line = "";
  for (const word of s.split(/\s+/)) {
    const next = line ? `${line} ${word}` : word;
    if (line && g.measureText(next).width > width) { lines.push(line); line = word; } else line = next;
  }
  return [...lines, line];
}

/** A headline in at most three lines, as large as that allows. */
function fit(g: CanvasRenderingContext2D, s: string, width: number, display: string, largest: number) {
  for (let size = largest; ; size -= 4) {
    const text = wrap(g, s, width, `800 ${size}px ${display}`);
    const fits = text.length <= (size > 36 ? 2 : 3) && text.every((t) => g.measureText(t).width <= width);
    if (fits || size <= 24) return { size, text: text.slice(0, 3).map((t) => clip(g, t, width)) };
  }
}
