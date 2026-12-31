// Hangar（PC アプリ）のウィンドウの上のバー（homepage/desktop.py の frame）。サイトのページは下の枠（iframe）に出る。
// - 戻る・進む・再読み込み（ウィンドウにはブラウザーのバーが無い）、サイト、ブックマーク、更新、設定。ページがどれでも
//   同じ場所にあり、使えないときは薄くなるだけで消えない
// - 枠の中のページは shell/hangar.js がキーとリンクをここへ渡す（window.hangar）
// - ほかのサイト（GitHub など）は枠の中では開かず、いつものブラウザーで開く: 枠の CSP（frame-src 'self'）が止めたものも
// - Python からは window.appGo(ページ)（通知、通知領域のメニュー、ジャンプリスト: valtracker/desktop.show_page）
(function () {
  "use strict";
  var $ = function (id) {
    return document.getElementById(id);
  };
  var words = JSON.parse($("bar-words").textContent);
  var frame = $("site");
  var root = document.documentElement;
  // ウィンドウが開いたアドレスのページを枠に出す。ウィンドウ自身のアドレスはバーのもの（/hangar/frame）にそろえる:
  // Python が同じアドレスをもう一度開いても動くように（WebView2 は、いまと同じアドレスへは移らない）
  var FRAME = "/hangar/frame";
  var last = location.pathname + location.search + location.hash;
  if (location.pathname === FRAME) {
    last = new URLSearchParams(location.search).get("page") || remembered() || "/";
    if (!/^\/(?![/\\])/.test(last)) last = "/";
  }
  history.replaceState(null, "", FRAME);

  /** このアプリの中にだけあるページ（公開サイトの同じアドレスには無い）。 */
  var ONLY = /^\/(hangar|val\/(live|friends|progress|collection|settings|checkup))([/?#]|$)/;

  /** このウィンドウで最後に出ていたページ（ウィンドウごと読み直したとき）。 */
  function remembered() {
    try {
      return sessionStorage.getItem("hangar-page");
    } catch (e) {
      return "";
    }
  }

  function get(what) {
    return fetch("/hangar/api/" + what, { cache: "no-store" }).then(function (answer) {
      if (!answer.ok) throw new Error(answer.status);
      return answer.json();
    });
  }
  function post(what, body) {
    return fetch("/hangar/api/" + what, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    }).then(function (answer) {
      if (!answer.ok) throw new Error(answer.status);
      return answer.json();
    });
  }
  /** 新しいウィンドウ（アプリのウィンドウが無い = ブラウザーで動かしているときは、新しいタブ）。 */
  function another(page, mini) {
    post("window", { page: page, mini: !!mini }).catch(function () {
      window.open(page, "_blank");
    });
  }
  var noteEnds;
  function note(text) {
    $("note").textContent = text;
    $("note").hidden = false;
    clearTimeout(noteEnds);
    noteEnds = setTimeout(function () {
      $("note").hidden = true;
    }, 3500);
  }

  // --- 枠の中のページ -------------------------------------------------------------
  /** 枠の window。ほかのサイトやエラーのページで読めなければ null。 */
  function inside() {
    try {
      return frame.contentWindow.location.origin === location.origin ? frame.contentWindow : null;
    } catch (e) {
      return null;
    }
  }
  function here() {
    var win = inside();
    if (win) last = win.location.pathname + win.location.search + win.location.hash;
    try {
      sessionStorage.setItem("hangar-page", last);
    } catch (e) {
      // 読み直したら一覧から
    }
    return last;
  }
  function siteOf(path) {
    var found = "";
    document.querySelectorAll(".sites a").forEach(function (link) {
      var at = link.getAttribute("href");
      if (at !== "/" && path.indexOf(at.slice(0, -1)) === 0 && /^([/?#]|$)/.test(path.slice(at.length - 1))) found = at;
    });
    return found || (path.indexOf("/hangar") === 0 ? "" : "/");
  }
  function show() {
    var win = inside();
    var path = here();
    var steps = win && win.navigation;
    $("back").disabled = steps ? !steps.canGoBack : history.length < 2;
    $("forward").disabled = steps ? !steps.canGoForward : false;
    var site = siteOf(path);
    document.querySelectorAll(".sites a, #places a").forEach(function (link) {
      if (link.getAttribute("href") === site) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    });
    var settings = path.indexOf("/hangar/") === 0;
    if (settings) $("settings").setAttribute("aria-current", "page");
    else $("settings").removeAttribute("aria-current");
    var name = document.querySelector(".sites a[aria-current]");
    $("switch-name").textContent = name ? name.textContent : words.settings;
    var title = win ? win.document.title : "";
    document.title = title || "Hangar";
    frame.title = title || "Hangar";
    marked();
  }
  var loading;
  function busy(on) {
    clearTimeout(loading);
    document.body.classList.toggle("busy", on);
    if (on)
      loading = setTimeout(function () {
        busy(false);
      }, 30000);
  }
  function go(page) {
    closeMenus();
    var win = inside();
    busy(true);
    if (win) {
      if (page === here()) win.location.reload();
      else win.location.assign(page);
    } else frame.src = page;
    return true;
  }
  function reload() {
    var win = inside();
    busy(true);
    if (win) win.location.reload();
    else frame.src = last; // エラーのページ: 最後に開けていたページをもう一度
  }
  frame.addEventListener("load", function () {
    busy(false);
    var win = inside();
    if (win && win.navigation) {
      win.navigation.addEventListener("currententrychange", function () {
        busy(false); // 同じページの中（# や pushState）は load が来ない
        setTimeout(show, 0); // CoreLab は # で画面が変わる
        setTimeout(record, 300); // 題名は、画面を描いてから変わる
      });
      win.navigation.addEventListener("navigate", function (event) {
        if (!event.hashChange && !event.downloadRequest && !event.destination.sameDocument) busy(true);
      });
      win.navigation.addEventListener("navigateerror", function () {
        busy(false);
      });
    }
    show();
    if (!document.activeElement || document.activeElement === document.body || document.activeElement === frame)
      frame.focus(); // スクロールのキーがそのまま効くように
    zoom();
    look();
    ask();
    record();
  });

  // --- ほかのサイトはいつものブラウザーで ----------------------------------------------
  function outside(url) {
    post("outside", { url: url }).then(
      function () {
        note(words.outside);
      },
      function () {
        window.open(url, "_blank", "noopener"); // ウィンドウの外（ブラウザーで動かしているとき）
      },
    );
  }
  document.addEventListener("securitypolicyviolation", function (event) {
    if (event.effectiveDirective !== "frame-src" && event.violatedDirective !== "frame-src") return;
    if (/^https?:/.test(event.blockedURI)) outside(event.blockedURI);
    busy(false);
    frame.src = last;
  });

  // --- メニュー（サイト、ブックマーク） --------------------------------------------------
  function closeMenus(except) {
    document.querySelectorAll(".bar + .menus > .menu").forEach(function (menu) {
      if (menu === except || menu.hidden) return;
      menu.hidden = true;
      var button = document.querySelector('[aria-controls="' + menu.id + '"]'); // 右クリックのメニューには無い
      if (button) button.setAttribute("aria-expanded", "false");
    });
  }
  document.querySelectorAll("[aria-controls]").forEach(function (button) {
    button.addEventListener("click", function () {
      var menu = $(button.getAttribute("aria-controls"));
      closeMenus(menu);
      menu.hidden = !menu.hidden;
      button.setAttribute("aria-expanded", String(!menu.hidden));
      var first = menu.querySelector("a, button");
      if (!menu.hidden && first) first.focus();
    });
  });
  document.addEventListener("pointerdown", function (event) {
    if (!event.target.closest(".menu, [aria-controls]")) closeMenus();
  });
  window.addEventListener("blur", function () {
    closeMenus(); // 下のページを押した
  });
  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    var open = document.querySelector('[aria-expanded="true"]');
    closeMenus();
    if (open) open.focus();
  });

  var marks = [];
  /** 今のページが入っているか（☆ と ★）と、一覧。 */
  function marked() {
    var on = marks.some(function (mark) {
      return mark.page === last;
    });
    $("marks").setAttribute("data-on", on ? "1" : "");
    $("marks")
      .querySelector("path")
      .setAttribute("fill", on ? "currentColor" : "none");
    $("mark-this").textContent = on ? words.unmark : words.mark;
    var list = $("mark-list");
    list.textContent = "";
    marks.forEach(function (mark) {
      var link = document.createElement("a");
      link.href = mark.page;
      link.textContent = mark.title;
      list.append(link);
    });
    $("mark-none").hidden = marks.length > 0;
  }
  function bookmark() {
    var win = inside();
    var page = here();
    var on = marks.some(function (mark) {
      return mark.page === page;
    });
    var title = ((win && win.document.title) || page).split(/ [–|·] /)[0];
    post("bookmark", { title: title, page: page, remove: on }).then(function (state) {
      marks = state.bookmarks;
      marked();
      note(on ? words.unmarked : words.marked);
    });
  }
  $("mark-this").addEventListener("click", function () {
    closeMenus();
    bookmark();
  });

  // --- 更新と設定のボタン（homepage/hangar.py の bar） -------------------------------------
  var next;
  function tell(data) {
    if (data.lang !== root.lang) return location.reload(); // 枠の中で言語を変えた: バーもその言語で
    var update = $("update");
    update.setAttribute("data-state", data.update.state);
    $("update-name").textContent = data.update.label;
    update.title = data.update.said;
    if (data.problems) $("settings").setAttribute("data-problems", data.problems);
    else $("settings").removeAttribute("data-problems");
    $("settings").title = data.problems ? data.problems_said : words.settings + " (Ctrl+,)";
    marks = data.bookmarks;
    marked();
    clearTimeout(next);
    next = setTimeout(ask, data.update.state === "busy" ? 1000 : 60000);
  }
  function ask() {
    if (document.hidden) return; // 最小化しているウィンドウは何も聞かない。戻ったら聞く
    get("bar").then(tell, function () {
      clearTimeout(next);
      next = setTimeout(ask, 5000);
    });
  }
  document.addEventListener("visibilitychange", ask);

  // --- 見た目: 明暗（どのサイトとも同じ localStorage "theme"）をタイトルバーにも、文字の大きさ -------------
  var dark = matchMedia("(prefers-color-scheme: dark)");
  var told = null;
  function look() {
    var chosen = root.getAttribute("data-theme");
    var now = chosen ? chosen === "dark" : dark.matches;
    if (now === told) return;
    told = now;
    post("look", { dark: now }).catch(function () {});
  }
  dark.addEventListener("change", look);
  new MutationObserver(look).observe(root, { attributes: true, attributeFilter: ["data-theme"] });
  var SIZES = [0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75];
  function size() {
    var kept = 1;
    try {
      kept = Number(localStorage.getItem("hangar-zoom")) || 1;
    } catch (e) {
      // 標準のまま
    }
    return SIZES.indexOf(kept) < 0 ? 1 : kept;
  }
  function zoom() {
    frame.style.zoom = size();
  }
  function step(by) {
    var at = by ? Math.max(0, Math.min(SIZES.length - 1, SIZES.indexOf(size()) + by)) : SIZES.indexOf(1);
    try {
      localStorage.setItem("hangar-zoom", SIZES[at]);
    } catch (e) {
      // 覚えられなくても今は変える
    }
    zoom();
    note(words.zoom.replace("{n}", Math.round(SIZES[at] * 100)));
    var win = inside();
    if (win) win.dispatchEvent(new CustomEvent("hangar-zoom"));
  }
  addEventListener("storage", function (event) {
    if (event.key === "hangar-zoom") zoom();
  });
  zoom();

  // --- Ctrl+K と虫眼鏡: サイト、ブックマーク、設定、最近見たものを名前で。どのサイトの中身も（homepage/find.py） ------
  function recent() {
    try {
      var kept = JSON.parse(localStorage.getItem("recent"));
      if (!Array.isArray(kept)) return [];
      return kept.filter(function (item) {
        return item && /^\/(?!\/)/.test(item.u) && typeof item.t === "string";
      });
    } catch (e) {
      return [];
    }
  }
  /** 開いたページを覚える。公開サイトの「最近見たもの」（homepage/common/common.js）と同じ形で、同じ決まり。 */
  function record() {
    var win = inside();
    var title = win ? win.document.title.trim() : "";
    if (!title || /^\/(hangar|account|search|settings)([/?#]|$)|^\/$/.test(last)) return;
    try {
      if (localStorage.getItem("recent-off")) return;
      var list = recent().filter(function (item) {
        return item.u !== last;
      });
      list.unshift({ u: last, t: title.slice(0, 140), at: Date.now() });
      localStorage.setItem("recent", JSON.stringify(list.slice(0, 30)));
    } catch (e) {
      // 覚えられなくても、ページは使える
    }
  }
  function line(text, href, note, kind) {
    var link = document.createElement("a");
    link.href = href;
    link.append(text);
    if (note) {
      var said = document.createElement(kind === "key" ? "kbd" : "small");
      said.textContent = note;
      link.append(said);
    }
    return link;
  }
  var waiting;
  var asking;
  /** 打った言葉を、どのサイトの中からも探す。 */
  function search(asked) {
    clearTimeout(waiting);
    if (asking) asking.abort();
    $("find-list")
      .querySelectorAll(".got")
      .forEach(function (link) {
        link.remove();
      });
    if (asked.length < 2) return;
    var all = line(words.everywhere.replace("{q}", asked), "/search?q=" + encodeURIComponent(asked));
    all.className = "got";
    $("find-list").append(all);
    waiting = setTimeout(function () {
      asking = new AbortController();
      fetch("/_common/find.json?q=" + encodeURIComponent(asked), { signal: asking.signal })
        .then(function (answer) {
          if (!answer.ok) throw new Error(answer.status);
          return answer.json();
        })
        .then(function (got) {
          got.sites.forEach(function (group) {
            var name = document.querySelector('.sites a[href="' + group.mount + '/"]').textContent;
            if (group.direct) {
              var to = "/search?site=" + encodeURIComponent(group.mount) + "&q=" + encodeURIComponent(asked);
              put(line(words.openin.replace("{q}", asked).replace("{site}", name), to));
            }
            group.items.forEach(function (item) {
              put(line(item[0], item[1], item[2] ? name + " · " + item[2] : name));
            });
          });
          function put(link) {
            link.className = "got";
            all.before(link);
          }
          choose(chosen);
        })
        .catch(function () {
          // 取り消した・つながらない: 名前で探すほうはそのまま使える
        });
    }, 250);
  }
  function palette(asked) {
    var dialog = $("find");
    var input = dialog.querySelector("input");
    var list = $("find-list");
    list.textContent = "";
    var rows = [];
    document.querySelectorAll("#places a").forEach(function (link) {
      rows.push([
        link.querySelector("span").textContent,
        link.getAttribute("href"),
        link.querySelector("kbd").textContent,
      ]);
    });
    marks.forEach(function (mark) {
      rows.push(["☆ " + mark.title, mark.page, ""]);
    });
    words.parts.forEach(function (part) {
      rows.push([words.settings + " › " + part[0], "/hangar/#" + part[1], ""]);
    });
    recent()
      .slice(0, 10)
      .forEach(function (item) {
        rows.push([item.t, item.u, words.recent, "note"]);
      });
    rows.forEach(function (row) {
      var link = line(row[0], row[1], row[2], row[3] || "key");
      link.setAttribute("data-find", (row[0] + " " + row[1]).toLowerCase());
      list.append(link);
    });
    input.value = asked || "";
    if (!dialog.open) dialog.showModal();
    input.focus();
    typed();
  }
  var chosen = 0;
  function found() {
    return Array.prototype.filter.call($("find-list").children, function (link) {
      return !link.hidden;
    });
  }
  function choose(at) {
    chosen = at;
    Array.prototype.forEach.call($("find-list").children, function (link) {
      link.classList.remove("on");
    });
    var row = found()[at];
    if (row) {
      row.classList.add("on");
      row.scrollIntoView({ block: "nearest" });
    }
  }
  function typed(event) {
    var asked = $("find").querySelector("input").value.trim();
    var wanted = asked.toLowerCase();
    if (!event || !event.isComposing) search(asked);
    $("find-list")
      .querySelectorAll("[data-find]")
      .forEach(function (link) {
        link.hidden = wanted !== "" && link.getAttribute("data-find").indexOf(wanted) < 0;
      });
    $("find-none").hidden = found().length > 0;
    choose(0);
  }
  $("find").querySelector("input").addEventListener("input", typed);
  $("find").querySelector("input").addEventListener("compositionend", typed);
  $("search").addEventListener("click", function () {
    closeMenus();
    palette();
  });
  $("find").addEventListener("keydown", function (event) {
    if (event.isComposing || event.keyCode === 229) return;
    var rows = found();
    if (event.key === "Escape") {
      event.preventDefault(); // 検索の欄は 1 度目の Esc で文字を消すだけなので、ここで閉じる
      this.close();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (rows.length) choose((chosen + (event.key === "ArrowDown" ? 1 : rows.length - 1)) % rows.length);
    } else if (event.key === "Enter" && rows[chosen] && event.target.tagName === "INPUT") {
      event.preventDefault();
      rows[chosen].click();
    }
  });
  $("find").addEventListener("click", function (event) {
    if (event.target === this) this.close();
  });

  // --- キー（枠の中のページからも: shell/hangar.js） ------------------------------------------
  function key(event) {
    var ctrl = (event.ctrlKey || event.metaKey) && !event.altKey;
    var name = event.key.toLowerCase();
    var site = event.altKey && !event.ctrlKey && !event.shiftKey && "12345".indexOf(event.key);
    var links = document.querySelectorAll(".sites a");
    if (event.altKey && !event.ctrlKey && event.key === "ArrowLeft") history.back();
    else if (event.altKey && !event.ctrlKey && event.key === "ArrowRight") history.forward();
    else if (event.altKey && !event.ctrlKey && event.key === "Home") go("/");
    else if (site !== false && site >= 0 && links[site]) go(links[site].getAttribute("href"));
    else if (event.key === "F5" || (ctrl && !event.shiftKey && name === "r")) reload();
    else if (ctrl && event.key === ",") go("/hangar/");
    else if (ctrl && !event.shiftKey && name === "k") palette();
    else if (ctrl && !event.shiftKey && name === "n") another(here());
    else if (ctrl && event.shiftKey && name === "m") another("/hangar/mini", true);
    else if (ctrl && !event.shiftKey && name === "d") bookmark();
    else if (ctrl && (event.key === "+" || event.key === ";" || event.key === "=")) step(1);
    else if (ctrl && event.key === "-") step(-1);
    else if (ctrl && event.key === "0") step(0);
    else return window.hangar.more(event); // ページ内検索・印刷（shell/page.js）
    return true;
  }
  addEventListener("keydown", function (event) {
    if (!event.defaultPrevented && key(event)) event.preventDefault();
  });
  $("back").addEventListener("click", function () {
    history.back();
  });
  $("forward").addEventListener("click", function () {
    history.forward();
  });
  $("reload").addEventListener("click", reload);
  document.addEventListener("click", function (event) {
    var link = event.target.closest("a[href]");
    if (!link) return;
    event.preventDefault();
    if ($("find").open) $("find").close();
    if (event.ctrlKey || event.shiftKey) another(link.getAttribute("href"));
    else go(link.getAttribute("href"));
  });

  window.appGo = go;
  window.hangar = {
    only: ONLY,
    key: key,
    outside: outside,
    another: another,
    ask: ask,
    zoom: step,
    size: size,
    here: here,
    inside: inside,
    reload: reload,
    note: note,
    palette: palette,
    closeMenus: closeMenus,
    more: function () {
      return false;
    },
  };
  frame.src = last;
})();
