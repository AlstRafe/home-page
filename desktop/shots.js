// The pictures of the download page, taken in Hangar's window size (desktop/shots.py starts the app and makes WebP).
// node desktop/shots.js <app address> <folder for the PNGs> [names of the shots to take again]
const { chromium } = require("playwright");

const [base, out, ...only] = process.argv.slice(2);
// valtracker/desktop.py SIZE is 1180 x 860 for the window; this is its page, below the title bar: Hangar's own bar
// (homepage/shell/bar.js) and, in the frame under it, the site.
const VIEW = { width: 1180, height: 760 };
const LANGS = ["ja", "ko", "en-GB", "zh-TW"];
const THEMES = ["light", "dark"];
// name, address, what to do in the site (the frame under the bar) before the picture
const SHOTS = [
  ["list", "/", async () => {}],
  [
    "val",
    "/val/live?phase=pregame",
    async (site) => {
      // agent select with an agent chosen (the button to lock it in shows)
      await site.evaluate(() =>
        [...document.querySelectorAll(".pick-grid .pick:not([disabled])")].slice(0, 3).pop().click(),
      );
      await site.waitForLoadState("load");
    },
  ],
  [
    "y2",
    "/y2/",
    async (site) => {
      await site.fill("#url", "https://www.youtube.com/watch?v=aaaaaaaaaaa");
      await site.press("#url", "Enter");
      await site.waitForSelector("#art:not([hidden])");
      await site.locator("#url").blur();
    },
  ],
  [
    "corelab",
    "/infra/#/play/k8s-01",
    async (site) => {
      for (const command of ["kubectl get nodes", "kubectl get pods"]) {
        await site.fill("#termInput", command);
        await site.press("#termInput", "Enter");
        await site.waitForTimeout(400);
      }
    },
  ],
  [
    "news",
    "/news/",
    async (site) => {
      // the front page's pictures (loading="lazy") are in before the picture is taken
      await site.waitForFunction(
        () =>
          [...document.images].every(
            (image) => image.getBoundingClientRect().top > innerHeight || (image.complete && image.naturalWidth),
          ),
        null,
        { timeout: 15000 },
      );
    },
  ],
];

// taken last, with a newer build waiting (desktop/shots.py): where the app is updated and set
const UPDATE = ["settings", "/hangar/", async () => {}];

(async () => {
  const browser = await chromium.launch();
  const wanted = ([name]) => !only.length || only.includes(name);
  let game = Promise.resolve();
  async function picture(context, [name, address, before], theme, lang) {
    const page = await context.newPage(); // a new window each: Back is not offered on the first page
    await page.goto(base + address, { waitUntil: "load" });
    const site = page.frame({ url: (url) => url.pathname !== "/hangar/frame" });
    await site.waitForLoadState("load");
    await before(site);
    // the page's own motion and late pictures settle; then no caret blinking in the picture
    await page.waitForTimeout(1800);
    await site.evaluate(() => document.activeElement && document.activeElement.blur());
    await page.screenshot({ path: `${out}/${name}-${theme}-${lang}.png`, animations: "disabled", caret: "hide" });
    console.log(name, theme, lang);
    await page.close();
  }
  /** One language: both themes, one after the other. */
  async function take(lang, shots) {
    for (const theme of THEMES) {
      const context = await browser.newContext({ viewport: VIEW, deviceScaleFactor: 2, locale: lang });
      const public_ = new URL("https://haruxera.duckdns.org");
      await context.addCookies([base, public_.origin].map((url) => ({ name: "lang", value: lang, url })));
      await context.addInitScript((value) => localStorage.setItem("theme", value), theme);
      for (const shot of shots) {
        // VAL Tracker's test server has one game for every window: one language at a time
        if (shot[0] === "val") await (game = game.then(() => picture(context, shot, theme, lang)));
        else await picture(context, shot, theme, lang);
      }
      await context.close();
    }
  }
  const shots = SHOTS.filter(wanted);
  if (shots.length) await Promise.all(LANGS.map((lang) => take(lang, shots)));
  if (wanted(UPDATE)) {
    await fetch(`${base}/shots/update`);
    await Promise.all(LANGS.map((lang) => take(lang, [UPDATE])));
  }
  await browser.close();
})();
