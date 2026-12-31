// Hangar の設定ページ（/hangar/）とミニウィンドウ（/hangar/mini）。API は homepage/hangar.py。
(function () {
  "use strict";
  var words = JSON.parse(document.getElementById("hangar-words").textContent);
  var $ = function (id) {
    return document.getElementById(id);
  };
  function say(key, values) {
    var text = words[key] || "";
    Object.keys(values || {}).forEach(function (name) {
      text = text.split("{" + name + "}").join(values[name]);
    });
    return text;
  }
  function post(what, body) {
    return fetch("/hangar/api/" + what, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    }).then(function (answer) {
      return answer.json().then(function (data) {
        if (!answer.ok) throw new Error(data.error || answer.status);
        return data;
      });
    });
  }
  function get(path) {
    return fetch(path, { cache: "no-store" }).then(function (answer) {
      if (!answer.ok) throw new Error(answer.status);
      return answer.json();
    });
  }
  function bookmarks(list, items, removable) {
    if (!list) return;
    list.textContent = "";
    if (!items.length && removable) {
      var none = document.createElement("li");
      none.className = "hint";
      none.textContent = say("none");
      list.append(none);
    }
    items.forEach(function (item) {
      var li = document.createElement("li");
      var a = document.createElement("a");
      a.href = item.page;
      a.textContent = item.title;
      li.append(a);
      if (removable) {
        var hint = document.createElement("span");
        hint.className = "hint";
        hint.textContent = item.page;
        var remove = document.createElement("button");
        remove.type = "button";
        remove.className = "more";
        remove.textContent = say("remove");
        remove.addEventListener("click", function () {
          post("bookmark", { page: item.page, remove: true }).then(fill);
        });
        li.append(hint, remove);
      }
      list.append(li);
    });
  }

  // --- ミニウィンドウ -----------------------------------------------------------
  if (document.documentElement.dataset.page === "mini") {
    var look = function () {
      if (document.hidden) return;
      get("/val/live/state")
        .then(function (data) {
          $("mini-val").textContent = data.words || (data.phase ? say("playing") : say("idle"));
        })
        .catch(function () {
          $("mini-val").textContent = "–";
        });
      get("/y2/api/health")
        .then(function (data) {
          $("mini-y2").textContent = say("converting", {
            running: data.load ? data.load.running : 0,
            waiting: data.load ? data.load.waiting : 0,
          });
        })
        .catch(function () {
          $("mini-y2").textContent = "–";
        });
    };
    look();
    setInterval(look, 15000);
    document.addEventListener("visibilitychange", look);
    get("/hangar/api/state").then(function (data) {
      bookmarks($("mini-bookmarks"), data.bookmarks.slice(0, 5), false);
    });
    document.addEventListener("click", function (event) {
      var target = event.target.closest("[data-bring], #mini-bookmarks a");
      if (!target) return;
      event.preventDefault();
      post("bring", { page: target.dataset.bring || target.getAttribute("href") });
    });
    return;
  }

  // --- 設定ページ -------------------------------------------------------------
  var bar = null;
  try {
    bar = window.parent.hangar || null;
  } catch (e) {
    // バーの外
  }

  /** アップデート: 今の版と状態の文、押せるボタンだけ（どの状態でも、確認のボタンは同じ場所に残る）。 */
  function updated(now) {
    $("version").textContent = now.version;
    $("update-said").textContent = now.said;
    $("update").setAttribute("data-state", now.failed ? "failed" : now.state);
    $("update-start").hidden = !now.button;
    $("update-start").textContent = now.button || $("update-start").textContent;
    $("update-how").hidden = !now.button && now.state !== "busy";
    $("update-force").hidden = !now.force;
    $("update-look").disabled = !now.canlook || now.state === "busy";
    $("update-page").hidden = !now.page;
    if (now.page) $("update-page").href = now.page;
    $("update-bar").hidden = now.state !== "busy";
    if (now.percent) $("update-bar").value = now.percent;
    else $("update-bar").removeAttribute("value");
    $("update-when").textContent = now.looked
      ? say("looked", { time: new Date(now.looked * 1000).toLocaleString(document.documentElement.lang) })
      : "";
    var list = document.querySelector("#update-notes ul");
    list.textContent = "";
    now.notes.forEach(function (line) {
      var li = document.createElement("li");
      li.textContent = line.text;
      list.append(li);
    });
    $("update-notes").hidden = !now.notes.length;
    clearTimeout(updated.next);
    if (now.state === "busy") updated.next = setTimeout(follow, 1000);
  }
  function follow() {
    get("/hangar/api/state").then(
      function (data) {
        updated(data.update);
      },
      function () {
        updated.next = setTimeout(follow, 2000); // 入れ替えの間、アプリは答えない
      },
    );
  }
  function doUpdate(what) {
    return post("update", { do: what }).then(function (data) {
      updated(data.update);
      if (bar) bar.ask(); // バーの「更新」も今の状態に
    });
  }
  // 自動の確認で見つかったら、開いたままのこのページにも
  setInterval(function () {
    if (!document.hidden && $("update").getAttribute("data-state") !== "busy") follow();
  }, 60000);

  // 見た目: どのサイトも読む localStorage "theme"。文字の大きさはバーが枠を拡大する
  function theme(to) {
    try {
      if (to === "auto") localStorage.removeItem("theme");
      else if (to) localStorage.setItem("theme", to);
    } catch (e) {
      // 覚えられなくても今は変える
    }
    if (to === "auto") document.documentElement.removeAttribute("data-theme");
    else if (to) document.documentElement.setAttribute("data-theme", to);
    var now = document.documentElement.getAttribute("data-theme") || "auto";
    document.querySelectorAll("[data-theme-to]").forEach(function (button) {
      button.setAttribute("aria-pressed", String(button.dataset.themeTo === now));
    });
  }
  theme();
  function zoomed() {
    var kept = 1;
    try {
      kept = Number(localStorage.getItem("hangar-zoom")) || 1;
    } catch (e) {
      // 標準
    }
    $("zoom-now").textContent = Math.round(kept * 100) + "%";
  }
  zoomed();
  addEventListener("hangar-zoom", zoomed);

  // 目次: いま読んでいる項目
  var parts = Array.prototype.slice.call(document.querySelectorAll(".wrap > section"));
  var ends = function () {
    var at = parts.filter(function (part) {
      return part.getBoundingClientRect().top < innerHeight / 3;
    });
    var now = innerHeight + scrollY >= document.documentElement.scrollHeight - 4 ? parts[parts.length - 1] : at.pop();
    document.querySelectorAll(".contents a").forEach(function (link) {
      if (link.hash === "#" + (now || parts[0]).id) link.setAttribute("aria-current", "true");
      else link.removeAttribute("aria-current");
    });
  };
  addEventListener("scroll", ends, { passive: true });
  ends();

  function fill(data) {
    updated(data.update);
    document.querySelectorAll("[data-pc]").forEach(function (box) {
      box.checked = !!(data.pc && data.pc[box.dataset.pc]);
      box.disabled = !data.pc;
    });
    document.querySelectorAll("[data-local]").forEach(function (box) {
      try {
        box.checked = localStorage.getItem(box.dataset.local) !== "off"; // VAL Tracker の app.js と同じ印
      } catch (e) {
        box.disabled = true;
      }
    });
    $("folder").disabled = !data.folder;
    var list = $("checkup-list");
    list.textContent = "";
    data.checkup.items.forEach(function (item) {
      var li = document.createElement("li");
      li.className = item.state;
      var state = document.createElement("span");
      state.className = "state";
      state.setAttribute("role", "img");
      state.setAttribute("aria-label", say(item.state));
      state.title = say(item.state);
      var name = document.createElement("b");
      name.textContent = item.name;
      var said = document.createElement("span");
      said.className = "said";
      said.textContent = item.said;
      if (item.value) {
        var value = document.createElement("span");
        value.className = "value";
        value.textContent = (item.said ? " · " : "") + item.value;
        said.append(value);
      }
      li.append(state, name, said);
      list.append(li);
    });
    if (data.checkup.at)
      $("checkup-when").textContent = new Date(data.checkup.at * 1000).toLocaleString(document.documentElement.lang);
    document.querySelectorAll("[data-pref]").forEach(function (box) {
      box.checked = !!data.prefs[box.dataset.pref];
    });
    $("autostart").disabled = !data.autostart.possible; // 消さずに薄く
    $("autostart").checked = data.autostart.on;
    if (data.startup.serving != null || data.startup.window != null)
      $("startup").textContent = say("startup", {
        serving: ((data.startup.serving || 0) / 1000).toFixed(1),
        window: ((data.startup.window || 0) / 1000).toFixed(1),
      });
    bookmarks($("bookmark-list"), data.bookmarks, true);
  }
  get("/hangar/api/state").then(fill);

  document.addEventListener("change", function (event) {
    var box = event.target;
    if (box.dataset && box.dataset.pref) {
      var body = {};
      body[box.dataset.pref] = box.checked;
      post("prefs", body).then(fill);
    } else if (box.dataset && box.dataset.pc) {
      var values = {};
      values[box.dataset.pc] = box.checked;
      post("pc", values).then(fill);
    } else if (box.dataset && box.dataset.local) {
      try {
        if (box.checked) localStorage.removeItem(box.dataset.local);
        else localStorage.setItem(box.dataset.local, "off");
      } catch (e) {
        // 覚えられない
      }
    } else if (box.id === "autostart") {
      post("autostart", { on: box.checked }).then(fill);
    } else if (box.id === "restore" && box.files && box.files[0]) {
      box.files[0].text().then(function (text) {
        var data;
        try {
          data = JSON.parse(text);
        } catch (error) {
          $("backup-note").textContent = say("notbackup");
          return;
        }
        post("restore", data)
          .then(function (done) {
            $("backup-note").textContent = done.said;
          })
          .catch(function (error) {
            $("backup-note").textContent = error.message;
          });
        box.value = "";
      });
    }
  });
  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-do], [data-theme-to], [data-zoom]");
    if (!button) return;
    if (button.dataset.themeTo) return theme(button.dataset.themeTo);
    if (button.dataset.zoom) return bar && bar.zoom(Number(button.dataset.zoom));
    var what = button.dataset.do;
    if (what === "look") {
      button.disabled = true;
      $("update-said").textContent = say("looking");
      doUpdate("look").catch(function () {
        button.disabled = false;
      });
    } else if (what === "update") doUpdate("start");
    else if (what === "force") {
      if (confirm(button.dataset.ask)) doUpdate("force");
    } else if (what === "alert") post("alert");
    else if (what === "folder") post("folder");
    if (what === "checkup") {
      button.disabled = true;
      post("checkup").then(function (data) {
        fill(data);
        button.disabled = false;
      });
    } else if (what === "copy") {
      fetch("/hangar/api/report", { cache: "no-store" })
        .then(function (answer) {
          return answer.text();
        })
        .then(function (text) {
          return navigator.clipboard.writeText(text);
        })
        .then(function () {
          $("report-note").textContent = say("copied");
        });
    } else if (what === "window" || what === "mini") {
      if (bar) bar.another(what === "mini" ? "/hangar/mini" : "/", what === "mini");
    }
  });
})();
