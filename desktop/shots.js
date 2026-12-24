// The pictures of the download page, taken in Hangar's window size (desktop/shots.py starts the app and makes WebP).
// node desktop/shots.js <app address> <folder for the PNGs> [names of the shots to take again]
const { chromium } = require("playwright");

const [base, out, ...only] = process.argv.slice(2);
// valtracker/desktop.py SIZE is 1180 x 860 for the window; this is its page, below the title bar.
const VIEW = { width: 1180, height: 760 };
const LANGS = ["ja", "ko", "en-GB", "zh-TW"];
const THEMES = ["light", "dark"];
// name, address, what to do on the page before the picture
const SHOTS = [
  ["list", "/", async () => {}],
  [
    "val",
    "/val/live?phase=pregame",
    async (page) => {
      // agent select with an agent chosen (the button to lock it in shows)
      await page.evaluate(() =>
        [...document.querySelectorAll(".pick-grid .pick:not([disabled])")].slice(0, 3).pop().click(),
      );
      await page.waitForLoadState("load");
    },
  ],
  [
    "y2",
    "/y2/",
    async (page) => {
      await page.fill("#url", "https://www.youtube.com/watch?v=aaaaaaaaaaa");
      await page.press("#url", "Enter");
      await page.waitForSelector("#art:not([hidden])");
      await page.locator("#url").blur();
    },
  ],
  [
    "corelab",
    "/infra/#/play/k8s-01",
    async (page) => {
      for (const command of ["kubectl get nodes", "kubectl get pods"]) {
        await page.fill("#termInput", command);
        await page.press("#termInput", "Enter");
        await page.waitForTimeout(400);
      }
    },
  ],
  [
    "news",
    "/news/",
    async (page) => {
      // the front page's pictures (loading="lazy") are in before the picture is taken
      await page.waitForFunction(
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

(async () => {
  const browser = await chromium.launch();
  for (const lang of LANGS) {
    for (const theme of THEMES) {
      const context = await browser.newContext({ viewport: VIEW, deviceScaleFactor: 2, locale: lang });
      const public_ = new URL("https://haruxera.duckdns.org");
      await context.addCookies([base, public_.origin].map((url) => ({ name: "lang", value: lang, url })));
      await context.addInitScript((value) => localStorage.setItem("theme", value), theme);
      const page = await context.newPage();
      for (const [name, address, before] of SHOTS.filter(([name]) => !only.length || only.includes(name))) {
        await page.goto(base + address, { waitUntil: "load" });
        await before(page);
        // the page's own motion and late pictures settle; then no caret blinking in the picture
        await page.waitForTimeout(1800);
        await page.evaluate(() => document.activeElement && document.activeElement.blur());
        await page.screenshot({ path: `${out}/${name}-${theme}-${lang}.png`, animations: "disabled", caret: "hide" });
        console.log(name, theme, lang);
      }
      await context.close();
    }
  }
  await browser.close();
})();
