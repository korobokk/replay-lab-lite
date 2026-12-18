// Run from frontend against the disposable demo container only.
import { chromium } from "playwright";
import { randomBytes } from "node:crypto";
import { existsSync } from "node:fs";
import assert from "node:assert/strict";
const exe =
  process.env.LOCALAPPDATA +
  "/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe";
const browser = await chromium.launch(
  existsSync(exe) ? { executablePath: exe } : {},
);
const p = await browser.newPage({ viewport: { width: 1440, height: 900 } });
p.setDefaultTimeout(7500);
const errors = [];
p.on("pageerror", (e) => errors.push(e.message));
const shot = (name) =>
  p.screenshot({ path: "../.local/chart-" + name + ".png", fullPage: true });
const btn = (name) => p.getByRole("button", { name, exact: true });
const idle = async () => {
  await p.waitForTimeout(140);
  await p.locator(".loading").waitFor({ state: "hidden" });
  assert.equal(
    await p
      .locator(".toast")
      .textContent({ timeout: 200 })
      .catch(() => ""),
    "",
  );
};
const click = async (name) => {
  await btn(name).click();
  await idle();
};
const selected = async (label, other) => {
  assert.equal(await btn(label).getAttribute("aria-pressed"), "true");
  assert.equal(await btn(other).getAttribute("aria-pressed"), "false");
  await p.mouse.move(0, 0);
  await p.waitForTimeout(150);
  const bg = (b) => btn(b).evaluate((e) => getComputedStyle(e).backgroundColor);
  assert.notEqual(await bg(label), await bg(other));
};
// Read candle centres from actual canvas pixels, independently of chart state.
const candles = async () =>
  p
    .locator(".host canvas")
    .first()
    .evaluate((canvas) => {
      const { width: w, height: h } = canvas;
      const data = canvas.getContext("2d").getImageData(0, 0, w, h).data;
      const bars = [];
      const isCandle = (i) =>
        (data[i] === 35 && data[i + 1] === 193 && data[i + 2] === 158) ||
        (data[i] === 242 && data[i + 1] === 91 && data[i + 2] === 105);
      const guide = new Set();
      for (let y = 0; y < h; y++) {
        let count = 0;
        for (let i = y * w * 4; i < (y + 1) * w * 4; i += 4)
          if (isCandle(i)) count++;
        if (count > w / 3) guide.add(y);
      }
      let previous = -2;
      for (let x = 0; x < w; x++) {
        let pixels = 0;
        for (let i = x * 4; i < data.length; i += w * 4) {
          if (isCandle(i) && !guide.has(Math.floor(i / 4 / w))) {
            if (++pixels < 6) continue;
            if (x !== previous + 1) bars.push({ left: x, right: x });
            else bars.at(-1).right = x;
            previous = x;
            break;
          }
        }
      }
      return bars.map((b) => (b.left + b.right) / 2);
    });
