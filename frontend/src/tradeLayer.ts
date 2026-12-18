import type { Order, Session } from "./types";
import { openPnl, pnl, price } from "./types";

type Level = "entry" | "sl" | "tp";
type Handle = {
  order: Order;
  level: Level;
  button: HTMLButtonElement;
  y: number;
};
type Drag = { handle: Handle; id: number; start: number; version: number };
export type Protect = (
  order: Order,
  level: "sl" | "tp",
  value: string,
) => Promise<unknown>;

const label = { entry: "Вход", sl: "Стоп", tp: "Тейк" };
const direction = (o: Order) => (o.side === "long" ? 1 : -1);

// Keep the preview local. The saved position changes only on a server response.
export function tradeLayer(
  host: HTMLDivElement,
  state: () => {
    s: Session;
    protect: Protect;
    enabled: boolean;
  },
  toY: (price: number) => number,
  toPrice: (y: number) => number,
  precision: () => number,
) {
  const layer = document.createElement("div");
  layer.className = "trade-layer";
  const preview = document.createElement("div");
  preview.className = "trade-preview";
  preview.hidden = true;
  const info = document.createElement("span");
  preview.append(info);
  host.append(layer);
  let handles: Handle[] = [],
    active: Drag | undefined;
  let previous: Session | undefined;
  let pending = false;
  function refresh() {
    const { s, enabled } = state();
    layer.classList.toggle("passive", !enabled);
    if (active && (!enabled || active.version !== s.version)) cancel();
    if (s === previous) return;
    previous = s;
    handles = [];
    layer.replaceChildren(preview);
    for (const [index, order] of s.orders.entries()) {
      if (order.opened === null) continue;
      const side = order.side.toUpperCase();
      for (const level of ["entry", "sl", "tp"] as const) {
        if (order[level] === null) continue;
        const button = document.createElement("button");
        button.type = "button";
        button.className = "trade-handle";
        button.dataset.level = level;
        button.dataset.side = order.side;
        button.dataset.index = String(index + 1);
        button.title =
          label[level] +
          " · " +
          side +
          " · " +
          price(order[level]) +
          " · " +
          price(order.amount) +
          " USDT\n" +
          (level === "entry"
            ? "Потяните от входа: " +
              (direction(order) > 0 ? "↑ TP · ↓ SL" : "↑ SL · ↓ TP")
            : "Потяните вверх или вниз для изменения");
        button.textContent =
          (s.orders.length > 1 ? "#" + (index + 1) + "  " : "") +
          (level === "entry"
            ? pnl(openPnl(order, s.last_price)) + "  ·  " + side
            : level === "sl" && Number(order.sl) === +order.entry
              ? "SL · Б/У"
              : level.toUpperCase());
        const quote = document.createElement("span");
        quote.textContent = price(Number(order[level]).toFixed(precision()));
        button.append(quote);
        button.tabIndex = -1;
        layer.append(button);
        handles.push({ order, level, button, y: 0 });
      }
    }
  }
  function layout(w: number, h: number) {
    layer.style.width = w + "px";
    layer.style.height = h + "px";
    const visible: Handle[] = [];
    for (const handle of handles) {
      handle.y = toY(+handle.order[handle.level]!);
      const show = handle.y >= 0 && handle.y < h;
      handle.button.hidden = !show;
      if (show) visible.push(handle);
    }
    // Stack coinciding stops/entries as separate targets instead of picking an arbitrary order.
    visible.sort((a, b) => a.y - b.y);
    const gap = Math.min(23, (h - 2) / Math.max(1, visible.length));
    let bottom = 0;
    const tops = visible.map((handle) => {
      const top = Math.max(bottom, handle.y - gap / 2);
      bottom = top + gap;
      return top;
    });
    bottom = h;
    for (let i = visible.length - 1; i >= 0; i--) {
      const { button } = visible[i];
      const top = Math.min(tops[i], bottom - gap);
      button.style.top = Math.round(top) + "px";
      button.style.height = Math.max(1, gap - 2) + "px";
      const dy = visible[i].y - top - (gap - 2) / 2;
      button.style.setProperty("--stem", Math.hypot(dy, 10) + "px");
      button.style.setProperty("--angle", Math.atan2(dy, 10) + "rad");
      bottom = top;
    }
  }

  function find(e: PointerEvent) {
    if (!handles.length) return;
    const bounds = layer.getBoundingClientRect();
    const y = e.clientY - bounds.top;
    if (
      e.clientX < bounds.left ||
      e.clientX > bounds.right ||
      y < 0 ||
      y > bounds.height
    )
      return;
    const tag = handles.find((h) => h.button === e.target);
    if (tag) return tag;
    const near = handles.filter(
      (h) => !h.button.hidden && Math.abs(h.y - y) <= 5,
    );
    // Exact overlap is only safe on a badge; entry + its own BE stop share the entry gesture.
    if (near.length === 1) return near[0];
    if (
      near.length === 2 &&
      near[0].order === near[1].order &&
      near[0].y === near[1].y
    )
      return near.find((h) => h.level === "entry");
  }

  function down(e: PointerEvent) {
    if (!state().enabled || pending || e.button !== 0 || !e.isPrimary || active)
      return false;
    const handle = find(e);
    if (!handle) return false;
    e.stopPropagation();
    e.preventDefault();
    active = {
      handle,
      id: e.pointerId,
      start: e.clientY,
      version: state().s.version,
    };
    host.setPointerCapture(e.pointerId);
    host.classList.add("trade-grab");
    handle.button.classList.add("grabbed");
    return true;
  }
  function project(e: PointerEvent, drag: Drag) {
    const bounds = layer.getBoundingClientRect();
    const y = e.clientY - bounds.top;
    if (
      Math.abs(e.clientY - drag.start) < 4 ||
      y < 0 ||
      y >= bounds.height ||
      e.clientX < bounds.left ||
      e.clientX >= bounds.right
    )
      return;
    const { order, level } = drag.handle;
    const value = toPrice(y).toFixed(precision());
    const amount = Number(value);
    if (!Number.isFinite(amount) || amount <= 0) return;
    const long = direction(order) > 0;
    const profitSide = (amount - +order.entry) * direction(order) > 0;
    const key = level === "entry" ? (profitSide ? "tp" : "sl") : level;
    const above = (key === "tp") === long;
    const market = +state().s.last_price;
    const valid = above ? amount > market : amount < market;
    return { value, key, valid, above, order, y } as const;
  }
  function move(e: PointerEvent) {
    if (!active) {
      host.classList.toggle(
        "trade-hover",
        state().enabled && !e.buttons && !!find(e),
      );
      return false;
    }
    if (e.pointerId !== active.id) return true;
    e.stopPropagation();
    const draft = project(e, active);
    preview.hidden = !draft;
    if (!draft) return true;
    const { value, key, valid, above, order, y } = draft;
    preview.style.top = y + "px";
    preview.dataset.level = key;
    preview.classList.toggle("invalid", !valid);
    preview.classList.toggle("below", y < 40);
    info.textContent =
      key.toUpperCase() +
      "  ·  " +
      price(value) +
      "  ·  " +
      (valid
        ? pnl(openPnl(order, value))
        : above
          ? "Выше текущей цены"
          : "Ниже текущей цены");
    return true;
  }

  function cancel() {
    const drag = active;
    active = undefined;
    preview.hidden = true;
    host.classList.remove("trade-hover", "trade-grab");
    drag?.handle.button.classList.remove("grabbed");
    if (drag && host.hasPointerCapture(drag.id))
      host.releasePointerCapture(drag.id);
  }
  function up(e: PointerEvent) {
    if (!active || e.pointerId !== active.id) return false;
    const draft =
      e.type === "pointerup" && active.version === state().s.version
        ? project(e, active)
        : undefined;
    cancel();
    if (draft?.valid && Number(draft.order[draft.key]) !== +draft.value) {
      pending = true;
      state()
        .protect(draft.order, draft.key, draft.value)
        .finally(() => {
          pending = false;
        });
    }
    return true;
  }
  return {
    refresh,
    layout,
    down,
    move,
    up,
    cancel,
    destroy() {
      cancel();
      layer.remove();
    },
  };
}
