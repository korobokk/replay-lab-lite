import { chromium } from "playwright";
import { readFileSync, existsSync } from "node:fs";
import { mkdir } from "node:fs/promises";
// Read real evidence from the two runs. Keep original files alongside the excerpts.
const dir = "../docs/evidence/";
const read = f => readFileSync(dir+f,"utf8").trim().split(/\r?\n/);
const lines = (f, pattern) => read(f).filter(l=>pattern.test(l)).map(l=>l.replace(/^20\d\d-\d\d-\d\dT(\d+:\d+:\d+)\+00:00 /,"$1  "));
const a = "live/application.log", n="live/network.log", r="reliability.log";
const k = "live/k6-20261218T123450Z.log";
const blocks = {
  deployment: [["deployment.log",read("deployment.log").filter(l=>/^(NAME|api|web|cache|mq|primary|standby|worker)/.test(l))],[n,lines(n,/hello:/)]],
  actions: [[a, lines(a,/registered|second active|5\+5|switch|immutable/)],["lab-browser.log",read("lab-browser.log")]],
  cache: [["application.log",lines("application.log",/43200|half-days|blocks/)],["api1-20261213T150152Z.prom",lines("api1-20261213T150152Z.prom",/^replay_cache_total/)]],
  network: [["network.log",lines("network.log",/pg blocked|removed api1|restored;/)],["firewall.yaml",lines("firewall.yaml",/^    name: (deny-inbound|db-primary|db-standby|gateway|cache|broker)$/)]],
  database: [[r,lines(r,/before crash|primary-0|former primary|post-promotion|replication restored/)]],
  restore: [[r,lines(r,/confirmed job|SIGKILL mq|after crash|both exports|pg_dump 13856/)]],
  load: [[k,lines(k,/checks_succeeded|checks_failed|^    api[12]\.|http_req_duration|    vus\./).map(s=>s.trim().replace(/\.{3,}/g,"  "))]],
  access: [[a,lines(a,/registered|disabled/)], [n,lines(n,/TLS IP ACL/)]],
  waf: [[n,lines(n,/WAF method|HTTPS rate/)]],
  logs: [[n,lines(n,/collector/)],["live/rules.log",read("live/rules.log")]]
};
const exe = process.env.LOCALAPPDATA + "/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe";
const browser = await chromium.launch(existsSync(exe)?{executablePath:exe}:{});
try {
  const page = await browser.newPage({viewport:{width:1140,height:690}});
  await mkdir(dir+"views",{recursive:true});
  for (const [name, parts] of Object.entries(blocks)) {
    await page.setContent('<style>body{margin:0;padding:24px 32px;background:#17222e;color:#edf4fe;font:26px/1.3 Consolas,monospace}h1{font:bold 23px Arial;color:#8fe2cc;margin:0 0 15px}pre{font:inherit;margin:0 0 25px;white-space:pre-wrap;overflow-wrap:anywhere}</style><main></main>');
    await page.evaluate(rows=>{
      let target = document.querySelector("main");
      for(const [f,arr] of rows){
        if(!arr.length) throw Error(f);
        const h = document.createElement("h1"), pre = document.createElement("pre");
        h.textContent = "docs/evidence/"+f;
        pre.textContent = arr.join("\n");
        target.append(h,pre);
      }
      while(target.offsetHeight>644) document.body.style.fontSize = parseFloat(getComputedStyle(document.body).fontSize)-0.5+"px";
    },parts);
    await page.screenshot({path:dir+"views/"+name+".png"});
    console.log(name, await page.evaluate(()=>getComputedStyle(document.body).fontSize));
  }
} finally { await browser.close(); }
