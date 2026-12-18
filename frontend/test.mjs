import { chromium } from "playwright";
import { randomBytes } from "node:crypto";
import { mkdir } from "node:fs/promises";
import { existsSync } from "node:fs";
const compact = process.argv.includes("--compact");
const root = compact ? "../.local/compact/" : "../.local/lab/";
await mkdir(root, { recursive: true });
const path =
  process.env.LOCALAPPDATA +
  "/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe";
const browser = await chromium.launch(
  existsSync(path) ? { executablePath: path } : {},
);
const p = await browser.newPage({
  ignoreHTTPSErrors: !compact,
  viewport: { width: 1440, height: 900 },
});
p.setDefaultTimeout(75000);
const errors = [];
p.on("pageerror", (e) => {
  errors.push(e.message);
  console.log("PAGE ERROR", e.message);
});
p.on("response", (r) => {
  if (r.status() >= 400) console.log(r.status(), r.url());
});
const click = async (name) => {
  await p.getByRole("button", { name, exact: true }).click();
  await idle();
};
async function idle() {
  await p.waitForTimeout(100);
  await p.locator(".loading").waitFor({ state: "hidden" });
  if (await p.locator(".toast").isVisible())
    throw new Error(await p.locator(".toast").innerText());
}
const shot = async (n) => {
  await p.waitForTimeout(350);
  await p.screenshot({ path: root + n + ".png" });
};
try {
  await p.goto(compact ? "http://localhost:19839" : "https://localhost:8443");
  await shot("login");
  await click("Создать аккаунт");
  await p
    .locator("[name=email]")
    .fill("lab" + randomBytes(5).toString("hex") + "@example.com");
  await p.locator("[name=password]").fill(randomBytes(18).toString("hex"));
  await click("Зарегистрироваться");
  await click("Новая сессия");
  await p.locator("[name=name]").fill("Пробой диапазона");
  await p.locator("[name=days]").fill("1");
  await click("Относительное");
  await shot("create");
  await click("Открыть график");
  await p.locator(".surface canvas").first().waitFor();
  await click("5m");
  const box = await p.locator(".surface").boundingBox();
  await click("Прямоугольник");
  const drag = async (x, y, x2, y2) => {
    await p.mouse.move(box.x + x, box.y + y);
    await p.mouse.down();
    await p.mouse.move(box.x + x2, box.y + y2, { steps: 10 });
    await p.mouse.up();
    await idle();
  };
  await drag(430, 150, box.width - 135, 200);
  await click("Линия");
  await drag(150, 310, 385, 230);
  await click("Уровень");
  await drag(315, 370, 315, 370);
  await drag(385, 230, 400, 240);
  await p.mouse.move(box.x + 600, box.y + 215);
  await p.mouse.wheel(0, -80);
  await p.waitForTimeout(350);
  await p.locator("[name=amount]").fill("1000");
  await click("Открыть · Long");
  await click("+15m");
  await shot("terminal");
  await p.locator(".back").click();
  await idle();
  await click("Продолжить");
  await p.getByRole("button", { name: "Закрыть", exact: true }).waitFor();
  await shot("resumed");
  await click("Закрыть");
  await click("Журнал");
  await click("Экспорт CSV");
  await p.waitForTimeout(3500);
  await click("Журнал");
  await p.getByText("Скачать", { exact: false }).first().waitFor();
  await shot("journal");
  const download = p.waitForEvent("download", {timeout: 10000});
  await p.getByText("Скачать", { exact: false }).first().click();
  const csv = await (await download).createReadStream();
  let content = "";
  csv.setEncoding("utf8");
  for await (const part of csv) content += part;
  if (!content.includes("BTCUSDT") || !content.includes("T+") || content.includes(" UTC"))
    throw Error("CSV must contain the BTCUSDT trade in relative time");
  p.on("dialog", (d) => d.accept());
  await click("Завершить");
  await shot("sessions");
  await click("Журнал");
  if (await p.getByRole("button", { name: "График" }).count())
    throw Error("Closed chart link");
  await p.getByText("Завершена · UTC").waitFor();
  await shot("closed");
  if (errors.length) throw Error("Browser errors");
  console.log(
    "PASS registration, BTCUSDT, 5m, drawing actions, market order, step, resume, close, relative CSV, finish, UTC journal",
  );
} catch (e) {
  await shot("debug");
  console.error(e.message);
  process.exitCode = 1;
} finally {
  await browser.close();
}
