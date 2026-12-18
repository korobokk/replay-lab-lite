import { chromium } from "playwright";
import { readFileSync, existsSync } from "node:fs";
import { mkdir } from "node:fs/promises";
// Local Grafana forwarded only to loopback by kubectl.
const root = new URL("../.local/", import.meta.url);
const auth = JSON.parse(readFileSync(process.env.LAB_CREDENTIALS || new URL("credentials.json", root), "utf8"));
const exe = process.env.LOCALAPPDATA + "/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe";
const browser = await chromium.launch(existsSync(exe) ? {executablePath:exe} : {});
try {
  const page = await browser.newPage({viewport:{width:1440,height:910}});
  const base = "http://127.0.0.1:13000";
  const result = await page.request.post(base + "/login", {maxRedirects:0, data:{user:"admin",password:auth.grafana}});
  if (!result.ok()) throw Error("Grafana: " + result.status());
  await page.goto(base + "/d/lite/replay-lab?orgId=1&from=now-5m&to=now&kiosk");
  await page.getByText("Доступность", {exact:true}).first().waitFor();
  await page.waitForTimeout(4200);
  await mkdir(new URL("lab/",root),{recursive:true});
  await page.screenshot({path:"../.local/lab/grafana.png"});
  console.log("Grafana", result.status(), "panels:", (await page.locator("h2").allTextContents()).join(", "));
} finally { await browser.close(); }
