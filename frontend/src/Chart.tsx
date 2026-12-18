import { useEffect, useRef, useState } from "react";
import { tradeLayer, type Protect } from "./tradeLayer";
import {
  createChart,
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  LineStyle,
  Logical,
  UTCTimestamp,
  Time,
} from "lightweight-charts";
import {
  MousePointer2,
  Minus,
  MoveUpRight,
  Square,
  Slash,
  Trash2,
  RotateCcw,
} from "lucide-react";
import { Bar, Session, Point, Shape, Tool, stamp, price } from "./types";

function aggregate(bars: Bar[], tf: number) {
  const rows: {
    time: UTCTimestamp;
    open: number;
    high: number;
    low: number;
    close: number;
  }[] = [];
  for (const [t, o, h, l, c] of bars) {
    const time = (Math.floor(t / tf) * tf * 60) as UTCTimestamp;
    const prev = rows.at(-1);
    if (prev?.time === time) {
      prev.high = Math.max(prev.high, +h);
      prev.low = Math.min(prev.low, +l);
      prev.close = +c;
    } else rows.push({ time, open: +o, high: +h, low: +l, close: +c });
  }
  return rows;
}
type XY = { x: number; y: number };
const tools = [
  ["cursor", "Выбор", MousePointer2],
  ["level", "Уровень", Minus],
  ["line", "Линия", Slash],
  ["arrow", "Стрелка", MoveUpRight],
  ["rect", "Прямоугольник", Square],
] as const;