const drag = async (x, y, dx, dy = 0) => {
  await p.mouse.move(x, y);
  await p.mouse.down();
  await p.mouse.move(x + dx, y + dy, { steps: 10 });
  await p.mouse.up();
  await p.mouse.move(0, 0);
  await p.waitForTimeout(300);
};
try {
  // Drag actual DOM handles on the rendered chart, checking the outbound WS writes.
  const protections = [];
  p.on("websocket", (ws) =>
    ws.on("framesent", ({ payload }) => {
      const command = JSON.parse(payload);
      if (command.cmd === "protect") protections.push(command);
    }),
  );
  await p.goto("http://localhost:19839/");
  await click("Создать аккаунт");
  await p.fill("[name=email]", randomBytes(8).toString("hex") + "@example.com");
  await p.fill("[name=password]", randomBytes(16).toString("hex"));
  await click("Зарегистрироваться");
  await click("Новая сессия");
  await p.fill("[name=name]", "Пробой диапазона");
  await selected("Абсолютное", "Относительное");
  await click("Относительное");
  await selected("Относительное", "Абсолютное");
  await shot("time");
  await click("Открыть график");
  await p.locator(".surface").waitFor();
  const clock = () => p.locator(".replay strong").textContent();
  assert.match(await clock(), /^T\+0д 00:00/);
  const box = await p.locator(".surface").boundingBox();
  await p.mouse.move(box.x + 750, box.y + 210);
  await p.mouse.wheel(0, -360);
  await p.waitForTimeout(250);
  await drag(box.x + 710, box.y + 200, -230);
  await drag(box.x + box.width - 31, box.y + 200, 0, 60);
  const first = await candles();
  console.log("Anchored", first.length, "bars at", first.at(-1));
  assert(first.length > 10 && first.at(-1) < box.width - 300);
  await shot("anchor");
  for (const step of ["+1m", "+5m", "+15m", "+1h", "+4h"]) {
    await click(step);
    const after = await candles();
    console.log(step, after.length, after.at(-1));
    assert(Math.abs(first.at(-1) - after.at(-1)) <= 1);
    assert(
      Math.abs(first.at(-1) - first.at(-11) - (after.at(-1) - after.at(-11))) <
        2,
    );
  }
  await shot("step");
  await drag(box.x + 115, box.y + 200, 700);
  const before = await candles();
  assert(before.at(-1) > box.width - 120);
  await click("+4h");
  const after = await candles();
  assert(before.length > 50);
  assert(before.filter((x) => after.includes(x)).length / before.length > 0.97);
  console.log("Historical coordinates unchanged", before.length);
  await click("BTCUSDT");
  await click("Абсолютное");
  await click("Сохранить");
  assert.match(await clock(), /UTC$/);
  assert.deepEqual(await candles(), before);
  await click("Сбросить вид");
  await selected("Long", "Short");
  await click("Short");
  await selected("Short", "Long");
  await p.fill(".ticket [name=amount]", "50000");
  await btn("Открыть · Short").click();
  const toast = p.locator(".surface .toast");
  await toast.waitFor();
  const rect = await toast.boundingBox();
  assert(
    Math.abs(rect.x + rect.width / 2 - box.x - box.width / 2) < 2 &&
      rect.y - box.y < 24,
  );
  await shot("alert");
  await toast.click();
  for (const side of ["Short", "Long"]) {
    await click(side);
    await p.fill(".ticket [name=amount]", "1500");
    await click("Открыть · " + side);
  }
  const badge = (side, key) =>
    p.locator(
      '.trade-handle[data-side="' + side + '"][data-level="' + key + '"]',
    );
  const getLevel = async (side, key) =>
    p
      .locator(".orders tbody tr")
      .filter({ hasText: side.toUpperCase() })
      .locator('[data-label="' + key.toUpperCase() + '"]')
      .innerText();
  const bounds = await p.locator(".trade-layer").boundingBox();
  const grab = async (
    side,
    key,
    delta,
    target,
    behavior = "commit",
    line = false,
  ) => {
    const start = await badge(side, key).boundingBox();
    assert(start, "Missing handle: " + side + " " + key);
    const x = line ? bounds.x + 322 : start.x + start.width / 2;
    const y = start.y + start.height / 2;
    const before = protections.length;
    const other = target === "sl" ? "tp" : "sl";
    const untouched = await getLevel(side, other);
    await p.mouse.move(x, y);
    await p.mouse.down();
    await p.mouse.move(x, y + delta, { steps: 10 });
    const preview = p.locator(".trade-preview");
    await preview.waitFor();
    assert.equal(await preview.getAttribute("data-level"), target);
    assert.equal(protections.length, before);
    if (behavior === "invalid")
      assert.match(await preview.innerText(), /текущей цены/);
    else assert.match(await preview.innerText(), /\$/);
    if (behavior === "escape") await p.keyboard.press("Escape");
    if (behavior === "outside") await p.mouse.move(x, bounds.y - 12);
    if (behavior === "commit" && key === "entry" && target === "sl")
      await shot("drag-" + side);
    await p.mouse.up();
    await idle();
    assert.equal(await preview.isVisible(), false);
    assert.equal(protections.length, before + (behavior === "commit" ? 1 : 0));
    if (behavior === "commit") {
      const px = protections.at(-1)[target];
      const shown = (await getLevel(side, target))
        .replace(/\s/g, "")
        .replace(",", ".");
      assert.equal(Number(shown), Number(px));
      assert.equal(await getLevel(side, other), untouched);
    }
  };
  await grab("short", "entry", -46, "sl");
  await grab("short", "entry", 105, "tp");
  await grab("long", "entry", 150, "sl");
  await grab("long", "entry", -48, "tp");
  assert.notEqual(protections[0].order, protections[2].order);
  await grab("long", "sl", -28, "sl", "commit", true);
  await grab("short", "tp", -31, "tp");
  await grab("short", "tp", 50, "tp", "escape");
  await grab("long", "sl", -201, "sl", "invalid");
  await grab("long", "tp", -10, "tp", "outside");
  const saved = await getLevel("long", "sl");
  await p.reload();
  await click("Продолжить");
  assert.equal(await getLevel("long", "sl"), saved);
  await shot("drag-both");
  await p
    .locator(".orders tr")
    .filter({ hasText: "SHORT" })
    .getByText("Закрыть")
    .click();
  await idle();
  await grab("long", "entry", 130, "sl", "commit", true);
  await click("Линия");
  const e = await badge("long", "entry").boundingBox();
  await drag(bounds.x + 300, e.y + e.height / 2, 120, 110);
  assert.equal(protections.length, 7);
  assert(await p.locator('button[title="Удалить фигуру"]').isEnabled());
  await p.locator('button[title="Удалить фигуру"]').click();
  await idle();
  await click("Закрыть");
  for (const side of ["Short", "Long"]) {
    await click(side);
    await p.fill(".ticket [name=amount]", "1500");
    await click("Открыть · " + side);
  }
  console.log(
    "PASS entry, SL/TP drag, conflicting entries, cancel/outside/invalid, reload and drawing priority",
  );
  await click("+15m");
  const winner = p.locator(".orders tr:has(.breakeven:enabled)");
  const entry = await winner.locator("[data-label=Вход]").innerText();
  const long = (await winner.locator("td").first().innerText()).includes(
    "LONG",
  );
  const px = Number(
    (await p.locator(".quote").innerText())
      .replace(/\s/g, "")
      .replace(",", "."),
  );
  const tp = String(Math.round(px * (long ? 1.005 : 0.995)));
  const sl = String(Math.round(px * (long ? 0.99 : 1.01)));
  await winner.getByText("SL / TP").click();
  await p.fill(".protection [name=sl]", tp);
  await btn("Сохранить уровни").click();
  await toast.waitFor();
  await shot("invalid");
  await toast.click();
  await p.fill(".protection [name=sl]", sl);
  await p.fill(".protection [name=tp]", tp);
  await shot("edit");
  await click("Сохранить уровни");
  await winner.locator(".breakeven").click();
  await idle();
  const row = p.locator(".orders tr:has-text('В безубытке')");
  const verify = async () => {
    assert.equal(await row.locator("[data-label=SL]").innerText(), entry);
    assert.equal(
      (await row.locator("[data-label=TP]").innerText()).replace(/\s/g, ""),
      tp,
    );
  };
  await verify();
  await shot("levels");
  await p.reload();
  await click("Продолжить");
  await verify();
  assert.match(await clock(), /UTC$/);
  for (const width of [1280, 950, 390]) {
    await p.setViewportSize({ width, height: 820 });
    await p.waitForTimeout(300);
    await shot(String(width));
    assert(
      await p
        .locator(".orders")
        .evaluate((e) => e.scrollWidth <= e.clientWidth),
    );
  }
  assert.deepEqual(errors, []);
  console.log(
    "PASS time modes, positions, toast, SL/TP, breakeven, resume and responsive layout",
  );
} catch (e) {
  await shot("debug");
  console.error(e, errors);
  process.exitCode = 1;
} finally {
  await browser.close();
}
