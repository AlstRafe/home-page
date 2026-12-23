// Hangar（全サイトの PC アプリ）がどのサイトのページにも足すもの（homepage/desktop.py の Shell）:
// - Alt+1〜5 でサイトを移る、Alt+Home でサイト一覧
// - Ctrl+K でサイトを選ぶ（VAL Tracker のページは自分の Ctrl+K を持つので、そこでは出さない）
// - 新しい版があれば上に細い帯（VAL Tracker のページは自分の帯を出す）
// - Ctrl+N 新しいウィンドウ、Ctrl+Shift+M ミニウィンドウ、Ctrl か中ボタンでリンクを新しいウィンドウに
// - Ctrl+D でこのページをブックマーク（Ctrl+K の一覧に出る）
// - アプリの設定（/hangar/）を開く歯車をヘッダーに、Ctrl+, でも（VAL Tracker の Ctrl+, は自分の設定。そのページの上に
//   アプリの設定へのリンクを出す）
// - 初回の「この PC の確認」に問題があれば上に帯
// 文と一覧はアプリがこのスクリプトの data-* に入れる。
(function () {
  "use strict";
  var me = document.currentScript;
  if (!me) return;
  var sites = JSON.parse(me.getAttribute("data-sites") || "[]");
  var words = JSON.parse(me.getAttribute("data-words") || "{}");
  var marks = JSON.parse(me.getAttribute("data-bookmarks") || "[]");
  // 全サイト共通の Ctrl+K（homepage/common/common.js）にも、ブックマークとアプリの設定を出す
  window.hangarPages = marks
    .map(function (mark) {
      return ["☆ " + mark.title, mark.page];
    })
    .concat([[words.settings || "", "/hangar/"]]);
  var here = location.pathname;
  var onVal = here === "/val" || here.indexOf("/val/") === 0;

  function go(path) {
    if (path) location.assign(path);
  }

  document.addEventListener("keydown", function (event) {
    if (event.defaultPrevented || event.ctrlKey || event.metaKey) return;
    if (!event.altKey || event.shiftKey) return;
    var index = "12345".indexOf(event.key);
    if (index >= 0 && sites[index]) {
      event.preventDefault();
      go(sites[index].path);
    } else if (event.key === "Home") {
      event.preventDefault();
      go("/");
    }
  });

  // --- Ctrl+K: サイトを選ぶ ------------------------------------------------------
  var dialog = null;
  function palette() {
    if (dialog) {
      dialog.showModal();
      dialog.querySelector("input").select();
      return;
    }
    dialog = document.createElement("dialog");
    dialog.className = "hangar-palette";
    dialog.setAttribute("aria-label", words.palette || "");
    var input = document.createElement("input");
    input.type = "search";
    input.placeholder = words.palette || "";
    input.setAttribute("aria-label", words.palette || "");
    var list = document.createElement("ul");
    dialog.append(input, list);
    var chosen = 0;
    function shown() {
      return Array.prototype.slice.call(list.children).filter(function (li) {
        return !li.hidden;
      });
    }
    function mark() {
      shown().forEach(function (li, n) {
        li.classList.toggle("on", n === chosen);
      });
    }
    var extra = marks
      .map(function (mark) {
        return { path: mark.page, name: "☆ " + mark.title, also: mark.page };
      })
      .concat([{ path: "/hangar/", name: words.settings || "", also: "settings hangar" }]);
    sites.concat(extra).forEach(function (site, n) {
      var li = document.createElement("li");
      var a = document.createElement("a");
      a.href = site.path;
      a.textContent = site.name;
      var key = document.createElement("kbd");
      key.textContent = n < sites.length ? "Alt+" + (n + 1) : "";
      li.append(a, key);
      li.setAttribute("data-find", (site.name + " " + (site.also || "")).toLowerCase());
      list.append(li);
    });
    input.addEventListener("input", function () {
      var find = input.value.trim().toLowerCase();
      Array.prototype.forEach.call(list.children, function (li) {
        li.hidden = find !== "" && li.getAttribute("data-find").indexOf(find) < 0;
      });
      chosen = 0;
      mark();
    });
    input.addEventListener("keydown", function (event) {
      var open = shown();
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        if (!open.length) return;
        chosen = (chosen + (event.key === "ArrowDown" ? 1 : open.length - 1)) % open.length;
        mark();
      } else if (event.key === "Enter" && open[chosen]) {
        event.preventDefault();
        go(open[chosen].querySelector("a").getAttribute("href"));
      }
    });
    dialog.addEventListener("click", function (event) {
      if (event.target === dialog) dialog.close();
    });
    document.body.append(dialog);
    mark();
    dialog.showModal();
  }
  if (!onVal)
    document.addEventListener("keydown", function (event) {
      if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === "k") {
        event.preventDefault();
        palette();
      }
    });

  // --- アプリの設定を開く ----------------------------------------------------------
  var SETTINGS = "/hangar/";
  function gear() {
    var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    var path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", "M4 7h9M19 7h1M4 12h3M13 12h7M4 17h10M20 17h0");
    svg.append(path);
    [
      [16, 7],
      [10, 12],
      [17, 17],
    ].forEach(function (at) {
      var circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
      circle.setAttribute("cx", at[0]);
      circle.setAttribute("cy", at[1]);
      circle.setAttribute("r", 2.2);
      svg.append(circle);
    });
    return svg;
  }
  function settingsLink() {
    var link = document.createElement("a");
    link.href = SETTINGS;
    if (onVal) {
      var main = here === "/val/settings" && document.querySelector("main");
      if (!main) return;
      link.className = "hangar-more";
      link.textContent = (words.settings || "") + " ›";
      main.prepend(link);
      return;
    }
    var theme = document.querySelector("header #theme, header #theme-toggle, header #themeBtn");
    if (!theme) return;
    link.className = "hangar-gear";
    link.title = (words.settings || "") + " (Ctrl+,)";
    link.setAttribute("aria-label", words.settings || "");
    link.setAttribute("aria-keyshortcuts", "Control+,");
    link.append(gear());
    theme.after(link);
  }
  settingsLink();
  if (!onVal)
    document.addEventListener("keydown", function (event) {
      if (event.defaultPrevented || !(event.ctrlKey || event.metaKey) || event.altKey || event.key !== ",") return;
      event.preventDefault();
      go(SETTINGS);
    });

  // --- ウィンドウとブックマーク（homepage/hangar.py の API） -------------------------
  function post(what, body) {
    return fetch("/hangar/api/" + what, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  }
  function note(text) {
    var box = document.createElement("div");
    box.className = "hangar-note";
    box.setAttribute("role", "status");
    box.textContent = text;
    document.body.append(box);
    setTimeout(function () {
      box.remove();
    }, 2500);
  }
  function inApp(link) {
    return link && link.origin === location.origin && !link.hasAttribute("download") && link.target !== "_blank";
  }
  document.addEventListener("keydown", function (event) {
    if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
    var key = event.key.toLowerCase();
    if (key === "n" && !event.shiftKey) {
      event.preventDefault();
      post("window", { page: location.pathname + location.search });
    } else if (key === "m" && event.shiftKey) {
      event.preventDefault();
      post("window", { page: "/hangar/mini", mini: true });
    } else if (key === "d" && !event.shiftKey) {
      event.preventDefault();
      var title = document.title.split(" – ")[0].split(" | ")[0];
      post("bookmark", { title: title, page: location.pathname + location.search }).then(function (answer) {
        if (answer.ok) note(words.bookmarked || "");
      });
    }
  });
  function open(event) {
    var link = event.target.closest && event.target.closest("a[href]");
    if (!inApp(link)) return;
    if (event.type === "auxclick" ? event.button !== 1 : !(event.ctrlKey || event.shiftKey)) return;
    event.preventDefault();
    post("window", { page: link.pathname + link.search });
  }
  document.addEventListener("click", open, true);
  document.addEventListener("auxclick", open, true);

  // --- 初回の確認の帯 --------------------------------------------------------------
  var problems = Number(me.getAttribute("data-problems") || 0);
  if (problems && here.indexOf("/hangar/") !== 0) {
    var warn = document.createElement("a");
    warn.className = "hangar-update";
    warn.href = "/hangar/";
    warn.textContent = (words.problems || "").replace("{n}", problems);
    document.body.prepend(warn);
  }

  // --- 新しい版の帯 --------------------------------------------------------------
  var update = me.getAttribute("data-update");
  if (update && !onVal) {
    var strip = document.createElement("a");
    strip.className = "hangar-update";
    strip.href = update;
    strip.textContent = words.update || "";
    document.body.prepend(strip);
  }
})();
