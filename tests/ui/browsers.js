// The public sites in the engines of Safari (WebKit) and Firefox: every other check here runs in Chromium, and visitors
// with an iPhone never have it.
//
//   node tests/ui/browsers.js <webkit|firefox|chromium> [--base=https://haruxera.duckdns.org] [--langs=ja] [--shots=dir]
//     [--expect=commit] [paths…]
//
// --expect: after a push, wait until the public site runs that commit. While it changes over, a page can come out half new.
// Each page is opened on a phone and on a computer and read to its end: script errors, answers that fail, pages wider
// than the screen, words that never show, words over words, words pulled apart, pictures that do not load, pages without
// the parts every site shares (the search, the text size). "page >> css" presses that link of the page, as a visitor does.
// Then, with the largest text of the settings, what has to end inside the screen does: a zoomed page has another idea of
// "vh" in each engine (homepage/common/early.js). Exit code 1 when something is found.
"use strict";

const fs = require("node:fs");
const playwright = require("playwright");

const [engine, ...rest] = process.argv.slice(2);
const option = (name, usual) => {
  const given = rest.find((arg) => arg.startsWith(`--${name}=`));
  return given ? given.slice(name.length + 3) : usual;
};
const base = option("base", "https://haruxera.duckdns.org");
const langs = option("langs", "ja").split(",");
const shots = option("shots", "");
const expect = option("expect", "");
const asked = rest.filter((arg) => !arg.startsWith("--"));
const PAGES = [
  "/",
  "/search?q=docker",
  "/changes",
  "/settings",
  "/account",
  "/survey",
  "/app",
  "/nothing-here",
  "/news/",
  "/news/?genre=culture",
  "/news/stories",
  "/news/stories >> a[href*='/stories/s']",
  "/news/digest",
  "/news/outlets",
  "/news/map",
  "/news/timeline",
  "/news/saved",
  "/news/survey",
  "/news/ >> a[href*='/a/']",
  "/infra/",
  "/infra/#/play/basics-01",
  "/infra/#/drill",
  "/infra/#/ref",
  "/infra/#/make/new",
  "/val/",
  "/val/leaderboard",
  "/val/status",
  "/val/crosshair",
  "/val/shop",
  "/val/tools",
  "/val/servers",
  "/val/ranks",
  "/val/queues",
  "/val/agents",
  "/val/agents/stats",
  "/val/maps",
  "/val/weapons",
  "/val/skins",
  "/val/news",
  "/val/esports",
  "/val/sensitivity",
  "/val/economy",
  "/val/survey",
  "/y2/",
  "/y2/changes",
  "/y2/survey",
];
// With the largest text: the search over all sites (opened by its keys) on each site, and what a page fits to the window
const FITS = [
  ["/", ".common-palette"],
  ["/news/", ".common-palette"],
  ["/infra/#/ref", ".common-palette"],
  ["/val/", ".common-palette"],
  ["/y2/", ".common-palette"],
  ["/infra/#/play/basics-01", "#termInput", "computer"],
];
const LONGEST = 14000; // of a picture, in CSS pixels: Firefox makes none over 32,767 of the screen's own
const { devices } = playwright;
const JAPAN = { locale: "ja-JP", timezoneId: "Asia/Tokyo" };
const SCREENS = {
  phone:
    engine === "firefox"
      ? { viewport: { width: 390, height: 780 }, hasTouch: true, deviceScaleFactor: 2 }
      : { ...devices["iPhone 15"], deviceScaleFactor: 2 },
  computer: { viewport: { width: 1280, height: 800 } },
};

/** Runs in the page: what of the words on the screen can be read now (called at each step of the way down). */
function look() {
  const kept = (window.lookedAt ||= new Map());
  for (const el of document.body.querySelectorAll("*")) {
    if (![...el.childNodes].some((node) => node.nodeType === 3 && node.textContent.trim())) continue;
    if (el.closest("svg, script, style, template, noscript, [hidden], [aria-hidden=true]")) continue;
    const box = el.getBoundingClientRect();
    if (box.width < 2 || box.height < 2 || box.bottom < 60 || box.top > innerHeight - 60) continue;
    if (box.right < 1 || box.left > innerWidth - 1 || !el.checkVisibility({ visibilityProperty: true })) continue;
    let ink = 1;
    for (let up = el; up; up = up.parentElement) ink *= Number(getComputedStyle(up).opacity);
    kept.set(el, Math.max(kept.get(el) || 0, ink));
  }
}

