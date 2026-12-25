// For one afternoon: why WebKit stops answering on /settings on a computer
"use strict";
const { webkit, devices } = require("playwright");
const base = "https://haruxera.duckdns.org";
const INIT = {};
const within = (ms, work) => {
  let timer;
  return Promise.race([work, new Promise((ok) => (timer = setTimeout(() => ok("HANGS"), ms)))]).finally(() => clearTimeout(timer));
};
async function attempt(what, path, options = {}, before) {
  const browser = await webkit.launch();
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, locale: "ja-JP", ...options });
  await context.addCookies([{ name: "lang", value: "ja", url: base }]);
  if (INIT[what]) await context.addInitScript(INIT[what]);
  const said = [];
  const from = Date.now();
  const say = (text) => said.push(`${String(Date.now() - from).padStart(5)} ${text}`);
  try {
    const page = await context.newPage();
    page.on("crash", () => say("CRASH"));
    page.on("close", () => say("closed"));
    page.on("framenavigated", (frame) => say(`navigated ${frame.url()}`));
    page.on("pageerror", (error) => say(`error ${error.message}`));
    page.on("console", (message) => say(`console ${message.type()} ${message.text().slice(0, 150)}`));
    page.on("request", (request) => {
      if (request.isNavigationRequest()) say(`asks for ${request.url()}`);
    });
    page.on("requestfailed", (request) => say(`failed ${request.url()} ${request.failure()?.errorText}`));
    page.on("domcontentloaded", () => say("DOMContentLoaded"));
    page.on("load", () => say("load"));
    if (what === "new script")
      await page.route("**/_common/common.js*", (route) =>
        route.fulfill({ path: "homepage/common/common.js", contentType: "text/javascript; charset=utf-8" }),
      );
    say(`permission ${await page.evaluate(() => window.Notification && Notification.permission)}`);
    if (before) await page.goto(base + before, { waitUntil: "load", timeout: 30000 });
    await page.goto(base + path, { waitUntil: "load", timeout: 30000 });
    for (let i = 0; i < 12; i++) {
      const got = await within(
        8000,
        page.evaluate(() => {
          window.told ||= Math.random().toString(36).slice(2, 6);
          scrollBy({ top: 200, behavior: "instant" });
          return [window.told, Math.round(scrollY), document.querySelector("#common-push-state")?.textContent];
        }),
      ).catch((error) => String(error.message).split("\n")[0]);
      say(`says ${JSON.stringify(got)}`);
      if (got === "HANGS") break;
      await page.waitForTimeout(250);
    }
  } catch (error) {
    say(String(error.message).split("\n")[0]);
  }
  console.log(`## ${what} | ${path} | ${JSON.stringify(options).slice(0, 80)} | ${before || ""}\n   ${said.join("\n   ")}`);
  browser.close().catch(() => {});
}
(async () => {
  const phone = { ...devices["iPhone 15"], deviceScaleFactor: 2 };
  const all = [
    ["new script", "/settings"],
    ["new script", "/settings", {}, "/changes"],
    ["new script", "/settings", phone],
    ["as it is", "/settings"],
  ];
  const four = Array.from({ length: 4 }, async () => {
    while (all.length) await attempt(...all.shift());
  });
  await within(200000, Promise.all(four));
  process.exit(0);
})();
