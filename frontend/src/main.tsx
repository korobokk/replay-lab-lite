import { useEffect, useRef, useState, FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowRight,
  ArrowLeft,
  ChevronRight,
  Plus,
  Download,
  LogOut,
  SlidersHorizontal,
  Trash2,
  X,
  RefreshCw,
  BookOpen,
  ChartCandlestick,
  LockKeyhole,
  FastForward,
  Power,
  Pencil,
} from "lucide-react";
import { Chart } from "./Chart";
import {
  Bar,
  Session,
  Order,
  User,
  Trade,
  Job,
  Shape,
  frames,
  label,
  stamp,
  fmt,
  usd,
  pnl,
  openPnl,
  color,
  price,
} from "./types";
import "./theme.css";

type Data = Record<string, any>;
type Run = (cmd: string, data?: Data) => Promise<Data | undefined>;
let socket: WebSocket;
let lane = Promise.resolve();
let wait: undefined | ((r: Data) => void);
function connect() {
  const ws = new WebSocket(location.origin.replace(/^http/, "ws") + "/api/ws");
  ws.onmessage = (e) => {
    const f = wait;
    wait = undefined;
    f?.(JSON.parse(e.data));
  };
  ws.onclose = () => {
    if (ws === socket && wait) {
      wait({ error: "Связь прервана. Обновите страницу для сверки состояния" });
      wait = undefined;
    }
  };
  return ws;
}
function call(cmd: string, data: Data = {}) {
  const op = lane.then(
    () =>
      new Promise<Data>((resolve) => {
        if (!socket || socket.readyState >= 2) socket = connect();
        wait = resolve;
        const send = () => socket.send(JSON.stringify({ ...data, cmd }));
        if (socket.readyState === 1) send();
        else socket.onopen = send;
      }),
  );
  lane = op.then(() => new Promise<void>((r) => setTimeout(r, 25)));
  return op;
}
const logo = (
  <strong className="logo">
    <i>
      <Activity size={20} strokeWidth={2.6} />
    </i>
    Replay Lab <em>LITE</em>
  </strong>
);
function Login({ done }: { done: () => void }) {
  const [register, toggle] = useState(false),
    [error, set] = useState("");
  async function enter(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    set("");
    const data = Object.fromEntries(new FormData(e.currentTarget));
    try {
      const r = await fetch("/api/auth/" + (register ? "register" : "login"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      });
      if (!r.ok) {
        set(
          r.status === 429
            ? "Лимит запросов. Подождите минуту."
            : (await r.json()).error,
        );
        return;
      }
      socket?.close();
      done();
    } catch {
      set("Сервис недоступен");
    }
  }
  return (
    <div className="auth">
      <section>
        {logo}
        <h1>
          Проверяйте идеи
          <br />
          на истории <span>рынка.</span>
        </h1>
        <p>
          Свечи Bybit, ручное воспроизведение и личный журнал. Без реальных
          денег.
        </p>
        <svg viewBox="0 0 450 130" aria-hidden>
          {Array.from({ length: 34 }, (_, i) => {
            const h = 14 + Math.abs(Math.cos(i * 3.4)) * 23,
              y = 99 - i * 2.15 + Math.sin(i * 0.53) * 15;
            return (
              <g
                key={i}
                style={{
                  color: Math.cos(i * 0.53) > 0.4 ? "#f56374" : "#26bd9b",
                }}
              >
                <path
                  d={
                    "M" + (6 + i * 13) + " " + (y - h / 2 - 9) + "v" + (h + 17)
                  }
                  stroke="currentColor"
                />
                <rect
                  x={2 + i * 13}
                  y={y - h / 2}
                  width={8}
                  height={h}
                  rx={1}
                  fill="currentColor"
                />
              </g>
            );
          })}
        </svg>
      </section>
      <form onSubmit={enter} className="panel">
        <div className="eyebrow">
          <LockKeyhole size={15} />
          Личный кабинет
        </div>
        <h2>{register ? "Регистрация" : "Войти в Replay Lab"}</h2>
        <label>
          Электронная почта
          <input
            type="email"
            name="email"
            autoComplete="email"
            placeholder="name@example.com"
            required
          />
        </label>
        <label>
          Пароль
          <input
            type="password"
            name="password"
            placeholder="Не менее 8 символов"
            autoComplete={register ? "new-password" : "current-password"}
            required
            minLength={8}
            maxLength={128}
          />
        </label>
        {error && <p className="down">{error}</p>}
        <button className="gold">
          {register ? "Зарегистрироваться" : "Войти"}
          <ArrowRight size={17} />
        </button>
        <button
          type="button"
          className="quiet"
          onClick={() => {
            toggle(!register);
            set("");
          }}
        >
          {register ? "Уже есть аккаунт? Войти" : "Создать аккаунт"}
        </button>
      </form>
    </div>
  );
}