/** Runs in the page, at its end: {kind, where, text} for each problem. */
function inspect(engine) {
  const found = [];
  const name = (el) => {
    const parts = [];
    for (let up = el; up && up !== document.body && parts.length < 3; up = up.parentElement) {
      const classes = [...up.classList].slice(0, 2).map((word) => `.${word}`);
      parts.unshift(up.tagName.toLowerCase() + (up.id ? `#${up.id}` : classes.join("")));
    }
    return parts.join(" > ");
  };
  const words = (el) => (el.textContent || "").replace(/\s+/g, " ").trim().slice(0, 40);
  const wide = document.documentElement.scrollWidth - document.documentElement.clientWidth;
  if (wide > 1) found.push({ kind: "wider than the screen", where: `${wide}px`, text: "" });
  if (!document.querySelector("script[src*='/_common/common.js']"))
    found.push({ kind: "without the shared parts", where: document.title, text: "" });
  const theme = document.querySelector("header :is(#theme, #theme-toggle, #themeBtn)");
  if (theme && !theme.previousElementSibling?.matches(".common-find[aria-label]"))
    found.push({ kind: "no search in the header", where: name(theme), text: "" });
  // Firefox makes the pieces of a text between two <wbr> items of their own when they stand right in a flex or a grid
  if (engine === "firefox")
    for (const box of new Set([...document.querySelectorAll("wbr")].map((mark) => mark.parentElement)))
      if (/flex|grid/.test(getComputedStyle(box).display) && box.checkVisibility())
        found.push({ kind: "words pulled apart", where: name(box), text: words(box) });
  for (const [el, ink] of window.lookedAt || [])
    if (ink < 0.3 && el.isConnected) found.push({ kind: "never shows", where: name(el), text: words(el) });
  for (const img of document.images)
    if (img.complete && !img.naturalWidth && img.currentSrc && img.checkVisibility())
      found.push({ kind: "picture missing", where: name(img), text: img.currentSrc.slice(-60) });
  // Words over words: the boxes of the text itself, on the part of the page that is on the screen now
  const fixed = (el) => {
    for (let up = el; up; up = up.parentElement) if (/fixed|sticky/.test(getComputedStyle(up).position)) return true;
    return false;
  };
  const texts = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const el = node.parentElement;
    if (!node.textContent.trim() || el.closest("svg, script, style, template, noscript, option, [hidden]")) continue;
    if (!el.checkVisibility({ opacityProperty: true, visibilityProperty: true }) || fixed(el)) continue;
    let room = { left: 0, right: innerWidth, top: -Infinity, bottom: Infinity };
    for (let up = el; up && up !== document.body; up = up.parentElement) {
      const style = getComputedStyle(up);
      if (style.overflow === "visible" && style.clipPath === "none") continue;
      const own = up.getBoundingClientRect();
      room = {
        left: Math.max(room.left, own.left),
        right: Math.min(room.right, own.right),
        top: Math.max(room.top, own.top),
        bottom: Math.min(room.bottom, own.bottom),
      };
    }
    const range = document.createRange();
    range.selectNodeContents(node);
    for (const box of range.getClientRects()) {
      const seen = {
        el,
        left: Math.max(box.left, room.left),
        right: Math.min(box.right, room.right),
        top: Math.max(box.top, room.top),
        bottom: Math.min(box.bottom, room.bottom),
      };
      if (seen.right - seen.left > 2 && seen.bottom - seen.top > 2) texts.push(seen);
    }
  }
  texts.sort((a, b) => a.top - b.top);
  for (let i = 0; i < texts.length; i++) {
    const a = texts[i];
    for (let j = i + 1; j < texts.length && texts[j].top < a.bottom - 4; j++) {
      const b = texts[j];
      if (a.el === b.el || a.el.contains(b.el) || b.el.contains(a.el)) continue;
      const x = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const y = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (x > 4 && y > Math.min(a.bottom - a.top, b.bottom - b.top) * 0.45)
        found.push({
          kind: "words over words",
          where: `${name(a.el)} × ${name(b.el)}`,
          text: `${words(a.el)} / ${words(b.el)}`,
        });
    }
  }
  const once = new Set();
  return found.filter(({ kind, where }) => !once.has(kind + where) && once.add(kind + where));
}

