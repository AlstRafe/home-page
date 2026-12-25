// 全サイトの Service Worker（/sw.js、範囲は "/"。common.js が登録する）:
// - ページは毎回ネットから読み、読めたものをこの端末に取っておく（新しい 40 ページまで）。電波がないときは
//   取っておいたものを、それも無ければ「オフラインです」のページ（4 言語、保存したページの一覧つき）を出す
// - スタイル・スクリプト・画像・フォントもネットを先に読み、取っておいたもの（300 個まで）は電波がないときだけ使う
// - 持ち主のページ・保守・通知の登録・API・データ・ダウンロード（Y2 Converter）には触らない
// - 通知（Web Push）を見せ、押されたらそのページを開く
"use strict";

var PAGES = "pages";
var ASSETS = "assets-1";
var PAGE_LIMIT = 40;
var ASSET_LIMIT = 300;
// 触らないアドレス: ここに当たるリクエストはブラウザがそのまま扱う
var SKIP =
  /^\/(owner|account|_account|_ops|push|_common\/og|version\.json|status\.json|changes\.json|changes\.atom)(\/|$)|\/api\/|\/(download|file|stream|events|live)(\/|$)|^\/y2\/(?!$|static\/)/;

self.addEventListener("install", function () {
  self.skipWaiting();
});

self.addEventListener("activate", function (event) {
  event.waitUntil(
    caches
      .keys()
      .then(function (names) {
        return Promise.all(
          names
            .filter(function (name) {
              // 自分の古いものだけ: 置き場は全サイトで 1 つで、NewsBridge の保存した記事（nb-…）も入っている
              return /^assets-/.test(name) && name !== ASSETS;
            })
            .map(function (name) {
              return caches.delete(name);
            }),
        );
      })
      .then(function () {
        return self.registration.navigationPreload ? self.registration.navigationPreload.enable() : null;
      })
      .then(function () {
        return self.clients.claim();
      }),
  );
});

function trim(name, limit) {
  return caches.open(name).then(function (cache) {
    return cache.keys().then(function (keys) {
      return Promise.all(
        keys.slice(0, Math.max(0, keys.length - limit)).map(function (key) {
          return cache.delete(key);
        }),
      );
    });
  });
}

function keepable(response) {
  if (!response || response.status !== 200 || response.type !== "basic" || response.redirected) return false;
  var cache = response.headers.get("Cache-Control") || "";
  return !/no-store|private/.test(cache);
}

self.addEventListener("fetch", function (event) {
  var request = event.request;
  if (request.method !== "GET") return;
  var url = new URL(request.url);
  if (url.origin !== self.location.origin || SKIP.test(url.pathname)) return;
  if (request.mode === "navigate") {
    event.respondWith(page(event, url));
    return;
  }
  if (["style", "script", "font", "image"].indexOf(request.destination) >= 0) event.respondWith(asset(event));
});

function page(event, url) {
  var fromNet = Promise.resolve(event.preloadResponse)
    .then(function (preloaded) {
      return preloaded || fetch(event.request);
    })
    .then(function (response) {
      if (keepable(response)) {
        var copy = response.clone();
        event.waitUntil(
          caches
            .open(PAGES)
            .then(function (cache) {
              return cache.delete(url.href, { ignoreVary: true }).then(function () {
                return cache.put(url.href, copy);
              });
            })
            .then(function () {
              return trim(PAGES, PAGE_LIMIT);
            }),
        );
      }
      return response;
    });
  return fromNet.catch(function () {
    return caches
      .open(PAGES)
      .then(function (cache) {
        return cache.match(url.href, { ignoreVary: true });
      })
      .then(function (kept) {
        return kept || offlinePage();
      });
  });
}

function asset(event) {
  // ネットを先に（ブラウザのキャッシュはそのまま効く）。古いスクリプトと新しいページが混ざらないように
  return fetch(event.request)
    .then(function (response) {
      if (keepable(response)) {
        var copy = response.clone();
        event.waitUntil(
          caches
            .open(ASSETS)
            .then(function (cache) {
              return cache.put(event.request, copy);
            })
            .then(function () {
              return trim(ASSETS, ASSET_LIMIT);
            }),
        );
      }
      return response;
    })
    .catch(function () {
      return caches.open(ASSETS).then(function (cache) {
        return cache.match(event.request, { ignoreVary: true }).then(function (kept) {
          return kept || Response.error();
        });
      });
    });
}

// 文の「|」は折り返してよい所（文節の間。ページの CSS は keep-all）
var OFFLINE = {
  "ja": [
    "オフラインです",
    "インターネットに|つながっていないので、|この|ページを|読めませんでした。|つながったら|自動で|読み直します。",
    "この端末に|保存してある|ページ",
    "もう一度読む",
  ],
  "ko": [
    "오프라인입니다",
    "인터넷에 연결되어 있지 않아 이 페이지를 읽지 못했습니다. 연결되면 자동으로 다시 읽습니다.",
    "이 기기에 저장된 페이지",
    "다시 읽기",
  ],
  "en-GB": [
    "You are offline",
    "This page could not be loaded because there is no internet connection. It will reload by itself once you are back online.",
    "Pages kept on this device",
    "Try again",
  ],
  "zh-TW": [
    "目前離線",
    "沒有連上網路，|所以無法讀取|這個頁面。|連上後|會自動重新讀取。",
    "儲存在|這台裝置的頁面",
    "重新讀取",
  ],
};
// 色は一覧のページ（portal.css）と同じ。ダークモードのボタンで選んだものにも合わせる
var DARK = "--bg:#191c1b;--ink:#dfe3df;--soft:#a9b0ab;--line:#434a46;--link:#b7c2bb;--on:#191c1b;color-scheme:dark";