function Options({
  s,
  pairs,
  onSave,
  close,
}: {
  s?: Session;
  pairs: string[];
  onSave: (d: Data) => void;
  close: () => void;
}) {
  const [symbol, choose] = useState(s?.symbol || "BTCUSDT");
  const [relative, rel] = useState(s?.relative ?? false);
  function apply(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(e.currentTarget)) as Data;
    d.days = +d.days;
    d.tf = +d.tf;
    d.relative = relative;
    d.symbol = symbol;
    if (!s) d.started = Date.parse(d.started + "Z") / 60000;
    if (
      s &&
      symbol !== s.symbol &&
      !confirm(
        "Закрыть все позиции по текущей цене, отменить заявки и убрать рисунки со старой пары?",
      )
    )
      return;
    onSave(d);
  }
  return (
    <div
      className="shade"
      onMouseDown={(e) => e.target === e.currentTarget && close()}
    >
      <form className="panel modal" onSubmit={apply}>
        <div className="row">
          <h2>{s ? "Параметры" : "Новая сессия"}</h2>
          <button className="icon" type="button" onClick={close}>
            <X size={18} />
          </button>
        </div>
        <label>
          Название
          <input
            name="name"
            required
            maxLength={60}
            defaultValue={s?.name}
            placeholder="Пробой диапазона"
          />
        </label>
        <div className="grid">
          <label>
            Пара · USDT Perpetual
            <input
              list="pairs"
              value={symbol}
              required
              onChange={(e) => choose(e.target.value.toUpperCase())}
              onFocus={(e) => e.target.select()}
            />
            <datalist id="pairs">
              {pairs.map((x) => (
                <option key={x}>{x}</option>
              ))}
            </datalist>
          </label>
          {!s && (
            <label>
              Капитал · USDT
              <input
                type="number"
                name="capital"
                min={100}
                max={100000}
                step=".01"
                defaultValue="10000"
                required
              />
            </label>
          )}
          <label>
            История · дней
            <input
              type="number"
              name="days"
              min={1}
              max={30}
              defaultValue={s?.days ?? 7}
              required
            />
          </label>
          <label>
            Таймфрейм
            <select name="tf" defaultValue={s?.tf ?? 15}>
              {frames.map((x) => (
                <option key={x} value={x}>
                  {label(x)}
                </option>
              ))}
            </select>
          </label>
        </div>
        {!s && (
          <label>
            Начало тестирования · UTC
            <input
              type="datetime-local"
              name="started"
              defaultValue="2024-08-01T12:00"
              max={new Date().toISOString().slice(0, 16)}
              required
            />
          </label>
        )}
        <div className="row">
          <label>Отображение времени</label>
          <small>{relative ? "T± от старта" : "Дата и время UTC"}</small>
        </div>
        <div className="switch" role="group" aria-label="Отображение времени">
          <button
            type="button"
            aria-pressed={!relative}
            onClick={() => rel(false)}
          >
            Абсолютное
          </button>
          <button
            type="button"
            aria-pressed={relative}
            onClick={() => rel(true)}
          >
            Относительное
          </button>
        </div>
        <button className="gold">
          {s ? "Сохранить" : "Открыть график"}
          <ArrowRight size={17} />
        </button>
      </form>
    </div>
  );
}
function Ticket({ s, run }: { s: Session; run: Run }) {
  const [limit, mode] = useState(false),
    [side, dir] = useState("long");
  const free =
    +s.capital + +s.pnl - s.orders.reduce((v, o) => v + +o.amount, 0);
  async function place(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const values = Object.fromEntries(
      [...new FormData(form)].filter(([, v]) => v !== ""),
    );
    if (await run("order", { ...values, side })) form.reset();
  }
  return (
    <form className="ticket" onSubmit={place}>
      <h3>Новая сделка</h3>
      <div className="switch" role="group" aria-label="Направление">
        {["long", "short"].map((v) => (
          <button
            type="button"
            key={v}
            aria-pressed={side === v}
            className={side === v ? v : ""}
            onClick={() => dir(v)}
          >
            {v === "long" ? "Long" : "Short"}
          </button>
        ))}
      </div>
      <div className="row types">
        {["Маркет", "Лимит"].map((v, i) => (
          <button
            type="button"
            className={limit === !!i ? "on" : ""}
            key={v}
            onClick={() => mode(!!i)}
          >
            {v}{" "}
            <small>
              {s.orders.filter((o) => (o.kind === "limit") === !!i).length}/5
            </small>
          </button>
        ))}
      </div>
      <div className="row">
        <small>Доступно</small>
        <strong>{usd(free)}</strong>
      </div>
      {limit && (
        <label>
          Лимитная цена
          <input name="limit" type="number" min="0" step="any" required />
        </label>
      )}
      <label>
        Объём · USDT
        <input
          name="amount"
          type="number"
          min=".01"
          step=".01"
          required
          placeholder="0.00"
        />
      </label>
      <label>
        Stop Loss
        <input
          name="sl"
          type="number"
          min="0"
          step="any"
          placeholder="Цена стопа"
        />
      </label>
      <label>
        Take Profit
        <input
          name="tp"
          type="number"
          min="0"
          step="any"
          placeholder="Цена цели"
        />
      </label>
      <button className={side}>
        {limit ? "Поставить лимит" : "Открыть"} ·{" "}
        {side === "long" ? "Long" : "Short"}
      </button>
      <small>Комиссия 0% · Расчёт по 1m</small>
    </form>
  );
}