/** Waits for some work, but not for ever: an engine that hangs in one page must not hold up the others. */
function within(seconds, work, step) {
  let timer;
  const late = new Promise((_, no) => {
    timer = setTimeout(() => {
      const error = new Error(`hangs for ${seconds} s: ${step()}`);
      error.hangs = true;
      no(error);
    }, seconds * 1000);
  });
  return Promise.race([work, late]).finally(() => clearTimeout(timer));
}

/** Follows a link: the sites read the page ahead when the pointer comes or a finger touches it. */
async function press(page, link) {
  const from = page.url();
  await link.scrollIntoViewIfNeeded();
  await link.hover();
  await page.waitForTimeout(600);
  await link.click();
  await page.waitForURL((url) => url.href !== from, { waitUntil: "load", timeout: 60000 });
}

/** Runs in the page: by how much an element stands outside the screen, in the px of the screen (0: it is inside). */
function outside(css) {
  const { left, top, right, bottom } = document.querySelector(css).getBoundingClientRect();
  return Math.round(Math.max(0, -left, -top, right - innerWidth, bottom - innerHeight));
}

async function largest(context, screen, say) {
  await context.addInitScript(() => localStorage.setItem("text-size", "xl"));
  for (const [path, css, only] of FITS) {
    if (only && only !== screen) continue;
    const page = await context.newPage();
    try {
      await page.goto(base + path, { waitUntil: "load", timeout: 60000 });
      await page.waitForTimeout(700);
      if ((await page.evaluate(() => document.documentElement.dataset.textSize)) !== "xl")
        say("text not larger", path, "");
      if (css === ".common-palette") await page.keyboard.press("Control+Shift+K");
      await page.locator(css).waitFor({ timeout: 15000 });
      const by = await page.evaluate(outside, css);
      if (by > 1) say("ends outside the screen", `${path} ${css}`, `${by}px`);
    } catch (error) {
      say("could not look", path, String(error.message).split("\n")[0].slice(0, 200));
    }
    await page.close();
  }
}

/** Runs in the page: two frames have been drawn, so what moves with the page stands where it belongs. */
function drawn() {
  return new Promise((done) => {
    setTimeout(done, 1500); // a page that draws nothing
    requestAnimationFrame(() => requestAnimationFrame(done));
  });
}

/** Runs in the page: what plays once when it opens has played. */
function settled() {
  const once = document.getAnimations().filter(({ timeline, effect }) => {
    return timeline === document.timeline && effect.getComputedTiming().endTime < 3000;
  });
  return Promise.race([
    Promise.allSettled(once.map(({ finished }) => finished)).then(() => {}),
    new Promise((done) => setTimeout(done, 3000)),
  ]);
}

/** Reads a page to its end, says what is wrong with it and keeps its picture. */
async function read(page, at, name, say, now) {
  const [path, link] = at.split(/ *>> */);
  now("opening it");
  await page.goto(base + path, { waitUntil: "load", timeout: 60000 });
  if (link) await press(page, page.locator(link).filter({ visible: true }).first());
  await page.waitForTimeout(700);
  await page.evaluate(settled);
  now("going down");
  for (let step = 0; step < 22; step++) {
    await page.evaluate(drawn);
    await page.evaluate(look);
    const more = await page.evaluate(() => {
      const before = scrollY;
      scrollBy({ top: innerHeight * 0.45, behavior: "instant" }); // everything passes the middle of the screen
      return scrollY > before + 1;
    });
    if (!more) break;
  }
  now("looking at it");
  for (const { kind, where, text } of await page.evaluate(inspect, engine)) say(kind, where, text);
  if (!shots) return;
  now("its picture");
  await page.evaluate(() => scrollTo({ top: 0, behavior: "instant" }));
  await page.waitForTimeout(250);
  const picture = { path: `${shots}/${name}.jpg`, type: "jpeg", quality: 65 };
  if (at !== "/news/map") {
    const [width, height] = await page.evaluate(() => {
      const { scrollWidth, scrollHeight } = document.documentElement;
      return [scrollWidth, scrollHeight];
    });
    picture.fullPage = true;
    picture.clip = { x: 0, y: 0, width, height: Math.min(height, LONGEST) };
  }
  await page.screenshot(picture);
}

