// Hangar の設定ページ（/hangar/）とミニウィンドウ（/hangar/mini）。API は homepage/hangar.py。
(function () {
  "use strict";
  try {
    // ダークモードのボタン（どのサイトでも同じ localStorage "theme"）で選んだもの
    var theme = localStorage.getItem("theme");
    if (theme === "light" || theme === "dark") document.documentElement.setAttribute("data-theme", theme);
  } catch (e) {
    // 選んでいないのと同じ
  }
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
  function fill(data) {
    var list = $("checkup-list");
    list.textContent = "";
    data.checkup.items.forEach(function (item) {
      var li = document.createElement("li");
      li.className = item.state;
      var state = document.createElement("span");
      state.className = "state";
      state.setAttribute("aria-label", item.state);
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
    $("autostart-row").hidden = !data.autostart.possible;
    $("autostart").checked = data.autostart.on;
    if (data.startup.serving != null || data.startup.window != null)
      $("startup").textContent = say("startup", {
        serving: ((data.startup.serving || 0) / 1000).toFixed(1),
        window: ((data.startup.window || 0) / 1000).toFixed(1),
      });
    bookmarks($("bookmark-list"), data.bookmarks, true);
    document.querySelectorAll('[data-do="window"], [data-do="mini"]').forEach(function (button) {
      button.disabled = !data.windows;
    });
  }
  get("/hangar/api/state").then(fill);

  document.addEventListener("change", function (event) {
    var box = event.target;
    if (box.dataset && box.dataset.pref) {
      var body = {};
      body[box.dataset.pref] = box.checked;
      post("prefs", body).then(fill);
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
    var button = event.target.closest("[data-do]");
    if (!button) return;
    var what = button.dataset.do;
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
      post("window", { page: what === "mini" ? "/hangar/mini" : "/", mini: what === "mini" });
    }
  });
})();