function ProtectionEditor({
  s,
  order,
  run,
  close,
}: {
  s: Session;
  order: Order;
  run: Run;
  close: () => void;
}) {
  async function apply(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    if (
      await run("protect", {
        order: order.id,
        sl: form.get("sl") || null,
        tp: form.get("tp") || null,
      })
    )
      close();
  }
  const long = order.side === "long";
  return (
    <div
      className="shade"
      onMouseDown={(e) => e.target === e.currentTarget && close()}
    >
      <form
        className="panel modal protection"
        role="dialog"
        aria-modal="true"
        aria-label="Стоп и тейк"
        onSubmit={apply}
        onKeyDown={(e) => e.key === "Escape" && close()}
      >
        <div className="row">
          <h2>Стоп и тейк</h2>
          <button
            type="button"
            className="icon"
            aria-label="Отмена"
            onClick={close}
          >
            <X size={18} />
          </button>
        </div>
        <div className="row">
          <strong className={long ? "up" : "down"}>
            {s.symbol} · {order.side.toUpperCase()}
          </strong>
          <strong>{usd(order.amount)}</strong>
        </div>
        <div className="row">
          <small>Вход: {price(order.entry)}</small>
          <small>Сейчас: {price(s.last_price)}</small>
        </div>
        <div className="grid">
          <label>
            <span className="down">Stop Loss</span>
            <input
              name="sl"
              type="number"
              step="any"
              min="0"
              autoFocus
              defaultValue={order.sl ?? ""}
              placeholder={long ? "Ниже цены" : "Выше цены"}
            />
          </label>
          <label>
            <span className="up">Take Profit</span>
            <input
              name="tp"
              type="number"
              step="any"
              min="0"
              defaultValue={order.tp ?? ""}
              placeholder={long ? "Выше цены" : "Ниже цены"}
            />
          </label>
        </div>
        <small>
          Чтобы снять уровень, очистите его поле. Изменения действуют со
          следующей минуты.
        </small>
        <button className="gold">Сохранить уровни</button>
      </form>
    </div>
  );
}