/** Until the site runs the commit asked for (it takes one or two minutes; ten at most). */
async function changedOver() {
  const wait = (seconds) => new Promise((done) => setTimeout(done, seconds * 1000));
  for (let tries = 60; tries; tries--) {
    const running = await fetch(new URL("/version.json", base)).then(
      (answer) => answer.json(),
      () => null,
    );
    if (running?.versions?.["/"] === expect) return wait(120); // the other sites' processes start again after the list's
    await wait(10);
  }
  console.log(`(the site does not run ${expect.slice(0, 7)} yet: this is the one before it)`);
}

async function main() {
  if (expect) await changedOver();
  if (shots) fs.mkdirSync(shots, { recursive: true });
  const problems = [];
  let looked = 0;
  let browser, context;
  const open = async (lang, screen) => {
    browser ||= await playwright[engine].launch(
      process.env.HTTPS_PROXY && base.startsWith("https") ? { proxy: { server: process.env.HTTPS_PROXY } } : {},
    );
    context = await browser.newContext({ ...SCREENS[screen], ...JAPAN });
    await context.addCookies([{ name: "lang", value: lang, url: base }]);
  };
  for (const lang of langs)
    for (const screen of Object.keys(SCREENS)) {
      await open(lang, screen);
      for (const at of asked.length ? asked : PAGES) {
        const say = (kind, where, text = "") => problems.push({ kind, where, text, at: `${lang} ${screen} ${at}` });
        let step = "a new window";
        try {
          const page = await within(60, context.newPage(), () => step);
          page.on("pageerror", (error) => say("script error", String(error.message).slice(0, 200)));
          page.on("console", (message) => {
            if (step === "its picture") return; // Playwright adds a style for it, which the pages' policy refuses
            const text = message.text();
            if (message.type() === "error" && !/Skipped ViewTransition/.test(text)) say("console", text.slice(0, 200));
          });
          page.on("response", (answer) => {
            if (answer.status() >= 400 && !at.includes("nothing-here"))
              say("answer", `${answer.status()} ${answer.url()}`);
          });
          const name = `${at.replace(/\W+/g, "_").slice(0, 60)}-${lang}-${screen}`;
          try {
            await within(
              150,
              read(page, at, name, say, (now) => (step = now)),
              () => step,
            );
            looked++;
          } catch (error) {
            if (error.hangs) throw error;
            say("could not look", String(error.message).split("\n")[0].slice(0, 200));
          }
          step = "closing it";
          await within(30, page.close(), () => step);
        } catch (error) {
          say("could not look", String(error.message).split("\n")[0].slice(0, 200));
          // whatever hangs keeps its browser: the next pages get another
          browser.close().catch(() => {});
          browser = undefined;
          await open(lang, screen);
        }
      }
      if (!asked.length)
        await largest(context, screen, (kind, where, text) =>
          problems.push({ kind, where, text, at: `${lang} ${screen}, largest text` }),
        );
      await context.close();
    }
  const groups = Map.groupBy(problems, ({ kind, where, text }) => `${kind} | ${where}${text ? ` “${text}”` : ""}`);
  for (const [what, list] of groups)
    console.log(`${what}\n    ${[...new Set(list.map(({ at }) => at))].slice(0, 6).join("\n    ")}`);
  console.log(`${engine}: ${looked} pages, ${groups.size} problem(s)`);
  process.exit(groups.size ? 1 : 0);
}

main();
