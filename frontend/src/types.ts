export type Bar = [number, string, string, string, string];
export type Point = { t: number; p: number };
export type Tool = "line" | "level" | "rect" | "arrow";
export type Shape = { tool: Tool; a: Point; b: Point };
export type Order = {
  id: string;
  kind: string;
  side: string;
  entry: string;
  sl: string | null;
  tp: string | null;
  opened: number | null;
  amount: string;
};
export type Session = {
  id: number;
  name: string;
  symbol: string;
  capital: string;
  pnl: string;
  started: number;
  cursor_min: number;
  tf: number;
  relative: boolean;
  closed: boolean;
  days: number;
  version: number;
  last_price: string;
  orders: Order[];
  drawings: Shape[];
};
export type User = { id: number; email: string; role: string; active: boolean };
export type Trade = {
  id: number;
  symbol: string;
  side: string;
  amount: string;
  entry: string;
  exit: string;
  sl: string;
  tp: string;
  opened: number;
  closed: number;
  profit: string;
  reason: string;
};
export type Job = { id: number; status: string; relative: boolean };
export const frames = [1, 5, 15, 60, 240];
export const label = (n: number) => (n < 60 ? n + "m" : n / 60 + "h");
export const fmt = (n: any, d = 2) =>
  Number(n).toLocaleString("ru-RU", {
    minimumFractionDigits: d,
    maximumFractionDigits: d,
  });
export const usd = (n: any) => fmt(n) + " $";
export const price = (n: any) =>
  Number(n).toLocaleString("ru-RU", { maximumFractionDigits: 10 });
export const pnl = (n: any) =>
  Math.abs(+n) < 0.005 ? usd(0) : (n > 0 ? "+" : "") + usd(n);
export const openPnl = (o: Order, current: string) =>
  ((+current - +o.entry) / +o.entry) * +o.amount * (o.side === "long" ? 1 : -1);
export const color = (n: any) =>
  Number(n) > 0 ? "up" : Number(n) < 0 ? "down" : "";
export function stamp(t: number, s: Session) {
  const delta = t - s.started,
    m = Math.abs(delta);
  return s.relative
    ? "T" +
        (delta < 0 ? "−" : "+") +
        Math.floor(m / 1440) +
        "д " +
        String(Math.floor(m / 60) % 24).padStart(2, "0") +
        ":" +
        String(Math.floor(m % 60)).padStart(2, "0")
    : new Date(t * 60000).toISOString().slice(0, 16).replace("T", " ") + " UTC";
}
