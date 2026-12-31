// Hangar（PC アプリ）が、どのサイトのページにも足すもの（homepage/desktop.py の Shell）。ページはウィンドウの上のバー
// （shell/bar.js）の下の枠の中に出る。ここは、枠の中で起きたことをバーに渡す:
// - キー（戻る・進む・再読み込み、Alt+1〜5、Ctrl+K など）。ページが自分で使うキー（CoreLab のターミナル、
//   VAL Tracker の Ctrl+K）はページのもの
// - ほかのサイトへのリンクは、いつものブラウザーで。枠の中や、ウィンドウごと移ると戻れない
// - 新しいタブで開くはずのアプリの中のページは、このウィンドウで
// - Ctrl・Shift・中ボタンのクリックは新しいウィンドウで
(function () {
  "use strict";
  var me = document.currentScript;
  var site = me && me.getAttribute("data-site"); // 公開サイト（https://…）: そこへのリンクは、アプリの同じページへ
  var bar = null;
  try {
    bar = window.parent !== window && window.parent.hangar ? window.parent.hangar : null;
  } catch (e) {
    // 枠がアプリのものでない
  }
  // バーの無いウィンドウに直接出た（ブラウザーの控えから出たページなど）: バーの中で開き直す
  if (!bar && window.parent === window && me && !document.documentElement.hasAttribute("data-bare")) {
    location.replace("/hangar/frame?page=" + encodeURIComponent(location.pathname + location.search + location.hash));
    return;
  }
  if (!bar) return;

  window.addEventListener("keydown", function (event) {
    if (event.defaultPrevented || event.isComposing) return;
    if (bar.key(event)) event.preventDefault();
  });

  function clicked(event) {
    var link = event.target.closest && event.target.closest("a[href]");
    if (!link || link.hasAttribute("download") || !/^https?:$/.test(link.protocol || "")) return;
    var page = link.pathname + link.search + link.hash;
    if (
      link.origin === site &&
      /^\/((val|y2|infra|news)(\/|$)|(account|changes|survey|status)?$)/.test(link.pathname)
    ) {
      link.href = page;
    } else if (link.origin !== location.origin) {
      event.preventDefault();
      event.stopPropagation();
      bar.outside(link.href);
      return;
    }
    if (link.target === "_blank") link.removeAttribute("target");
    if (event.type === "auxclick" ? event.button === 1 : event.ctrlKey || event.shiftKey) {
      event.preventDefault();
      bar.another(page);
    }
  }
  document.addEventListener("click", clicked, true);
  document.addEventListener("auxclick", clicked, true);
})();
