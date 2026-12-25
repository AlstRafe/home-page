// どのサイトのページにも <head> で最初に読まれる小さなスクリプト（homepage/common.py が足す）。最初の描画の前に:
// - 設定ページ（/settings）で選んだ文字の大きさを <html data-text-size> へ。
// - Firefox だけ: flex と grid の中の <wbr> で切れた文を 1 つにまとめる。
// - キーボードで進んだ先を、全部見える所に置く（ブラウザごとの足りないところ）。
(function () {
  try {
    var size = localStorage.getItem("text-size");
    if (size !== "s" && size !== "l" && size !== "xl") return;
    var root = document.documentElement;
    root.setAttribute("data-text-size", size);
    // 文字の大きさはページ全体の拡大（common.css の zoom）。100vh と 100vw は、Chrome と Firefox ではその分だけ窓より
    // 長くなり、Safari ではならない。何倍になるかを測って --view-zoom に: 窓に合わせる所は calc(100vh / var(--view-zoom, 1))
    var zoom = parseFloat(getComputedStyle(root).zoom) || 1;
    var tall = [1, 1 / zoom].map(function (own) {
      var ruler = document.createElement("i");
      ruler.style.cssText = "position:fixed;height:100vh;zoom:" + own;
      root.appendChild(ruler);
      var height = ruler.getBoundingClientRect().height;
      ruler.remove();
      return height;
    });
    if (tall[1]) root.style.setProperty("--view-zoom", (tall[0] / tall[1]).toFixed(3));
  } catch (e) {
    // 保存できないブラウザ（プライベートモードの一部）は標準の大きさのまま
  }
})();

// 行を折れる所の印 <wbr>（homepage/phrases）が flex や grid の直下にあると、Firefox は印の前後を別々の項目にする
// （Chrome と Safari は 1 つの文のまま）。「手元の　ファイルを　変換」と離れたり、1 語ずつ縦に並んだりするので、
// ひと続きの文を <text-run> に入れて 1 つの項目にする。ページを読み込みながら、スクリプトが後から足したものにも。
(function () {
  if (navigator.userAgent.indexOf("Firefox/") < 0) return;
  var RUN = "TEXT-RUN";

  function join(box) {
    if (!/flex|grid|none/.test(getComputedStyle(box).display)) return;
    var pieces = [];
    var close = function () {
      if (pieces.length > 1 && pieces.some((node) => node.nodeType !== 3)) {
        var run =
          pieces[0].nodeName === RUN ? pieces.shift() : box.insertBefore(document.createElement(RUN), pieces[0]);
        pieces.forEach(function (node) {
          if (node.nodeName !== RUN) return run.append(node);
          run.append(...node.childNodes);
          node.remove();
        });
      }
      pieces = [];
    };
    Array.from(box.childNodes).forEach(function (node) {
      if (node.nodeType === 3 || node.nodeName === "WBR" || node.nodeName === RUN) pieces.push(node);
      else if (node.nodeType === 1) close();
    });
    close();
  }

  function joinAll(boxes) {
    boxes.forEach(function (box) {
      if (box && box.nodeName !== RUN && box.isConnected) join(box);
    });
  }

  new MutationObserver(function (records) {
    var boxes = new Set();
    records.forEach(function (record) {
      record.addedNodes.forEach(function (node) {
        if (node.nodeType === 1) node.querySelectorAll("wbr").forEach((mark) => boxes.add(mark.parentNode));
        var before = node.previousSibling; // 読み込みの途中でまとめた文の続き
        if (node.nodeName === "WBR" || (before && before.nodeName === RUN)) boxes.add(node.parentNode);
      });
    });
    joinAll(boxes);
  }).observe(document, { childList: true, subtree: true });

  // 画面の幅が変わって、はじめて flex や grid になる所
  var wait;
  addEventListener("resize", function () {
    clearTimeout(wait);
    wait = setTimeout(() => joinAll(new Set(Array.from(document.querySelectorAll("wbr"), (m) => m.parentNode))), 150);
  });
})();

// キーボードで進んだ先。ブラウザに任せると困ることが 2 つある
// 1. 進んだ先が少しでも見えていれば動かさない（横に動く列はどのブラウザも、ページの上下は Firefox）。端や、画面に
//    残る帯（ヘッダー、下のタブ）で切れたまま読めない
// 2. 残る帯の中へ進むと、帯の高さを空けよう（各サイトの scroll-padding）として、ページが半画面ずつ動く（Chrome）
// ブラウザが自分で動かしたあとに、全体が見える所まで動かし、帯の中ならページは元の所へ戻す。画面の半分より高いもの
// （本文など）と、キーを押したからではなくスクリプトが動かした先には触らない。
(function () {
  var byKey = false;
  var before = 0;
  function noKey() {
    byKey = false;
  }
  document.addEventListener(
    "keydown",
    function (event) {
      byKey = /^(Tab|Arrow)/.test(event.key);
      before = window.scrollY;
    },
    true,
  );
  document.addEventListener("keyup", noKey, true);
  document.addEventListener("pointerdown", noKey, true);
  window.addEventListener("blur", noKey);
  document.addEventListener("focusin", function (event) {
    var el = event.target;
    var box = byKey && el.getBoundingClientRect ? el.getBoundingClientRect() : null;
    noKey();
    if (!box || box.height > innerHeight / 2) return;
    var bar = el;
    while (bar && !/fixed|sticky/.test(getComputedStyle(bar).position)) bar = bar.parentElement;
    var stays = bar && box.top >= 0 && box.bottom <= innerHeight;
    requestAnimationFrame(function () {
      if (document.activeElement !== el) return;
      el.scrollIntoView({ block: "nearest", inline: "nearest" });
      if (stays) window.scrollTo({ top: before, behavior: "instant" });
      // 帯の、画面の外へ出ている段（NewsBridge のヘッダーの上の段）は、ページの一番上でだけ見える
      else if (bar && el.getBoundingClientRect().top < 0) window.scrollTo({ top: 0, behavior: "instant" });
    });
  });
})();