export function Chart({
  s,
  bars,
  save,
  protect,
  children,
}: {
  s: Session;
  bars: Bar[];
  save: (a: Shape[]) => void;
  protect: Protect;
  children?: React.ReactNode;
}) {
  const host = useRef<HTMLDivElement>(null),
    overlay = useRef<HTMLCanvasElement>(null);
  const [tool, setTool] = useState<Tool | "cursor">("cursor");
  const [selected, select] = useState(-1);
  const latest = useRef({ s, bars, save, tool, selected, protect });
  latest.current = { s, bars, save, tool, selected, protect };
  const actions = useRef({
    update: () => {},
    reset: () => {},
    remove: () => {},
  });
  useEffect(() => {
    const el = host.current!,
      canvas = overlay.current!,
      ctx = canvas.getContext("2d")!;
    const chart = createChart(el, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "#0d1118" },
        textColor: "#8996a9",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "#19212c" },
        horzLines: { color: "#19212c" },
      },
      crosshair: { mode: CrosshairMode.Normal },
      timeScale: {
        timeVisible: true,
        secondsVisible: false,
        rightOffset: 15,
        borderColor: "#232c38",
        minBarSpacing: 0.2,
      },
      rightPriceScale: {
        borderColor: "#232c38",
        minimumWidth: 78,
        scaleMargins: { top: 0.12, bottom: 0.12 },
      },
    });
    const series = chart.addSeries(CandlestickSeries, {
      upColor: "#23c19e",
      downColor: "#f25b69",
      wickUpColor: "#23c19e",
      wickDownColor: "#f25b69",
      borderVisible: false,
    });
    let first = 0,
      tf = 1,
      raf = 0,
      dirty = true,
      signature = "",
      old: Bar[] | null = null,
      last = 0,
      oldRelative: boolean | undefined;
    let priceLines: ReturnType<typeof series.createPriceLine>[] = [];
    const x = (t: number) =>
      Number(
        chart.timeScale().logicalToCoordinate(((t - first) / tf) as Logical),
      );
    const y = (p: number) => Number(series.priceToCoordinate(p));
    let decimals = 2;
    const trades = tradeLayer(
      el,
      () => ({
        s: latest.current.s,
        protect: latest.current.protect,
        enabled: latest.current.tool === "cursor" && !drag,
      }),
      y,
      (v) => Number(series.coordinateToPrice(v)),
      () => decimals,
    );
    const xy = (q: Point) => ({ x: x(q.t), y: y(q.p) });
    const from = ({ x, y }: XY) => ({
      t: first + Number(chart.timeScale().coordinateToLogical(x)) * tf,
      p: Number(series.coordinateToPrice(y)),
    });
    const reset = () => {
      chart.priceScale("right").applyOptions({ autoScale: true });
      chart.timeScale().applyOptions({
        barSpacing: Math.max(3, el.clientWidth / 125),
        rightOffset: 15,
      });
    };
    let drag: { idx: number; part: string; shape: Shape; start: Point } | null =
      null;
    let temp: Shape | null = null;
    const remove = () => {
      const { selected, s, save } = latest.current;
      if (selected >= 0) {
        save(s.drawings.filter((_, i) => i !== selected));
        select(-1);
      }
    };
    const update = () => {
      const { s, bars } = latest.current;
      if (!bars.length) return;
      if (oldRelative !== s.relative) {
        const timeText = (t: Time) => stamp(Number(t) / 60, latest.current.s);
        chart.applyOptions({
          localization: { timeFormatter: timeText },
          timeScale: {
            tickMarkMaxCharacterLength: s.relative ? 12 : 8,
            tickMarkFormatter: (t: Time) => {
              const str = timeText(t);
              if (latest.current.s.relative) return str;
              return Number(t) % 86400 === 0
                ? str.slice(5, 10)
                : str.slice(11, 16);
            },
          },
        });
        oldRelative = s.relative;
      }
      if (!old) {
        decimals = Math.max(
          2,
          Math.min(10, 5 - Math.floor(Math.log10(+s.last_price))),
        );
        series.applyOptions({
          priceFormat: {
            type: "price",
            precision: decimals,
            minMove: 10 ** -decimals,
          },
        });
      }
      if (old !== bars || tf !== s.tf) {
        const reframe = !old || tf !== s.tf;
        const scale = chart.timeScale();
        const offset = scale.scrollPosition();
        tf = s.tf;
        const rows = aggregate(bars, tf);
        first = Number(rows[0].time) / 60;
        const nextLast = Number(rows.at(-1)!.time) / 60;
        // The minute window rolls, so its length cannot tell us how far time moved.
        // Follow a visible live candle at the user's offset, or pin historical time.
        const advanced = (nextLast - last) / tf;
        series.setData(rows);
        if (reframe) reset();
        else
          scale.scrollToPosition(
            offset < -0.5 ? offset - advanced : offset,
            false,
          );
        old = bars;
        last = nextLast;
      }
      trades.refresh();
      priceLines.forEach((l) => series.removePriceLine(l));
      priceLines = [];
      for (const o of s.orders) {
        const open = o.opened !== null;
        const atEntry = open && o.sl !== null && +o.sl === +o.entry;
        const side = o.side.toUpperCase();
        const entryTitle = open ? "" : "Лимит  ·  " + side;
        for (const [title, p, c] of [
          [entryTitle, o.entry, o.side === "long" ? "#32c9a2" : "#ff6c7d"],
          [open ? "" : "SL", atEntry ? null : o.sl, "#f25b69"],
          [open ? "" : "TP", o.tp, "#23c19e"],
        ] as const) {
          if (p)
            priceLines.push(
              series.createPriceLine({
                price: +p,
                color: c,
                lineWidth: 1,
                lineStyle: LineStyle.Dashed,
                axisLabelVisible: !open,
                axisLabelTextColor: "#0d1118",
                title,
              }),
            );
        }
      }
      dirty = true;
    };
    actions.current = { reset, update, remove };
    const tick = () => {
      raf = requestAnimationFrame(tick);
      const w = chart.timeScale().width(),
        h = chart.paneSize().height,
        dpr = devicePixelRatio;
      if (!w || !h || !old) return;
      const sig = [
        w,
        h,
        dpr,
        x(first),
        x(first + tf),
        y(0),
        y(+latest.current.s.last_price),
      ].join(",");
      if (!dirty && signature === sig) return;
      signature = sig;
      dirty = false;
      trades.layout(w, h);
      if (
        canvas.width !== Math.round(w * dpr) ||
        canvas.height !== Math.round(h * dpr)
      ) {
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
        canvas.style.width = w + "px";
        canvas.style.height = h + "px";
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const { s, selected } = latest.current;
      const items = s.drawings.slice();
      if (temp && drag) items[drag.idx] = temp;
      items.forEach(({ tool, a, b }, i) => {
        const A = xy(a),
          B = xy(b);
        ctx.strokeStyle =
          i === selected ? "#ffd36b" : tool === "rect" ? "#bc92ff" : "#e7bb55";
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        if (tool === "rect") {
          ctx.fillStyle = "rgba(180,141,255,.12)";
          ctx.rect(A.x, A.y, B.x - A.x, B.y - A.y);
          ctx.fill();
        } else if (tool === "level") {
          ctx.moveTo(0, A.y);
          ctx.lineTo(w, A.y);
          ctx.fillStyle = ctx.strokeStyle;
          ctx.textAlign = "right";
          ctx.font = "bold 12px Arial";
          ctx.fillText(price(+a.p.toPrecision(7)), w - 8, A.y - 5);
        } else {
          ctx.moveTo(A.x, A.y);
          ctx.lineTo(B.x, B.y);
          if (tool === "arrow") {
            const theta = Math.atan2(B.y - A.y, B.x - A.x);
            for (const d of [-0.47, 0.47]) {
              ctx.moveTo(B.x, B.y);
              ctx.lineTo(
                B.x - 12 * Math.cos(theta + d),
                B.y - 12 * Math.sin(theta + d),
              );
            }
          }
        }
        ctx.stroke();
        if (selected === i)
          for (const p of tool === "level" ? [A] : [A, B]) {
            ctx.fillStyle = "#101620";
            ctx.beginPath();
            ctx.arc(p.x, p.y, 5, 0, Math.PI * 2);
            ctx.fill();
            ctx.stroke();
          }
      });
    };
    tick();
    const pos = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      return { x: e.clientX - r.left, y: e.clientY - r.top };
    };
    const hit = (v: XY) => {
      const items = latest.current.s.drawings;
      for (let i = items.length - 1; i >= 0; i--) {
        const q = items[i],
          a = xy(q.a),
          b = xy(q.b);
        if (q.tool === "level") {
          if (Math.abs(v.y - a.y) < 7) return [i, "all"] as const;
          continue;
        }
        const dx = b.x - a.x,
          dy = b.y - a.y;
        if (Math.hypot(v.x - a.x, v.y - a.y) < 10) return [i, "a"] as const;
        if (Math.hypot(v.x - b.x, v.y - b.y) < 10) return [i, "b"] as const;
        const f = Math.max(
          0,
          Math.min(
            1,
            ((v.x - a.x) * dx + (v.y - a.y) * dy) / (dx * dx + dy * dy || 1),
          ),
        );
        const inside =
          Math.abs(v.x - (a.x + b.x) / 2) <= Math.abs(dx) / 2 + 5 &&
          Math.abs(v.y - (a.y + b.y) / 2) <= Math.abs(dy) / 2 + 5;
        if (
          q.tool === "rect"
            ? inside
            : Math.hypot(v.x - a.x - f * dx, v.y - a.y - f * dy) < 7
        )
          return [i, "all"] as const;
      }
    };
    function down(e: PointerEvent) {
      if (!e.isPrimary) return;
      const v = pos(e),
        q = from(v),
        { s, tool } = latest.current;
      if (
        v.x > chart.timeScale().width() ||
        v.y > chart.paneSize().height ||
        e.button !== 0
      )
        return;
      if (tool === "cursor") {
        if (trades.down(e)) return;
        const h = hit(v);
        select(h ? h[0] : -1);
        if (!h) return;
        drag = { idx: h[0], part: h[1], shape: s.drawings[h[0]], start: q };
      } else {
        temp = { tool, a: q, b: q };
        drag = { idx: s.drawings.length, part: "b", shape: temp, start: q };
        select(drag.idx);
      }
      e.stopPropagation();
      e.preventDefault();
      el.setPointerCapture(e.pointerId);
      dirty = true;
    }
    function move(e: PointerEvent) {
      if (!e.isPrimary) return;
      if (trades.move(e)) return;
      if (!drag) return;
      const q = from(pos(e)),
        { shape, start, part } = drag;
      const shift = (p: Point) => ({
        t: p.t + q.t - start.t,
        p: p.p + q.p - start.p,
      });
      temp =
        part === "all"
          ? { ...shape, a: shift(shape.a), b: shift(shape.b) }
          : { ...shape, [part]: q };
      dirty = true;
      e.stopPropagation();
    }
    function up(e: PointerEvent) {
      if (!e.isPrimary) return;
      if (trades.up(e)) return;
      if (!drag) return;
      if (temp && e.type === "pointerup") {
        const items = latest.current.s.drawings.slice();
        items[drag.idx] = temp;
        latest.current.save(items);
      }
      temp = null;
      drag = null;
      dirty = true;
      setTool("cursor");
    }
    const keys = (e: KeyboardEvent) => {
      if (e.key === "Escape") trades.cancel();
      if (e.target instanceof HTMLInputElement) return;
      if (e.key === "Delete") remove();
      if (e.key === "Escape") {
        temp = null;
        drag = null;
        select(-1);
        setTool("cursor");
        dirty = true;
      }
    };
    const handlers = {
      pointerdown: down,
      pointermove: move,
      pointerup: up,
      pointercancel: up,
      lostpointercapture: trades.up,
    };
    for (const [n, f] of Object.entries(handlers))
      el.addEventListener(n, f as EventListener, true);
    window.addEventListener("keydown", keys);
    window.addEventListener("blur", trades.cancel);
    return () => {
      cancelAnimationFrame(raf);
      trades.destroy();
      window.removeEventListener("blur", trades.cancel);
      chart.remove();
      window.removeEventListener("keydown", keys);
      for (const [n, f] of Object.entries(handlers))
        el.removeEventListener(n, f as EventListener, true);
    };
  }, []);
  useEffect(() => actions.current.update(), [bars, s, selected, tool]);
  return (
    <div className="plot">
      <aside>
        {tools.map(([key, title, Icon]) => (
          <button
            key={key}
            className={tool === key ? "on" : ""}
            title={title}
            aria-label={title}
            onClick={() => setTool(key)}
          >
            <Icon size={18} />
          </button>
        ))}
        <hr />
        <button
          title="Удалить фигуру"
          disabled={selected < 0}
          onClick={() => actions.current.remove()}
        >
          <Trash2 size={17} />
        </button>
        <button title="Сбросить вид" onClick={() => actions.current.reset()}>
          <RotateCcw size={17} />
        </button>
      </aside>
      <div className="surface">
        <div className="host" ref={host} />
        <canvas ref={overlay} />
        {children}
      </div>
    </div>
  );
}