function Terminal({
  s,
  bars,
  run,
  options,
  notice,
}: {
  s: Session;
  bars: Bar[];
  run: Run;
  options: () => void;
  notice: React.ReactNode;
}) {
  const [editing, edit] = useState<string>();
  const position = s.orders.find((o) => o.id === editing && o.opened !== null);
  return (
    <main className="desk">
      <div className="market">
        <div className="strip">
          <button className="pair" onClick={options}>
            {s.symbol}
            <SlidersHorizontal size={15} />
          </button>
          <strong className="quote">{price(s.last_price)}</strong>
          <div className="frames">
            {frames.map((n) => (
              <button
                className={s.tf === n ? "on" : ""}
                key={n}
                onClick={() =>
                  run("settings", {
                    ...s,
                    tf: n,
                    orders: undefined,
                    drawings: undefined,
                  })
                }
              >
                {label(n)}
              </button>
            ))}
          </div>
          <small>{s.days}д истории</small>
          <strong className="right">{usd(+s.capital + +s.pnl)}</strong>
          <span className={color(+s.pnl)}>{pnl(s.pnl)}</span>
        </div>
        <Chart
          key={s.symbol}
          s={s}
          bars={bars}
          save={(items: Shape[]) => run("draw", { items })}
          protect={(o, level, value) =>
            run("protect", {
              order: o.id,
              sl: o.sl,
              tp: o.tp,
              [level]: value,
            })
          }
        >
          {notice}
        </Chart>
        <div className="strip replay">
          <FastForward size={15} />
          <strong>{stamp(s.cursor_min, s)}</strong>
          <div className="frames">
            {frames.map((n) => (
              <button key={n} onClick={() => run("step", { minutes: n })}>
                +{label(n)}
              </button>
            ))}
          </div>
        </div>
      </div>
      <Ticket s={s} run={run} />
      <section className="orders">
        <h3>
          Позиции и заявки <small>{s.orders.length}/10</small>
        </h3>
        {!s.orders.length ? (
          <p>Нет открытых позиций и лимитных заявок</p>
        ) : (
          <table>
            <thead>
              <tr>
                {[
                  "Сторона",
                  "Состояние",
                  "Объём",
                  "Вход",
                  "SL",
                  "TP",
                  "PnL",
                  "",
                ].map((v) => (
                  <th key={v}>{v}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {s.orders.map((o, index) => {
                const net = openPnl(o, s.last_price);
                const protectedEntry =
                  o.sl !== null &&
                  (o.side === "long" ? +o.sl >= +o.entry : +o.sl <= +o.entry);
                return (
                  <tr key={o.id}>
                    <td className={o.side === "long" ? "up" : "down"}>
                      {s.orders.length > 1 && <small>#{index + 1} </small>}
                      {o.side.toUpperCase()}
                    </td>
                    <td>{o.opened ? "Открыта" : "Лимит"}</td>
                    <td data-label="Объём">{usd(o.amount)}</td>
                    <td data-label="Вход">{price(o.entry)}</td>
                    <td data-label="SL">{o.sl ? price(o.sl) : "—"}</td>
                    <td data-label="TP">{o.tp ? price(o.tp) : "—"}</td>
                    <td data-label="PnL" className={o.opened ? color(net) : ""}>
                      {o.opened ? pnl(net) : "—"}
                    </td>
                    <td>
                      <div className="order-actions">
                        {o.opened !== null && (
                          <>
                            <button
                              onClick={() => edit(o.id)}
                              title="Добавить или изменить стоп и тейк"
                            >
                              <Pencil size={12} /> SL / TP
                            </button>
                            <button
                              className="breakeven"
                              disabled={protectedEntry || net <= 0}
                              title={
                                protectedEntry
                                  ? "Стоп уже на цене входа или лучше"
                                  : net <= 0
                                    ? "Доступно, когда позиция в прибыли"
                                    : "Перевести в безубыток: стоп на " +
                                      price(o.entry)
                              }
                              onClick={() => run("breakeven", { order: o.id })}
                            >
                              {protectedEntry && +o.sl! === +o.entry
                                ? "В безубытке"
                                : "В безубыток"}
                            </button>
                          </>
                        )}
                        <button onClick={() => run("exit", { order: o.id })}>
                          {o.opened ? "Закрыть" : "Отменить"}
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>
      {position && (
        <ProtectionEditor
          order={position}
          s={s}
          run={run}
          close={() => edit(undefined)}
        />
      )}
    </main>
  );
}

function Journal({
  s,
  rows,
  jobs,
  run,
}: {
  s: Session;
  rows: Trade[];
  jobs: Job[];
  run: Run;
}) {
  const [pair, pick] = useState(""),
    [sign, choose] = useState(0),
    [days, period] = useState(0);
  const filtered = rows.filter(
    (t) =>
      (!pair || pair === t.symbol) &&
      (!sign || sign * +t.profit > 0) &&
      (!days || t.closed >= s.cursor_min - days * 1440),
  );
  return (
    <main className="page">
      <div className="row">
        <div>
          <div className="eyebrow">
            {s.closed ? "Завершена" : s.name} ·{" "}
            {s.relative ? "Относительное время" : "UTC"}
          </div>
          <h1>Журнал сделок</h1>
        </div>
        <button className="gold" onClick={() => run("export")}>
          <Download size={16} />
          Экспорт CSV
        </button>
      </div>
      <div className="filters">
        <select value={pair} onChange={(e) => pick(e.target.value)}>
          <option value="">Все пары</option>
          {[...new Set(rows.map((r) => r.symbol))].map((p) => (
            <option key={p}>{p}</option>
          ))}
        </select>
        <select onChange={(e) => choose(+e.target.value)}>
          <option value="0">Любой результат</option>
          <option value="1">Прибыль</option>
          <option value="-1">Убыток</option>
        </select>
        <select onChange={(e) => period(+e.target.value)}>
          <option value="0">Весь период</option>
          {[1, 7, 30].map((n) => (
            <option key={n} value={n}>
              {n} дн. до курсора
            </option>
          ))}
        </select>
        <strong className="right">Сделок: {filtered.length}</strong>
        <strong className={color(+s.pnl)}>{pnl(s.pnl)}</strong>
      </div>
      <div className="table">
        <table>
          <thead>
            <tr>
              {[
                "Пара",
                "Сторона",
                "Объём",
                "Открытие",
                "Вход",
                "SL",
                "TP",
                "Закрытие",
                "Выход",
                "PnL",
                "Причина",
              ].map((v) => (
                <th key={v}>{v}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filtered.map((t) => (
              <tr key={t.id}>
                <td>{t.symbol}</td>
                <td className={t.side === "long" ? "up" : "down"}>
                  {t.side.toUpperCase()}
                </td>
                <td>{usd(t.amount)}</td>
                <td>{stamp(t.opened, s)}</td>
                <td>{price(t.entry)}</td>
                <td>{t.sl || "—"}</td>
                <td>{t.tp || "—"}</td>
                <td>{stamp(t.closed, s)}</td>
                <td>{price(t.exit)}</td>
                <td className={color(+t.profit)}>{pnl(t.profit)}</td>
                <td>
                  {(
                    {
                      manual: "Вручную",
                      finish: "Завершение",
                      switch: "Смена пары",
                    } as Data
                  )[t.reason] || t.reason}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!filtered.length && <p>Здесь появятся закрытые сделки этой сессии</p>}
      </div>
      {!!jobs.length && (
        <>
          <h3>Выгрузки всего журнала</h3>
          <div className="filters">
            {jobs.map((j) => (
              <button
                key={j.id}
                onClick={() =>
                  j.status === "done"
                    ? run("download", { job: j.id })
                    : run("journal")
                }
              >
                {j.status === "done" ? (
                  <Download size={15} />
                ) : (
                  <RefreshCw size={15} />
                )}
                #{j.id} · {j.relative ? "T+" : "UTC"} ·{" "}
                {j.status === "done" ? "Скачать" : "Обновить статус"}
              </button>
            ))}
          </div>
        </>
      )}
    </main>
  );
}

function Admin({ users, me, run }: { users: User[]; me: User; run: Run }) {
  return (
    <main className="page">
      <h1>Пользователи</h1>
      <form
        className="filters"
        onSubmit={(e) => {
          e.preventDefault();
          run("invite", Object.fromEntries(new FormData(e.currentTarget)));
        }}
      >
        <input name="email" placeholder="Email" type="email" required />
        <input
          name="password"
          placeholder="Пароль"
          type="password"
          minLength={8}
          required
        />
        <button className="gold">Создать</button>
      </form>
      {users.map((u) => (
        <div key={u.id} className="card">
          <strong>{u.email}</strong>
          <div className="right" />
          <select
            disabled={u.id === me.id}
            value={u.role}
            onChange={(e) =>
              run("role", {
                target: u.id,
                role: e.target.value,
                active: u.active,
              })
            }
          >
            <option value="user">Пользователь</option>
            <option value="admin">Администратор</option>
          </select>
          <button
            disabled={u.id === me.id}
            onClick={() =>
              run("role", { target: u.id, role: u.role, active: !u.active })
            }
          >
            {u.active ? "Блокировать" : "Разблокировать"}
          </button>
        </div>
      ))}
    </main>
  );
}

function App() {
  const [view, go] = useState("boot"),
    [error, err] = useState(""),
    [busy, loading] = useState(false),
    [modal, show] = useState(false);
  const [demo, setDemo] = useState(false),
    [pairs, setPairs] = useState<string[]>([]),
    [me, setMe] = useState<User>();
  const [sessions, list] = useState<Session[]>([]),
    [s, session] = useState<Session>(),
    [bars, history] = useState<Bar[]>([]);
  const [rows, journal] = useState<Trade[]>([]),
    [jobs, queue] = useState<Job[]>([]),
    [users, accounts] = useState<User[]>([]);
  const pending = useRef(false);
  const run: Run = async (cmd, data = {}) => {
    if (pending.current) {
      err("Дождитесь завершения предыдущей команды");
      return;
    }
    pending.current = true;
    err("");
    loading(true);
    try {
      const out = await call(cmd, { sid: s?.id, version: s?.version, ...data });
      if (out.error) {
        err(out.error);
        return;
      }
      if (out.login) {
        go("login");
        session(undefined);
        history([]);
        list([]);
        accounts([]);
        journal([]);
        queue([]);
        setMe(undefined);
        return;
      }
      if (out.user) {
        setMe(out.user);
        setDemo(out.demo);
        list(out.sessions);
        session(undefined);
        history([]);
        go("list");
      }
      if (out.symbols) {
        setPairs(out.symbols);
        show(true);
      }
      if (out.users) {
        accounts(out.users);
        go("admin");
      }
      if (out.session) {
        session(out.session);
        show(false);
      }
      if (out.bars) {
        history(out.bars);
        go("chart");
      }
      if (out.delta)
        history((prev) =>
          [...prev, ...out.delta].slice(-out.session.days * 1440),
        );
      if (out.rows) {
        journal(out.rows);
        queue(out.jobs);
        go("journal");
        history([]);
      }
      if (out.csv) {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(
          new Blob([out.csv], { type: "text/csv;charset=utf-8" }),
        );
        a.download = "journal-" + s?.id + "-" + data.job + ".csv";
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      }
      if (["delete", "finish"].includes(cmd)) {
        pending.current = false;
        await run("list");
      }
      return out;
    } finally {
      loading(false);
      pending.current = false;
    }
  };
  useEffect(() => {
    run("list");
  }, []);
  async function logout() {
    const r = await fetch("/api/auth/logout", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "null",
    });
    if (!r.ok) {
      err("Не удалось выйти, повторите через минуту");
      return;
    }
    socket.close();
    session(undefined);
    history([]);
    list([]);
    setMe(undefined);
    go("login");
  }
  if (view === "login")
    return (
      <Login
        done={() => {
          go("boot");
          run("list");
        }}
      />
    );
  const options = () => run("symbols");
  const active = sessions.filter((t) => !t.closed).length;
  const notice = error ? (
    <button className="toast" onClick={() => err("")}>
      <span role="alert">{error}</span>
      <X size={15} />
    </button>
  ) : busy ? (
    <div className="loading" role="status">
      Загрузка…
    </div>
  ) : null;
  return (
    <>
      <header>
        {logo}
        {s ? (
          <>
            <button
              className="back"
              title="К сессиям"
              onClick={() => run("list")}
            >
              <ArrowLeft size={16} />
              <span>{s.name}</span>
            </button>
            {!s.closed && (
              <button
                className={view === "chart" ? "on" : ""}
                onClick={() => view !== "chart" && run("chart")}
              >
                <ChartCandlestick size={16} />
                График
              </button>
            )}
            <button
              className={view === "journal" ? "on" : ""}
              onClick={() => run("journal")}
            >
              <BookOpen size={16} />
              Журнал
            </button>
            {!s.closed && (
              <button
                className="finish right"
                onClick={() =>
                  confirm(
                    "Завершить сессию? Все позиции закроются по текущей цене, лимитки отменятся. Останется только журнал.",
                  ) && run("finish")
                }
              >
                <Power size={15} />
                Завершить
              </button>
            )}
          </>
        ) : (
          <>
            <button
              className={view === "list" ? "on" : ""}
              onClick={() => run("list")}
            >
              Сессии
            </button>
            {me?.role === "admin" && (
              <button
                className={view === "admin" ? "on" : ""}
                onClick={() => run("users")}
              >
                Пользователи
              </button>
            )}
          </>
        )}
        {demo && <em>ДЕМО</em>}
        <small className={s ? "account" : "account right"}>{me?.email}</small>
        <button className="icon" title="Выйти" onClick={logout}>
          <LogOut size={17} />
        </button>
      </header>
      {view === "list" && (
        <main className="page">
          <div className="row">
            <div>
              <div className="eyebrow">Рабочее пространство</div>
              <h1>Мои сессии</h1>
            </div>
            <button className="gold" disabled={active >= 2} onClick={options}>
              <Plus size={18} />
              Новая сессия
            </button>
          </div>
          {[false, true].map((closed) => (
            <section key={String(closed)}>
              <h3>
                {closed ? "Завершённые" : "Активные"}{" "}
                <small>
                  {closed ? sessions.length - active : active + " / 2"}
                </small>
              </h3>
              {sessions
                .filter((t) => t.closed === closed)
                .map((t) => (
                  <article key={t.id} className="card">
                    <div className="symbol">{t.symbol.slice(0, 1)}</div>
                    <div className="title">
                      <strong>{t.name}</strong>
                      <small>{t.symbol}</small>
                    </div>
                    <div>
                      <small>Баланс</small>
                      <strong>{usd(+t.capital + +t.pnl)}</strong>
                    </div>
                    <div>
                      <small>PnL</small>
                      <strong className={color(+t.pnl)}>{pnl(t.pnl)}</strong>
                    </div>
                    {!closed && (
                      <button
                        title="Удалить пустую сессию"
                        className="icon"
                        onClick={() =>
                          confirm("Удалить пустую сессию?") &&
                          run("delete", { sid: t.id, version: t.version })
                        }
                      >
                        <Trash2 size={16} />
                      </button>
                    )}
                    <button
                      onClick={() =>
                        run(closed ? "journal" : "chart", { sid: t.id })
                      }
                    >
                      {closed ? "Журнал" : "Продолжить"}
                      <ChevronRight size={16} />
                    </button>
                  </article>
                ))}
              {!sessions.some((t) => t.closed === closed) && (
                <div className="empty">
                  {closed
                    ? "После завершения здесь останутся журналы ваших сессий."
                    : "Создайте сессию, чтобы открыть график и начать тестирование."}
                </div>
              )}
            </section>
          ))}
          <footer>
            {demo
              ? "Автономный режим · Синтетические свечи"
              : "Bybit · USDT Perpetual"}{" "}
            · Графики{" "}
            <a
              href="https://www.tradingview.com/"
              target="_blank"
              rel="noreferrer"
            >
              TradingView Lightweight Charts™
            </a>
          </footer>
        </main>
      )}
      {view === "chart" && s && (
        <Terminal
          s={s}
          bars={bars}
          run={run}
          options={options}
          notice={modal ? null : notice}
        />
      )}
      {view === "journal" && s && (
        <Journal s={s} rows={rows} jobs={jobs} run={run} />
      )}
      {view === "admin" && me && <Admin users={users} me={me} run={run} />}
      {modal && (
        <Options
          s={s}
          pairs={pairs}
          close={() => show(false)}
          onSave={(d) => run(s ? "settings" : "create", d)}
        />
      )}
      {(modal || view !== "chart") && notice}
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
