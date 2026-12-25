// For one afternoon: why WebKit stops answering on /settings on a computer
"use strict";
const { webkit } = require("playwright");
const base = "https://haruxera.duckdns.org";
const LOOKS = {
  "as it is": "",
  "h2 not animated": ".notes-day h2 { animation: none !important }",
  "h2 not sticky": ".notes-day h2 { position: static !important }",
  "h2 without clip-path": "@keyframes uncover { from { transform: translateY(0.6em) } }",
  "h2 without transform": "@keyframes uncover { from { clip-path: inset(100% -0.3em -0.3em -0.3em) } to { clip-path: inset(-0.3em) } }",
  "h2 aligned to stretch": ".notes-day h2 { align-self: stretch !important }",
  "no head animation": ".notes-head > * { animation: none !important }",
  "no smooth scrolling": "html { scroll-behavior: auto !important }",
  "no scroll padding": "html { scroll-padding: 0 !important }",
};
const within = (ms, work) => {
  let timer;
  return Promise.race([work, new Promise((ok) => (timer = setTimeout(() => ok("HANGS"), ms)))]).finally(() => clearTimeout(timer));
};
function look() {
  let n = 0;
  for (const el of document.body.querySelectorAll("*")) {
    if (![...el.childNodes].some((node) => node.nodeType === 3 && node.textContent.trim())) continue;
    const box = el.getBoundingClientRect();
    if (box.width < 2 || !el.checkVisibility({ visibilityProperty: true })) continue;
    for (let up = el; up; up = up.parentElement) n += Number(getComputedStyle(up).opacity);
  }
  return Math.round(n);
}
async function attempt(what, css, way, path, size) {
  const browser = await webkit.launch();
  const context = await browser.newContext({ viewport: size, locale: "ja-JP", bypassCSP: true });
  await context.addCookies([{ name: "lang", value: "ja", url: base }]);
  if (css)
    await context.addInitScript((css) => {
      addEventListener("DOMContentLoaded", () => {
        const style = document.createElement("style");
        style.textContent = css;
        document.head.append(style);
      });
    }, css);
  const said = [];
  const lap = async (name, work) => {
    const from = Date.now();
    const got = await within(15000, work);
    said.push(`${name} ${got === "HANGS" ? "HANGS" : JSON.stringify(got)} ${Date.now() - from}ms`);
    return got === "HANGS";
  };
  try {
    const page = await context.newPage();
    await page.goto(base + path, { waitUntil: "load", timeout: 30000 });
    await page.waitForTimeout(700);
    for (let i = 0; i < 9; i++) {
      if (way !== "scroll only" && (await lap("look", page.evaluate(look)))) break;
      if (way !== "look only") {
        const hangs = await lap(
          "scroll",
          page.evaluate((way) => {
            const y = scrollY;
            if (way === "scrollTo") scrollTo(0, y + innerHeight * 0.7);
            else scrollBy({ top: innerHeight * 0.7, behavior: "instant" });
            return [Math.round(y), Math.round(scrollY), document.documentElement.scrollHeight];
          }, way),
        );
        if (hangs) break;
      }
      await page.waitForTimeout(120);
    }
  } catch (error) {
    said.push(String(error.message).split("\n")[0]);
  }
  console.log(`## ${what} | ${way} | ${path} | ${size.width}x${size.height}\n   ${said.join("\n   ")}`);
  browser.close().catch(() => {});
}
(async () => {
  const big = { width: 1280, height: 800 };
  const all = [
    ...Object.entries(LOOKS).map(([what, css]) => [what, css, "both", "/settings", big]),
    ["as it is", "", "scroll only", "/settings", big],
    ["as it is", "", "look only", "/settings", big],
    ["as it is", "", "scrollTo", "/settings", big],
    ["as it is", "", "both", "/settings", { width: 1440, height: 900 }],
    ["as it is", "", "both", "/settings", { width: 1280, height: 720 }],
    ["as it is", "", "both", "/settings", { width: 1023, height: 800 }],
    ["as it is", "", "both", "/changes", big],
    ["as it is", "", "both", "/search?q=docker", big],
  ];
  const four = Array.from({ length: 4 }, async () => {
    while (all.length) await attempt(...all.shift());
  });
  await within(200000, Promise.all(four));
  process.exit(0);
})();
