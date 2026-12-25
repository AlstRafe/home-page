// アカウント（/account）に入った端末だけが読み込む部品（common.js の終わりで。入っていない人のページには何も足さない）:
// 各サイトがこのブラウザに残した記録（localStorage と NewsBridge のクッキー）を、アカウントの記録と同じにする。
// - 前に合わせたときの版と、値のあらまし（ハッシュ）を "account-sync" に覚え、変わったものだけを /_account/sync へ送る。
//   合わせ方の決まりはサーバー側（homepage/accountsync.py）。届いたものはそのまま書く
// - 合わせるのは: ページを開いたとき（1 分に 1 度まで）、変えてから 30 秒以内、ページを離れるとき、戻ってきたとき
// - サーバーがログアウトさせたら（401）、記録はこの端末に残したまま、ただの端末に戻る
(function () {
  "use strict";
  var d = document;
  // homepage/accountsync.py の KEYS と同じ（tests/test_accounts.py が見比べる）
  var KEYS = [
    "recent",
    "recent-off",
    "survey",
    "newsbridge-saved-marks",
    "newsbridge-saved",
    "newsbridge-read",
    "newsbridge-read-log",
    "newsbridge-words",
    "newsbridge-alerts",
    "newsbridge-stamps",
    "newsbridge-place",
    "cookie:newsbridge-topics",
    "cookie:newsbridge-sections",
    "cookie:newsbridge-mute",
    "corelab.progress.v2",
    "corelab.custom.v1",
    "corelab.reports",
    "val.favorites",
    "val.recent",
    "val.numbers",
    "val.me",
    "val.teams",
    "val.crosshairs",
    "val.goals",
    "val.presets",
    "y2.choice",
    "y2.did",
  ];
  var ACCOUNT = "account"; // {id}: この端末が入っているアカウント
  var BASE = "account-sync"; // {鍵: [版, ハッシュ]}
  var WAS = "account-was"; // 記録を残してログアウトしたアカウントの id
  var NEWS = "/news"; // クッキーの置き場。ほかのサイトのページからは見えない
  var EVERY = 60 * 1000;
  var here = location.pathname;
  // 開いた直後に新しい記録が届いたら、それを出しているページだけ開き直す
  var SHOWN = [
    [/^\/infra(\/|$)/, /^corelab\./],
    [/^\/news\/(saved|reading)/, /^newsbridge-(saved|read|words)$/],
    [/^\/news\/?$/, /^cookie:/],
    [/^\/val\//, /^val\.(teams|crosshairs|goals|presets)$/],
    [/\/survey\/?$/, /^survey$/],
  ];

  function load(key) {
    try {
      return JSON.parse(localStorage.getItem(key) || "null");
    } catch (e) {
      return null;
    }
  }
  function keep(key, value) {
    try {
      if (value === null) localStorage.removeItem(key);
      else localStorage.setItem(key, JSON.stringify(value));
    } catch (e) {
      // 保存できない: 次に全部を合わせ直すだけ
    }
  }
  // 記録の値（無ければ null、このページからは見えなければ undefined）
  function read(key) {
    if (key.indexOf("cookie:") !== 0) {
      try {
        return localStorage.getItem(key);
      } catch (e) {
        return undefined;
      }
    }
    if (here !== NEWS && here.indexOf(NEWS + "/") !== 0) return undefined;
    var name = key.slice(7) + "=";
    var found = d.cookie.split("; ").filter(function (part) {
      return part.indexOf(name) === 0;
    })[0];
    return found ? found.slice(name.length) : null;
  }
  function write(key, value) {
    if (key.indexOf("cookie:") === 0) {
      d.cookie =
        key.slice(7) +
        "=" +
        (value === null ? "" : value) +
        "; path=" +
        NEWS +
        "; max-age=" +
        (value === null ? 0 : 31536000) +
        "; samesite=lax";
      return;
    }
    try {
      if (value === null) localStorage.removeItem(key);
      else localStorage.setItem(key, value);
    } catch (e) {
      // いっぱい: 下で読み直して気づく
    }
  }
  // 53 ビットのハッシュ（cyrb53）: 変わったかどうかを見るだけ
  function hash(text) {
    if (text === null) return null;
    var a = 0xdeadbeef;
    var b = 0x41c6ce57;
    for (var i = 0; i < text.length; i += 1) {
      var c = text.charCodeAt(i);
      a = Math.imul(a ^ c, 2654435761);
      b = Math.imul(b ^ c, 1597334677);
    }
    a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909);
    b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909);
    return 4294967296 * (2097151 & b) + (a >>> 0);
  }

  // この端末で変わったものと、知っている版
  function gather() {
    var base = load(BASE) || {};
    var found = { have: {}, put: {}, marks: {}, changed: false };
    KEYS.forEach(function (key) {
      var value = read(key);
      if (value === undefined) return;
      var known = base[key] || [0, null];
      found.have[key] = known[0];
      found.marks[key] = hash(value);
      if (found.marks[key] !== known[1]) {
        found.put[key] = [known[0], value];
        found.changed = true;
      }
    });
    return found;
  }

  var busy = null;
  function sync(leaving) {
    if (busy) return busy;
    var sent = gather();
    var body = JSON.stringify({ have: sent.have, put: sent.put });
    if (leaving && body.length > 60000) return Promise.resolve([]); // 離れるときに送れる大きさの上限。次に開いたときに
    busy = fetch("/_account/sync", {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      keepalive: !!leaving,
      headers: { "Content-Type": "application/json" },
      body: body,
    })
      .then(function (answer) {
        if (answer.status === 401) {
          leave();
          throw new Error("signed out");
        }
        if (!answer.ok) throw new Error(answer.status);
        return answer.json();
      })
      .then(function (data) {
        return apply(data, sent);
      });
    var done = function () {
      busy = null;
    };
    busy.then(done, done);
    return busy;
  }
  function apply(data, sent) {
    var base = load(BASE) || {};
    var changed = [];
    Object.keys(data.same).forEach(function (key) {
      base[key] = [data.same[key], sent.marks[key]];
    });
    data.left.forEach(function (key) {
      base[key] = [(base[key] || [0])[0], sent.marks[key]]; // 預からなかったもの: 変わるまで送り直さない
    });
    KEYS.forEach(function (key) {
      var got = data.got[key];
      // 送っている間に変わったもの、書けなかったものは、次に合わせる
      if (!got || hash(read(key)) !== sent.marks[key]) return;
      var old = read(key);
      write(key, got[1]);
      if (hash(read(key)) !== hash(got[1])) return;
      base[key] = [got[0], hash(got[1])];
      changed.push(key);
      if (key.indexOf("cookie:") !== 0)
        dispatchEvent(new StorageEvent("storage", { key: key, oldValue: old, newValue: got[1], url: location.href }));
    });
    base.at = Date.now();
    keep(BASE, base);
    return changed;
  }
  // ログアウトさせられた: 記録は残す
  function leave() {
    var account = load(ACCOUNT);
    if (account && account.id) keep(WAS, account.id);
    keep(ACCOUNT, null);
    keep(BASE, null);
  }
  function wipe() {
    KEYS.forEach(function (key) {
      write(key, null);
    });
  }
  function enter(id) {
    keep(ACCOUNT, { id: id });
    keep(BASE, null);
    keep(WAS, null);
  }

  // --- どのページでも ---------------------------------------------------------------------------
  var touched = false;
  function watch() {
    ["pointerdown", "keydown", "wheel"].forEach(function (name) {
      addEventListener(
        name,
        function () {
          touched = true;
        },
        { once: true, passive: true },
      );
    });
    var quiet = function () {
      // つながらない、入り直しが要る: この端末の記録はそのまま使える
    };
    var last = (load(BASE) || {}).at || 0;
    var changed = gather().changed;
    if (changed || Date.now() - last > EVERY)
      setTimeout(
        function () {
          sync().then(function (keys) {
            var fresh = SHOWN.some(function (pair) {
              return (
                pair[0].test(here) &&
                keys.some(function (key) {
                  return pair[1].test(key);
                })
              );
            });
            if (fresh && !touched && performance.now() < 6000 && !recently()) location.reload();
          }, quiet);
        },
        changed ? 0 : 700,
      );
    setInterval(function () {
      if (load(ACCOUNT) && d.visibilityState === "visible" && gather().changed) sync().catch(quiet);
    }, 30 * 1000);
    d.addEventListener("visibilitychange", function () {
      if (!load(ACCOUNT)) return;
      if (d.visibilityState === "hidden") {
        if (gather().changed) sync(true).catch(quiet);
      } else if (Date.now() - ((load(BASE) || {}).at || 0) > EVERY) sync().catch(quiet);
    });
  }
  function recently() {
    try {
      var at = Number(sessionStorage.getItem("account-reload")) || 0;
      sessionStorage.setItem("account-reload", String(Date.now()));
      return Date.now() - at < EVERY;
    } catch (e) {
      return true;
    }
  }

  // --- /account -------------------------------------------------------------------------------
  function page(box) {
    var id = box.getAttribute("data-id");
    var state = d.getElementById("account-state");
    var say = function (name) {
      if (state) state.textContent = box.getAttribute("data-" + name) || "";
    };
    var run = function () {
      say("busy");
      return sync().then(
        function () {
          say("done");
        },
        function () {
          say("failed");
        },
      );
    };
    if (!id) {
      if (load(ACCOUNT)) leave();
      return;
    }
    var account = load(ACCOUNT);
    var was = (account && account.id) || load(WAS);
    var other = d.getElementById("account-other");
    if (account && account.id === id) run();
    else if (was && was !== id && gather().changed) {
      // 前に別のアカウントで使っていた端末: だれの記録かわからないので、混ぜる前に聞く（コードを見せるページでは、次の /account で）
      if (!other) return;
      other.hidden = false;
      other.addEventListener("click", function (event) {
        var pick = event.target.getAttribute("data-pick");
        if (!pick) return;
        other.hidden = true;
        if (pick === "replace") wipe();
        enter(id);
        run();
      });
    } else {
      enter(id);
      run();
    }
    var again = d.getElementById("account-again");
    if (again) again.addEventListener("click", run);
    var out = d.getElementById("account-out");
    if (out)
      out.addEventListener("submit", function (event) {
        event.preventDefault();
        var clean = out.elements.wipe && out.elements.wipe.checked;
        var go = function () {
          leave();
          if (clean) {
            wipe();
            keep(WAS, null);
          }
          HTMLFormElement.prototype.submit.call(out);
        };
        // 送り終えてから。つながらなければ 4 秒で
        Promise.race([
          load(ACCOUNT) ? sync().catch(function () {}) : Promise.resolve(),
          new Promise(function (done) {
            setTimeout(done, 4000);
          }),
        ]).then(go);
      });
  }

  var box = d.getElementById("common-account");
  if (box) page(box);
  if (load(ACCOUNT) && !box) watch();
})();
