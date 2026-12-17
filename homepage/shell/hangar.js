// Hangar（全サイトの PC アプリ）がどのサイトのページにも足すもの（homepage/desktop.py の Shell）:
// - Alt+1〜5 でサイトを移る、Alt+Home でサイト一覧
// - Ctrl+K でサイトを選ぶ（VAL Tracker のページは自分の Ctrl+K を持つので、そこでは出さない）
// - 新しい版があれば上に細い帯（VAL Tracker のページは自分の帯を出す）
// 文と一覧はアプリがこのスクリプトの data-* に入れる。
(function () {
  "use strict";
  var me = document.currentScript;
  if (!me) return;
  var sites = JSON.parse(me.getAttribute("data-sites") || "[]");
  var words = JSON.parse(me.getAttribute("data-words") || "{}");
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
    sites.forEach(function (site, n) {
      var li = document.createElement("li");
      var a = document.createElement("a");
      a.href = site.path;
      a.textContent = site.name;
      var key = document.createElement("kbd");
      key.textContent = "Alt+" + (n + 1);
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
