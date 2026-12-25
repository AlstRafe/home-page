// node -r <this file> <another repository's browser test>: its Chromium is the engine named in ENGINE (webkit, firefox).
"use strict";

const Module = require("node:module");
const load = Module._load;
Module._load = function (name, ...rest) {
  const loaded = load.call(this, name, ...rest);
  if (name !== "playwright") return loaded;
  return new Proxy(loaded, { get: (all, key) => (key === "chromium" ? all[process.env.ENGINE] : all[key]) });
};
