// どのサイトのページにも足す共通の部品（homepage/common.py の Layer が </head> の前に入れる）:
// - 全サイト横断の検索・移動（Ctrl+K。CoreLab と VAL Tracker は自分の Ctrl+K があるので Ctrl+Shift+K）と、ヘッダーの虫眼鏡。
//   各サイトの中身は打っている間に /_common/find.json から（homepage/find.py。JavaScript なしの同じものは /search）
// - 最近見たもの（このブラウザの localStorage "recent"。設定ページで止める・消す）
// - 初めての人への 3 枚の案内（どこか 1 サイトで 1 度だけ）
// - 電波がなくても見たページを開けるようにする Service Worker（/sw.js）の登録
// - 設定ページ（/settings）の部品: 文字の大きさ・ダークモード・最近見たもの・通知・保存したページ・案内
// 文は 4 言語をここに持つ（ページの <html lang> で選ぶ）。サイトの一覧と名前は /_common/sites.json から。
(function () {
  "use strict";
  var d = document;
  var root = d.documentElement;
  var LANGS = ["ja", "ko", "en-GB", "zh-TW"];
  var lang =
    LANGS.indexOf(root.lang) >= 0
      ? root.lang
      : /^ko/.test(root.lang)
        ? "ko"
        : /^en/.test(root.lang)
          ? "en-GB"
          : /^zh/.test(root.lang)
            ? "zh-TW"
            : "ja";
  var WORDS = {
    "ja": {
      find: "全サイトを検索",
      hint: "サイト・ページ・最近見たものを探す",
      openIn: "「{q}」を {site} で開く",
      searchIn: "「{q}」を {site} で検索",
      searchAll: "「{q}」を全サイトで検索",
      recent: "最近見たもの",
      sites: "サイト",
      pages: "ページ",
      none: "当てはまるものがありません",
      keys: "↑↓ で選ぶ　Enter で開く　Esc で閉じる",
      next: "次へ",
      done: "閉じる",
      openSettings: "設定を開く",
      step: "{n} / {all}",
      saved: "保存しました",
      cleared: "消しました",
      empty: "まだありません",
      offlineCount: "この端末に保存したページ: {n} 件",
      pushOn: "この端末で受け取っています",
      pushOff: "受け取っていません",
      pushStart: "この端末で受け取る",
      pushStop: "受け取るのをやめる",
      pushTest: "試しに 1 件送る",
      pushSent: "送りました。数秒で届きます",
      pushDenied: "通知がブラウザで止められています。アドレスバーのサイト設定から許可してください。",
      pushNone:
        "このブラウザでは通知を受け取れません。iPhone と iPad は、共有ボタンから「ホーム画面に追加」して開くと受け取れます。",
      pushServer: "いまは通知を送れません。時間をおいてもう一度どうぞ。",
      pushPick: "知らせてほしいサイトを 1 つ以上選んでください。",
      ago: { now: "いま", m: "{n} 分前", h: "{n} 時間前", d: "{n} 日前" },
    },
    "ko": {
      find: "모든 사이트 검색",
      hint: "사이트, 페이지, 최근 본 항목 찾기",
      openIn: "{site}에서 \u201c{q}\u201d 열기",
      searchIn: "{site}에서 \u201c{q}\u201d 검색",
      searchAll: "모든 사이트에서 \u201c{q}\u201d 검색",
      recent: "최근 본 항목",
      sites: "사이트",
      pages: "페이지",
      none: "해당하는 항목이 없습니다",
      keys: "↑↓ 선택　Enter 열기　Esc 닫기",
      next: "다음",
      done: "닫기",
      openSettings: "설정 열기",
      step: "{n} / {all}",
      saved: "저장했습니다",
      cleared: "지웠습니다",
      empty: "아직 없습니다",
      offlineCount: "이 기기에 저장한 페이지: {n}개",
      pushOn: "이 기기에서 받고 있습니다",
      pushOff: "받지 않고 있습니다",
      pushStart: "이 기기에서 받기",
      pushStop: "그만 받기",
      pushTest: "시험으로 1건 보내기",
      pushSent: "보냈습니다. 몇 초 안에 도착합니다",
      pushDenied: "브라우저에서 알림이 막혀 있습니다. 주소창의 사이트 설정에서 허용해 주세요.",
      pushNone:
        "이 브라우저에서는 알림을 받을 수 없습니다. iPhone과 iPad는 공유 버튼에서 \u201c홈 화면에 추가\u201d한 뒤 열면 받을 수 있습니다.",
      pushServer: "지금은 알림을 보낼 수 없습니다. 잠시 후 다시 시도해 주세요.",
      pushPick: "알림을 받을 사이트를 하나 이상 골라 주세요.",
      ago: { now: "방금", m: "{n}분 전", h: "{n}시간 전", d: "{n}일 전" },
    },
    "en-GB": {
      find: "Search all sites",
      hint: "Find a site, a page or something you viewed",
      openIn: "Open \u2018{q}\u2019 in {site}",
      searchIn: "Search {site} for \u2018{q}\u2019",
      searchAll: "Search all sites for \u2018{q}\u2019",
      recent: "Recently viewed",
      sites: "Sites",
      pages: "Pages",
      none: "Nothing matches",
      keys: "\u2191\u2193 to choose   Enter to open   Esc to close",
      next: "Next",
      done: "Close",
      openSettings: "Open settings",
      step: "{n} of {all}",
      saved: "Saved",
      cleared: "Cleared",
      empty: "Nothing yet",
      offlineCount: "Pages kept on this device: {n}",
      pushOn: "This device receives them",
      pushOff: "Not receiving",
      pushStart: "Receive them on this device",
      pushStop: "Stop receiving",
      pushTest: "Send one as a test",
      pushSent: "Sent. It should arrive in a few seconds",
      pushDenied: "Notifications are blocked in your browser. Allow them in the site settings next to the address bar.",
      pushNone:
        "This browser cannot receive notifications. On iPhone and iPad, use Share then \u2018Add to Home Screen\u2019 and open it from there.",
      pushServer: "Notifications cannot be sent right now. Please try again later.",
      pushPick: "Choose at least one site to hear about.",
      ago: { now: "just now", m: "{n} min ago", h: "{n} h ago", d: "{n} d ago" },
    },
    "zh-TW": {
      find: "搜尋所有網站",
      hint: "尋找網站、頁面或最近看過的內容",
      openIn: "在 {site} 開啟「{q}」",
      searchIn: "在 {site} 搜尋「{q}」",
      searchAll: "在所有網站搜尋「{q}」",
      recent: "最近看過",
      sites: "網站",
      pages: "頁面",
      none: "沒有符合的項目",
      keys: "↑↓ 選擇　Enter 開啟　Esc 關閉",
      next: "下一步",
      done: "關閉",
      openSettings: "開啟設定",
      step: "{n} / {all}",
      saved: "已儲存",
      cleared: "已清除",
      empty: "還沒有",
      offlineCount: "儲存在這台裝置的頁面：{n} 頁",
      pushOn: "這台裝置正在接收",
      pushOff: "沒有接收",
      pushStart: "在這台裝置接收",
      pushStop: "停止接收",
      pushTest: "傳送一則測試",
      pushSent: "已傳送，幾秒內會收到",
      pushDenied: "瀏覽器封鎖了通知。請在網址列旁的網站設定中允許。",
      pushNone: "這個瀏覽器無法接收通知。iPhone 和 iPad 請從分享按鈕「加入主畫面」後再開啟。",
      pushServer: "現在無法傳送通知，請稍後再試。",
      pushPick: "請至少選擇一個要通知的網站。",
      ago: { now: "剛剛", m: "{n} 分鐘前", h: "{n} 小時前", d: "{n} 天前" },
    },
  };
  var w = WORDS[lang];
  var here = location.pathname;
  // 自分の Ctrl+K を持つサイト（CoreLab はコマンド検索、VAL Tracker はプレイヤー検索）
  var ownCtrlK = /^\/(infra|val)(\/|$)/.test(here);

  function say(text, values) {
    return text.replace(/\{(\w+)\}/g, function (all, key) {
      return values && key in values ? values[key] : all;
    });
  }
  function load(key, fallback) {
    try {
      var raw = localStorage.getItem(key);
      return raw === null ? fallback : JSON.parse(raw);
    } catch (e) {
      return fallback;
    }
  }
  function keep(key, value) {
    try {
      if (value === null) localStorage.removeItem(key);
      else localStorage.setItem(key, JSON.stringify(value));
      return true;
    } catch (e) {
      return false;
    }
  }
  function make(tag, className, text) {
    var el = d.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
  }
  function svg(paths) {
    var ns = "http://www.w3.org/2000/svg";
    var icon = d.createElementNS(ns, "svg");
    icon.setAttribute("viewBox", "0 0 24 24");
    icon.setAttribute("aria-hidden", "true");
    paths.forEach(function (shape) {
      var el = d.createElementNS(ns, shape[0]);
      Object.keys(shape[1]).forEach(function (name) {
        el.setAttribute(name, shape[1][name]);
      });
      icon.append(el);
    });
    return icon;
  }
  function ago(time) {
    var minutes = Math.max(0, Math.round((Date.now() - time) / 60000));
    if (minutes < 1) return w.ago.now;
    if (minutes < 60) return say(w.ago.m, { n: minutes });
    if (minutes < 60 * 24) return say(w.ago.h, { n: Math.round(minutes / 60) });
    return say(w.ago.d, { n: Math.round(minutes / 1440) });
  }

  // --- サイトの一覧（/_common/sites.json、ページの言語で。タブの間はセッションに取っておく） ---------------------
  var sitesPromise = null;
  function sites() {
    if (sitesPromise) return sitesPromise;
    var key = "common-sites2-" + lang; // 形を変えたら番号を上げる（開いたままのタブに前の形が残っている）
    try {
      var kept = JSON.parse(sessionStorage.getItem(key) || "null");
      if (kept && kept.sites) return (sitesPromise = Promise.resolve(kept));
    } catch (e) {
      // 取っておけなければ毎回読む
    }
    sitesPromise = fetch("/_common/sites.json?lang=" + encodeURIComponent(lang), { credentials: "same-origin" })
      .then(function (answer) {
        if (!answer.ok) throw new Error(answer.status);
        return answer.json();
      })
      .then(function (data) {
        try {
          sessionStorage.setItem(key, JSON.stringify(data));
        } catch (e) {
          // そのまま使う
        }
        return data;
      })
      .catch(function () {
        sitesPromise = null;
        return { sites: [], pages: [] };
      });
    return sitesPromise;
  }
  function siteOf(path, list) {
    var found = null;
    list.forEach(function (site) {
      if (path === site.mount || path.indexOf(site.mount + "/") === 0) found = site;
    });
    return found;
  }

  // --- 最近見たもの -----------------------------------------------------------------------------
  var RECENT_MAX = 30;
  // 記録しないページ: 持ち主のログイン・保守・設定そのもの・一覧の検索の中継
  var NOT_RECORDED = /^\/(owner|_ops|settings|search|_common)(\/|$)|^\/$/;
  var FAILED = d.querySelector('meta[name="common-error"]'); // 404 や 500 のページ（common.py が印を付ける）
  function recent() {
    var list = load("recent", []);
    return Array.isArray(list)
      ? list.filter(function (item) {
          return item && typeof item.u === "string" && item.u.charAt(0) === "/" && typeof item.t === "string";
        })
      : [];
  }
  function record() {
    if (load("recent-off", false) || NOT_RECORDED.test(here) || FAILED) return;
    var title = (d.title || "").trim();
    if (!title) return;
    var address = location.pathname + location.search + (location.hash.length > 2 ? location.hash : "");
    var list = recent().filter(function (item) {
      return item.u !== address;
    });
    list.unshift({ u: address, t: title.slice(0, 140), at: Date.now() });
    keep("recent", list.slice(0, RECENT_MAX));
  }

  // --- 横断検索（Ctrl+K） -----------------------------------------------------------------------
  var dialog = null;
  function palette() {
    if (!dialog) dialog = buildPalette();
    if (!dialog.open) dialog.showModal();
    var input = dialog.querySelector("input");
    input.value = "";
    input.dispatchEvent(new Event("input"));
    input.focus();
  }
  function buildPalette() {
    var box = make("dialog", "common-palette");
    box.setAttribute("aria-label", w.find);
    var form = make("div", "common-palette-field");
    var input = make("input");
    input.type = "search";
    input.placeholder = w.hint;
    input.setAttribute("aria-label", w.hint);
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-expanded", "true");
    input.setAttribute("aria-controls", "common-palette-list");
    input.setAttribute("autocomplete", "off");
    input.setAttribute("enterkeyhint", "go");
    // 言葉で: 欄の中の「×」（文字を消す）と並ぶので
    var shut = make("button", "common-palette-close", w.done);
    shut.type = "button";
    shut.addEventListener("click", function () {
      box.close();
    });
    form.append(input, shut);
    var list = make("ul", "common-palette-list");
    list.id = "common-palette-list";
    list.setAttribute("role", "listbox");
    var foot = make("p", "common-palette-keys", w.keys);
    box.append(form, list, foot);
    var data = { sites: [], pages: [] };
    var options = [];
    var chosen = 0;
    var found = { q: "", sites: [] }; // 各サイトの中身（find.json の答え）と、その言葉

    function option(group, text, note, href, fit) {
      return { group: group, text: text, note: note || "", href: href, fit: fit || 0 };
    }
    // その形の言葉（Riot ID、YouTube のリンク）をそのまま受け取るサイトか（sites.toml の takes）
    function takes(site, raw) {
      try {
        return !!(site.search && site.takes && new RegExp(site.takes).test(raw));
      } catch (e) {
        return false;
      }
    }
    function searchIn(site, raw) {
      return "/search?site=" + encodeURIComponent(site.mount) + "&q=" + encodeURIComponent(raw);
    }
    // 見比べるときの形: 全角・半角、大文字・小文字、ひらがな・カタカナ（変換する前の「らんきんぐ」）を同じに（find.py と同じ）
    function folded(text) {
      return text
        .replace(/[\u200b\u2060]/g, "") // 改行の印（homepage/common.py の broken）
        .normalize("NFKC")
        .toLowerCase()
        .trim()
        .replace(/[\u3041-\u3096]/g, function (kana) {
          return String.fromCharCode(kana.charCodeAt(0) + 0x60);
        });
    }
    function matches(find, words) {
      var text = folded(words);
      return find.split(/\s+/).every(function (part) {
        return text.indexOf(part) >= 0;
      });
    }
    // 題名の近さ: 同じ 4、その言葉で始まる 3、含む 2、ひとことやアドレスだけ 1。
    // others（ほかの呼び名。「ニュース, 新聞」）にそのままあれば、題名が同じなのと同じ
    function fit(find, title, others) {
      var text = folded(title);
      if (text === find || (others && folded(others).split(/,\s*/).indexOf(find) >= 0)) return 4;
      return text.indexOf(find) === 0 ? 3 : matches(find, title) ? 2 : 1;
    }
    // 近いものから（同じ近さなら、もとの順）
    function nearest(rows) {
      return rows.slice().sort(function (a, b) {
        return b.fit - a.fit;
      });
    }
    // いちばん近いものを持つ所から出し、上に出たページはくり返さない（同じ所の中のくり返しは、そのサイトの答えのまま）
    function arranged(groups) {
      var shown = {};
      return groups
        .filter(function (rows) {
          return rows.length;
        })
        .sort(function (a, b) {
          return b[0].fit - a[0].fit;
        })
        .map(function (rows) {
          var fresh = rows.filter(function (row) {
            return !shown[row.href];
          });
          fresh.forEach(function (row) {
            shown[row.href] = true;
          });
          return fresh;
        });
    }
    function draw() {
      var raw = input.value.trim();
      var find = folded(raw);
      var before = chosen > 0 && options[chosen] ? options[chosen].href : "";
      var seen = recent().filter(function (item) {
        return !find || matches(find, item.t + " " + item.u);
      });
      seen = seen.slice(0, find ? 6 : 5).map(function (item) {
        return option(w.recent, item.t, ago(item.at), item.u, find && fit(find, item.t));
      });
      var places = [];
      data.sites.forEach(function (site) {
        var near = 0;
        if (find) {
          if (!matches(find, [site.name, site.about, site.called, site.mount].join(" "))) return;
          near = Math.max(2, fit(find, site.name, site.called)); // 説明にある言葉は、名前にあるのと同じに
        }
        places.push(option(w.sites, site.name, site.about, site.mount + "/", near));
      });
      var pages = [];
      if (find)
        data.sites.forEach(function (site) {
          (site.links || []).forEach(function (link) {
            if (matches(find, link[0] + " " + site.name))
              pages.push(option(w.pages, link[0], site.name, link[1], fit(find, link[0])));
          });
        });
      // PC アプリ（Hangar）のブックマークと設定（homepage/shell/hangar.js が window.hangarPages に入れる）
      (data.pages || []).concat(window.hangarPages || []).forEach(function (page) {
        if (!find || matches(find, page[0] + " " + (page[2] || "")))
          pages.push(option(w.pages, page[0], "", page[1], find && fit(find, page[0], page[2])));
      });
      var groups = [nearest(seen), nearest(places), nearest(pages)];
      var first = [];
      var last = [];
      if (raw) {
        // 各サイトの中身（並びはサイトの答えのまま）。続きを打っている間は、前の答えのうちまだ当てはまるものを出しておく
        found.sites.forEach(function (site) {
          var from = siteOf(site.mount, data.sites);
          var asked = folded(found.q);
          if (!from || !asked || find.indexOf(asked) !== 0) return;
          groups.push(
            site.items
              .filter(function (item) {
                return find === asked || matches(find, item[0] + " " + item[2]);
              })
              .map(function (item) {
                return option(from.name, item[0], item[2], item[1], fit(find, item[0]));
              }),
          );
        });
        groups = arranged(groups);
        // その形の言葉を受け取るサイトは先頭、入れた言葉での検索（いまいるサイトを先に）は終わりに
        var mine = siteOf(here, data.sites);
        last.push(option(w.find, say(w.searchAll, { q: raw }), "", "/search?q=" + encodeURIComponent(raw)));
        data.sites
          .slice()
          .sort(function (a, b) {
            return (b === mine) - (a === mine);
          })
          .forEach(function (site) {
            if (takes(site, raw))
              first.push(option(w.find, say(w.openIn, { q: raw, site: site.name }), "", searchIn(site, raw)));
            else if (site.search && !site.only)
              last.push(option(w.find, say(w.searchIn, { q: raw, site: site.name }), site.hint, searchIn(site, raw)));
          });
      }
      options = [].concat.apply(first, groups).concat(last);
      list.replaceChildren();
      var group = "";
      options.forEach(function (item, n) {
        if (item.group !== group) {
          group = item.group;
          var head = make("li", "common-palette-group", group);
          head.setAttribute("role", "presentation");
          list.append(head);
        }
        var li = make("li", "common-palette-item");
        li.setAttribute("role", "option");
        li.id = "common-option-" + n;
        var a = make("a");
        a.href = item.href;
        a.tabIndex = -1;
        a.append(make("span", "common-palette-text", item.text));
        if (item.note) a.append(make("span", "common-palette-note", item.note));
        li.append(a);
        li.addEventListener("mousemove", function () {
          if (chosen !== n) {
            chosen = n;
            mark();
          }
        });
        list.append(li);
      });
      if (!options.length) list.append(make("li", "common-palette-none", w.none));
      // 答えが届いて並び直しても、矢印で選んでいた行はそのまま
      chosen = Math.max(
        0,
        options.findIndex(function (item) {
          return before && item.href === before;
        }),
      );
      mark();
    }
    function mark() {
      var items = list.querySelectorAll(".common-palette-item");
      items.forEach(function (li, n) {
        li.setAttribute("aria-selected", n === chosen ? "true" : "false");
      });
      if (items[chosen]) {
        input.setAttribute("aria-activedescendant", items[chosen].id);
        items[chosen].scrollIntoView({ block: "nearest" });
      } else input.removeAttribute("aria-activedescendant");
    }
    // 各サイトの中身を聞く: 打つのが止まってから（変換中は聞かない）。前の問い合わせは取り消す
    var waiting = 0;
    var asking = null;
    function look() {
      var raw = input.value.trim();
      clearTimeout(waiting);
      if (asking) asking.abort();
      asking = null;
      if (raw.length < 2 || raw === found.q) return;
      waiting = setTimeout(function () {
        asking = new AbortController();
        fetch("/_common/find.json?q=" + encodeURIComponent(raw), { credentials: "same-origin", signal: asking.signal })
          .then(function (answer) {
            if (!answer.ok) throw new Error(answer.status);
            return answer.json();
          })
          .then(function (got) {
            if (input.value.trim() !== raw) return;
            found = { q: raw, sites: got.sites || [] };
            draw();
          })
          .catch(function () {
            // 取り消した・つながらない: サイトごとの検索はそのまま使える
          });
      }, 250);
    }
    input.addEventListener("input", function (event) {
      chosen = 0;
      draw();
      if (!event.isComposing) look();
    });
    input.addEventListener("compositionend", look);
    input.addEventListener("keydown", function (event) {
      if (event.isComposing) return;
      if (event.key === "Escape") {
        // 検索の欄は 1 度目の Esc で文字を消すだけなので、ここで閉じる（下の「Esc で閉じる」のとおり）
        event.preventDefault();
        box.close();
      } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        if (!options.length) return;
        chosen = (chosen + (event.key === "ArrowDown" ? 1 : options.length - 1)) % options.length;
        mark();
      } else if (event.key === "Enter" && options[chosen]) {
        event.preventDefault();
        location.assign(options[chosen].href);
      }
    });
    box.addEventListener("click", function (event) {
      if (event.target === box) box.close();
    });
    // スマホの画面のキーボードは一覧の下に重なり、そこの行はスクロールしても出てこない: 見えている所に収める
    var seen = window.visualViewport;
    var whole = 0;
    if (seen)
      seen.addEventListener("resize", function () {
        whole = Math.max(whole, window.innerHeight, seen.height);
        box.classList.toggle("over-keyboard", whole - seen.height > 120 && seen.scale < 1.01);
        box.style.setProperty("--seen", Math.floor(seen.height) + "px");
      });
    sites().then(function (got) {
      data = got;
      if (box.open) draw();
    });
    d.body.append(box);
    return box;
  }
  function findButton() {
    var button = make("button", "common-find");
    button.type = "button";
    button.title = w.find + (ownCtrlK ? " (Ctrl+Shift+K)" : " (Ctrl+K)");
    button.setAttribute("aria-label", w.find);
    button.setAttribute("aria-keyshortcuts", ownCtrlK ? "Control+Shift+K" : "Control+K");
    button.append(
      svg([
        ["circle", { cx: "10.5", cy: "10.5", r: "6.5" }],
        ["path", { d: "m15.5 15.5 5 5" }],
      ]),
    );
    button.addEventListener("click", palette);
    return button;
  }
  // ヘッダーのダークモードのボタンの前に虫眼鏡（どのサイトもヘッダーにそのボタンを持つ）
  function placeButton() {
    var header = d.querySelector("body > header, .site > header, header.topbar, header.top, header.ln");
    var theme = header && header.querySelector("#theme, #theme-toggle, #themeBtn");
    if (!theme || d.querySelector(".common-find")) return null;
    var button = findButton();
    theme.parentNode.insertBefore(button, theme);
    // ヘッダーに入りきらない幅（320 px の NewsBridge など）では出さない: ページを横にはみ出させない
    var fit = function () {
      var page = d.documentElement;
      button.hidden = false;
      if (page.scrollWidth <= innerWidth + 1) return;
      button.hidden = true;
      if (page.scrollWidth > innerWidth + 1) button.hidden = false; // はみ出しはこのボタンのせいではない
    };
    fit();
    var waiting = 0;
    window.addEventListener("resize", function () {
      clearTimeout(waiting);
      waiting = setTimeout(fit, 150);
    });
    return button;
  }
  window.addEventListener(
    "keydown",
    function (event) {
      if (!(event.ctrlKey || event.metaKey) || event.altKey || event.key.toLowerCase() !== "k") return;
      if (event.shiftKey || !ownCtrlK) {
        event.preventDefault();
        event.stopPropagation();
        palette();
      }
    },
    true,
  );

  // --- キーボードで進んだ先 -----------------------------------------------------------------------------
  // ブラウザに任せると困ることが 2 つある
  // 1. 進んだ先が少しでも見えていれば動かさない（横に動く列はどのブラウザも、ページの上下は Firefox）。端や、画面に
  //    残る帯（ヘッダー、下のタブ）で切れたまま読めない
  // 2. 残る帯の中へ進むと、帯の高さを空けよう（各サイトの scroll-padding）として、ページが半画面ずつ動く（Chrome）
  // ブラウザが自分で動かしたあとに、全体が見える所まで動かし、帯の中ならページは元の所へ戻す。画面の半分より高いもの
  // （本文など）と、キーを押したからではなくスクリプトが動かした先には触らない
  var byKey = false;
  var before = 0;
  function noKey() {
    byKey = false;
  }
  d.addEventListener(
    "keydown",
    function (event) {
      byKey = /^(Tab|Arrow)/.test(event.key);
      before = window.scrollY;
    },
    true,
  );
  d.addEventListener("keyup", noKey, true);
  d.addEventListener("pointerdown", noKey, true);
  window.addEventListener("blur", noKey);
  d.addEventListener("focusin", function (event) {
    var el = event.target;
    var box = byKey && el.getBoundingClientRect ? el.getBoundingClientRect() : null;
    noKey();
    if (!box || box.height > innerHeight / 2) return;
    var bar = el;
    while (bar && !/fixed|sticky/.test(getComputedStyle(bar).position)) bar = bar.parentElement;
    var stays = bar && box.top >= 0 && box.bottom <= innerHeight;
    requestAnimationFrame(function () {
      if (d.activeElement !== el) return;
      el.scrollIntoView({ block: "nearest", inline: "nearest" });
      if (stays) window.scrollTo({ top: before, behavior: "instant" });
      // 帯の、画面の外へ出ている段（NewsBridge のヘッダーの上の段）は、ページの一番上でだけ見える
      else if (bar && el.getBoundingClientRect().top < 0) window.scrollTo({ top: 0, behavior: "instant" });
    });
  });

  // --- 印刷と PDF ---------------------------------------------------------------------------------------
  // 背景の色は紙に出ないので、ダークモードのままだと明るい文字だけが薄い灰色で残る。印刷の間だけライトの色にする
  var printing = false;
  var themeOnScreen = null;
  window.addEventListener("beforeprint", function () {
    if (printing) return;
    printing = true;
    themeOnScreen = root.getAttribute("data-theme");
    root.setAttribute("data-theme", "light");
  });
  window.addEventListener("afterprint", function () {
    printing = false;
    if (themeOnScreen) root.setAttribute("data-theme", themeOnScreen);
    else root.removeAttribute("data-theme");
  });

  // --- 初めての人への案内（3 枚。どこか 1 サイトで 1 度だけ） -----------------------------------------
  function tour(button) {
    if (load("tour-done", false) || (NOT_RECORDED.test(here) && here !== "/") || FAILED) return;
    if (/^\/infra(\/|$)/.test(here)) return; // CoreLab は自分の「はじめての方へ」を出す
    if (navigator.webdriver && !sessionStorage.getItem("common-tour-test")) return;
    if (window.top !== window) return;
    sites().then(function (data) {
      if (!data.tour) return; // 読めなかった
      var site = siteOf(here, data.sites) || { name: data.home, intro: data.intro };
      var steps = [
        { title: site.name, body: site.intro || site.about || data.intro, target: null },
        {
          title: data.tour[0][0],
          body: data.tour[0][1],
          target: d.querySelector("header details.lang, header .lang, #langMenu"),
        },
        {
          title: data.tour[1][0],
          body: data.tour[1][1],
          target: button && !button.hidden ? button : null,
          settings: true,
        },
      ];
      var card = make("section", "common-tour");
      card.setAttribute("role", "dialog");
      card.setAttribute("aria-labelledby", "common-tour-title");
      var count = make("p", "common-tour-count");
      var title = make("h2", "common-tour-title");
      title.id = "common-tour-title";
      var body = make("p", "common-tour-body");
      var row = make("div", "common-tour-row");
      var settings = make("a", "common-tour-settings", w.openSettings);
      settings.href = "/settings";
      var next = make("button", "common-tour-next", w.next);
      next.type = "button";
      var close = make("button", "common-tour-close", "\u00d7");
      close.type = "button";
      close.setAttribute("aria-label", w.done);
      row.append(settings, next);
      card.append(close, count, title, body, row);
      var at = 0;
      var lit = null;
      function show() {
        var step = steps[at];
        count.textContent = say(w.step, { n: at + 1, all: steps.length });
        title.textContent = step.title;
        body.textContent = step.body;
        settings.hidden = !step.settings;
        next.textContent = at === steps.length - 1 ? w.done : w.next;
        if (lit) lit.classList.remove("common-spot");
        lit = step.target && step.target.getClientRects().length ? step.target : null;
        if (lit) lit.classList.add("common-spot");
      }
      function end() {
        keep("tour-done", true);
        if (lit) lit.classList.remove("common-spot");
        card.remove();
        d.removeEventListener("keydown", escape);
      }
      function escape(event) {
        if (event.key === "Escape" && !(dialog && dialog.open)) end();
      }
      next.addEventListener("click", function () {
        if (at === steps.length - 1) end();
        else {
          at += 1;
          show();
          next.focus();
        }
      });
      close.addEventListener("click", end);
      settings.addEventListener("click", function () {
        keep("tour-done", true);
      });
      d.addEventListener("keydown", escape);
      show();
      d.body.append(card);
    });
  }

  // --- 電波がなくても見たページを開ける（/sw.js） ---------------------------------------------------
  function offline() {
    if (
      !("serviceWorker" in navigator) ||
      (location.protocol !== "https:" && location.hostname !== "localhost" && location.hostname !== "127.0.0.1")
    )
      return;
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function () {
      // 登録できなくてもページはそのまま使える
    });
  }

  // --- 設定ページ（/settings） -------------------------------------------------------------------
  function settingsPage(page) {
    var note = function (where, text) {
      var out = page.querySelector(where);
      if (!out) return;
      out.textContent = text;
      clearTimeout(out.timer);
      out.timer = setTimeout(function () {
        out.textContent = "";
      }, 4000);
    };

    // 文字の大きさ（early.js が各ページで最初に当てる）
    var size = "m";
    try {
      size = localStorage.getItem("text-size") || "m";
    } catch (e) {
      // 標準のまま
    }
    page.querySelectorAll("input[name=text-size]").forEach(function (radio) {
      radio.checked = radio.value === size;
      radio.addEventListener("change", function () {
        try {
          if (radio.value === "m") localStorage.removeItem("text-size");
          else localStorage.setItem("text-size", radio.value); // early.js が読む（JSON ではなくそのまま）
        } catch (e) {
          return;
        }
        if (radio.value === "m") root.removeAttribute("data-text-size");
        else root.setAttribute("data-text-size", radio.value);
      });
    });

    // ダークモード（各サイトと同じ localStorage "theme"。ヘッダーのボタンと同じ働き）
    var theme = function () {
      try {
        return localStorage.getItem("theme") || "auto";
      } catch (e) {
        return "auto";
      }
    };
    page.querySelectorAll("input[name=theme]").forEach(function (radio) {
      radio.checked = radio.value === theme();
      radio.addEventListener("change", function () {
        try {
          if (radio.value === "auto") localStorage.removeItem("theme");
          else localStorage.setItem("theme", radio.value);
        } catch (e) {
          return;
        }
        if (radio.value === "auto") root.removeAttribute("data-theme");
        else root.setAttribute("data-theme", radio.value);
      });
    });

    // 最近見たもの
    var list = page.querySelector("#common-recent");
    var drawRecent = function () {
      if (!list) return;
      list.replaceChildren();
      var items = recent();
      items.slice(0, 12).forEach(function (item) {
        var li = make("li");
        var a = make("a", "", item.t);
        a.href = item.u;
        li.append(a, make("span", "common-when", ago(item.at)));
        list.append(li);
      });
      if (!items.length) list.append(make("li", "common-empty", w.empty));
    };
    drawRecent();
    var off = page.querySelector("#common-recent-off");
    if (off) {
      off.checked = !!load("recent-off", false);
      off.addEventListener("change", function () {
        keep("recent-off", off.checked ? true : null);
        note("#common-recent-said", w.saved);
      });
    }
    var forget = page.querySelector("#common-recent-clear");
    if (forget)
      forget.addEventListener("click", function () {
        keep("recent", null);
        drawRecent();
        note("#common-recent-said", w.cleared);
      });

    // 保存したページ（Service Worker のキャッシュ）
    var count = page.querySelector("#common-offline-count");
    var countPages = function () {
      if (!count || !window.caches) return;
      caches
        .open("pages")
        .then(function (cache) {
          return cache.keys();
        })
        .then(function (keys) {
          count.textContent = say(w.offlineCount, { n: keys.length });
        })
        .catch(function () {
          count.textContent = say(w.offlineCount, { n: 0 });
        });
    };
    countPages();
    var drop = page.querySelector("#common-offline-clear");
    if (drop)
      drop.addEventListener("click", function () {
        if (!window.caches) return;
        caches.delete("pages").then(function () {
          countPages();
          note("#common-offline-said", w.cleared);
        });
      });

    // 初めての案内をもう一度
    var again = page.querySelector("#common-tour-again");
    if (again)
      again.addEventListener("click", function () {
        keep("tour-done", null);
      });

    pushSettings(page);
  }

  // 通知（Web Push）: サーバーの鍵（/push/key）で購読し、選んだサイトと言語を /push/subscribe へ
  function pushSettings(page) {
    var box = page.querySelector("#common-push");
    if (!box) return;
    var state = box.querySelector("#common-push-state");
    var start = box.querySelector("#common-push-start");
    var stop = box.querySelector("#common-push-stop");
    var test = box.querySelector("#common-push-test");
    var picks = box.querySelectorAll("input[name=push-site]");
    var said = function (text) {
      state.textContent = text;
    };
    var supported = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
    if (!supported) {
      said(w.pushNone);
      start.disabled = true;
      return;
    }
    var chosenSites = function () {
      return Array.prototype.filter
        .call(picks, function (input) {
          return input.checked;
        })
        .map(function (input) {
          return input.value;
        });
    };
    var post = function (path, body) {
      return fetch(path, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }).then(function (answer) {
        if (!answer.ok) throw new Error(answer.status);
        return answer.json();
      });
    };
    var registration = function () {
      offline();
      return navigator.serviceWorker.ready;
    };
    var current = null;
    var show = function () {
      start.hidden = !!current;
      stop.hidden = test.hidden = !current;
      start.textContent = w.pushStart;
      said(current ? w.pushOn : Notification.permission === "denied" ? w.pushDenied : w.pushOff);
    };
    var mine = load("push-sites", null);
    picks.forEach(function (input) {
      if (Array.isArray(mine)) input.checked = mine.indexOf(input.value) >= 0;
      input.addEventListener("change", function () {
        keep("push-sites", chosenSites());
        if (current)
          post("/push/subscribe", { subscription: current.toJSON(), sites: chosenSites(), lang: lang })
            .then(function () {
              said(w.saved);
            })
            .catch(function () {
              said(w.pushServer);
            });
      });
    });
    registration()
      .then(function (reg) {
        return reg.pushManager.getSubscription();
      })
      .then(function (sub) {
        current = sub;
        show();
      })
      .catch(show);
    start.addEventListener("click", function () {
      var wanted = chosenSites();
      if (!wanted.length) return said(w.pushPick);
      start.disabled = true;
      var key;
      fetch("/push/key", { credentials: "same-origin" })
        .then(function (answer) {
          if (!answer.ok) throw new Error("server");
          return answer.json();
        })
        .then(function (data) {
          key = data.key;
          return Notification.requestPermission();
        })
        .then(function (permission) {
          if (permission !== "granted") throw new Error("denied");
          return registration();
        })
        .then(function (reg) {
          var raw = atob(key.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((key.length + 3) % 4));
          var bytes = new Uint8Array(raw.length);
          for (var i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
          return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes });
        })
        .then(function (sub) {
          current = sub;
          keep("push-sites", wanted);
          return post("/push/subscribe", { subscription: sub.toJSON(), sites: wanted, lang: lang });
        })
        .then(show)
        .catch(function (error) {
          said(error && error.message === "denied" ? w.pushDenied : w.pushServer);
        })
        .then(function () {
          start.disabled = false;
        });
    });
    stop.addEventListener("click", function () {
      if (!current) return;
      var endpoint = current.endpoint;
      current
        .unsubscribe()
        .catch(function () {
          return null;
        })
        .then(function () {
          current = null;
          show();
          return post("/push/unsubscribe", { endpoint: endpoint });
        })
        .catch(function () {
          return null;
        });
    });
    test.addEventListener("click", function () {
      if (!current) return;
      post("/push/test", { endpoint: current.endpoint })
        .then(function () {
          said(w.pushSent);
        })
        .catch(function () {
          said(w.pushServer);
        });
    });
  }

  // --- 始める ----------------------------------------------------------------------------------
  function begin() {
    record();
    window.addEventListener("hashchange", function () {
      setTimeout(record, 400); // CoreLab の画面は # で変わり、題名はそのあとで書き換わる
    });
    var button = placeButton();
    var page = d.getElementById("common-settings");
    if (page) settingsPage(page);
    tour(button);
    offline();
  }
  if (d.readyState === "loading") d.addEventListener("DOMContentLoaded", begin);
  else begin();
})();
