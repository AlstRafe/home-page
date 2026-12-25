// node -r <this file> <another repository's browser test>: its Chromium is the engine named in ENGINE (webkit, firefox),
// and its pages get the script that the site list's server puts first in every page (homepage/common/early.js).
"use strict";

const Module = require("node:module");
const path = require("node:path");

const EARLY = path.join(__dirname, "../../homepage/common/early.js");
const load = Module._load;
let engine;

/** The browser type, whose browsers add the script to each window they open. */
function dressed(type) {
  const launch = type.launch.bind(type);
  type.launch = async (...options) => {
    const browser = await launch(...options);
    const open = browser.newContext.bind(browser);
    browser.newContext = async (...given) => {
      const context = await open(...given);
      await context.addInitScript({ path: EARLY });
      return context;
    };
    return browser;
  };
  return type;
}

Module._load = function (name, ...rest) {
  const loaded = load.call(this, name, ...rest);
  if (name !== "playwright") return loaded;
  engine ||= dressed(loaded[process.env.ENGINE]);
  return new Proxy(loaded, { get: (all, key) => (key === "chromium" ? engine : all[key]) });
};