function offlinePage() {
  // 言語はページの中で cookie の lang から選ぶ（Service Worker からは cookie を読めない）
  var body =
    '<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' +
    "<title>Offline</title><style>" +
    ":root{--bg:#b9beba;--ink:#141614;--soft:#373c39;--line:#8f9691;--link:#141614;--on:#f3f4f2;color-scheme:light}" +
    "@media (prefers-color-scheme:dark){:root:not([data-theme=light]){" +
    DARK +
    "}}:root[data-theme=dark]{" +
    DARK +
    "}body{margin:0;font:16px/1.75 system-ui,sans-serif;background:var(--bg);color:var(--ink);word-break:keep-all;overflow-wrap:anywhere}" +
    "main{max-width:36rem;padding:12vh max(1rem,3vw) 3rem}h1,h2{font-weight:800;letter-spacing:-.02em;line-height:1.25;margin:0}" +
    "h1{font-size:clamp(1.9rem,1.4rem + 3vw,2.75rem)}h2{font-size:1.35rem;margin:3rem 0 1rem}p{margin:1rem 0 1.5rem;color:var(--soft)}" +
    "ul{margin:0;padding:0;list-style:none;border-top:1px solid var(--line)}li{border-bottom:1px solid var(--line)}" +
    "a{display:block;padding:.65rem 0;color:var(--link);font-weight:600;text-underline-offset:.2em}" +
    "button{font:inherit;font-weight:700;min-height:2.75rem;padding:0 1.25rem;border:0;border-radius:0;background:var(--link);color:var(--on);cursor:pointer}" +
    ":focus-visible{outline:2px solid var(--link);outline-offset:2px}" +
    "</style></head><body><main><h1 id=t></h1><p id=b></p><button id=r type=button></button><h2 id=k hidden></h2><ul id=l hidden></ul></main><script>" +
    "var W=" +
    JSON.stringify(OFFLINE) +
    ";var m=/(?:^|; )lang=([^;]+)/.exec(document.cookie),n=navigator.language||'',g=m?decodeURIComponent(m[1]):/^ko/.test(n)?'ko':/^en/.test(n)?'en-GB':/^zh/.test(n)?'zh-TW':'ja';" +
    "if(!W[g])g='ja';var w=W[g].map(function(x){return x.split('|').join('\\u200b')}),e=document.documentElement;e.lang=g;document.title=w[0];" +
    "try{var h=localStorage.getItem('theme');if(h==='light'||h==='dark')e.setAttribute('data-theme',h)}catch(x){}" +
    "document.getElementById('t').textContent=w[0];document.getElementById('b').textContent=w[1];" +
    "var r=document.getElementById('r');r.textContent=w[3];r.onclick=function(){location.reload()};addEventListener('online',r.onclick);" +
    "var seen={};try{(JSON.parse(localStorage.getItem('recent'))||[]).forEach(function(i){seen[new URL(i.u,location.href).href]=i.t})}catch(x){}" +
    "caches.open('pages').then(function(c){return c.keys()}).then(function(keys){var l=document.getElementById('l');" +
    "keys.reverse().forEach(function(k){var a=document.createElement('a');a.href=k.url;var u=new URL(k.url);a.textContent=seen[k.url]||decodeURIComponent(u.pathname+u.search);" +
    "var li=document.createElement('li');li.append(a);l.append(li)});if(keys.length){var h=document.getElementById('k');h.textContent=w[2];h.hidden=l.hidden=false}})" +
    "</script></body></html>";
  return new Response(body, {
    status: 503,
    headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" },
  });
}

// --- 通知 ------------------------------------------------------------------------------------------
self.addEventListener("push", function (event) {
  var data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (e) {
    data = { title: event.data ? event.data.text() : "" };
  }
  event.waitUntil(
    self.registration.showNotification(data.title || "Hangar", {
      body: data.body || "",
      icon: "/icon-192.png",
      badge: "/icon-192.png",
      tag: data.tag || undefined,
      lang: data.lang || undefined,
      data: { url: typeof data.url === "string" && data.url.charAt(0) === "/" ? data.url : "/" },
    }),
  );
});

self.addEventListener("notificationclick", function (event) {
  event.notification.close();
  var target = new URL((event.notification.data && event.notification.data.url) || "/", self.location.origin).href;
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(function (open) {
      for (var i = 0; i < open.length; i += 1) {
        if (open[i].url === target && "focus" in open[i]) return open[i].focus();
      }
      return self.clients.openWindow(target);
    }),
  );
});
