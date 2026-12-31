// ブラウザーなら付いてくるもののうち、Hangar（PC アプリ）のウィンドウに無いもの（WebView2 の右クリックのメニューと
// ブラウザーのキーは、アプリでは切ってある）。バー（shell/bar.js）が window.hangar で渡すものの上に足す:
// - 右クリックのメニュー: 文字のコピーと貼り付け、リンク、このページ
// - バーの「…」: リンクをコピー（ほかの人が開ける公開サイトのアドレス）、ブラウザーで開く、ページ内を探す、印刷
// - ページ内検索（Ctrl+F、F3）
(function () {
  "use strict";
  var bar = window.hangar;
  var $ = function (id) {
    return document.getElementById(id);
  };
  var words = JSON.parse($("bar-words").textContent);
  var run = {}; // 名前 -> することは 1 つずつ（メニューの data-do とキー）

  // --- このページ -------------------------------------------------------------------------
  /** 公開サイトにもあるページのアドレス。アプリの中だけのページは ""。 */
  function shared(page) {
    return bar.only.test(page) ? "" : words.site + page;
  }
  function copy(text, said) {
    navigator.clipboard.writeText(text).then(
      function () {
        bar.note(said);
      },
      function () {
        bar.note(words.nocopy);
      },
    );
  }
  run.link = function () {
    var address = shared(bar.here());
    if (address) copy(address, words.linked);
    else bar.note(words.onlyhere);
  };
  run.browser = function () {
    var address = shared(bar.here());
    if (address) bar.outside(address);
    else bar.note(words.onlyhere);
  };
  run.print = function () {
    var win = bar.inside();
    if (win) win.print();
  };
  run.window = function () {
    bar.another(bar.here());
  };
  run.back = function () {
    history.back();
  };
  run.reload = bar.reload;

  // --- 右クリックのメニュー -------------------------------------------------------------------
  var menu = $("context");
  var asked = {}; // 開いたときの相手: 欄、選んだ文字、リンク
  function editable(target) {
    var field = target.closest && target.closest("input, textarea, [contenteditable]");
    if (!field || field.disabled || field.readOnly) return null;
    if (field.tagName !== "INPUT") return field;
    return /^(text|search|url|tel|email|password|number)$/.test(field.type) ? field : null;
  }
  function picked(field, win) {
    if (!field || field.isContentEditable) return String(win.getSelection());
    try {
      return field.type === "password" ? "" : field.value.slice(field.selectionStart, field.selectionEnd);
    } catch (e) {
      return ""; // 数の欄は選んだところを教えない
    }
  }
  run.copy = function () {
    copy(asked.text, words.copied);
  };
  run.cut = function () {
    copy(asked.text, words.copied);
    asked.field.focus();
    asked.field.ownerDocument.execCommand("delete");
  };
  run.all = function () {
    asked.field.focus();
    asked.field.ownerDocument.execCommand("selectAll");
  };
  run.paste = function () {
    var field = asked.field;
    var win = field.ownerDocument.defaultView;
    var read = navigator.clipboard.readText ? navigator.clipboard.readText() : Promise.reject(new Error("read"));
    read.then(
      function (text) {
        field.focus();
        // ページが自分で受け取る欄（CoreLab のターミナル、Y2 Converter）には、Ctrl+V と同じに渡す
        var data = new win.DataTransfer();
        data.setData("text/plain", text);
        var event = new win.ClipboardEvent("paste", { bubbles: true, cancelable: true, clipboardData: data });
        if (field.dispatchEvent(event)) field.ownerDocument.execCommand("insertText", false, text);
      },
      function () {
        field.focus();
        bar.note(words.nopaste);
      },
    );
  };
  run.search = function () {
    bar.palette(asked.text.trim().slice(0, 80));
  };
  run.openlink = function () {
    if (asked.link.origin === location.origin) bar.another(asked.page);
    else bar.outside(asked.link.href);
  };
  run.copylink = function () {
    var own = asked.link.origin === location.origin;
    var address = own ? shared(asked.page) : asked.link.href;
    if (address) copy(address, words.linked);
    else bar.note(words.onlyhere);
  };
  function row(name, text, off) {
    var button = document.createElement("button");
    button.type = "button";
    button.setAttribute("role", "menuitem");
    button.setAttribute("data-do", name);
    button.textContent = text;
    button.disabled = !!off;
    return button;
  }
  bar.menu = function (event) {
    var win = event.view;
    var rows = [];
    var field = editable(event.target);
    var link = event.target.closest && event.target.closest("a[href]");
    if (link && !/^https?:$/.test(link.protocol || "")) link = null;
    asked = {
      field: field,
      text: picked(field, win),
      link: link,
      page: link && link.pathname + link.search + link.hash,
    };
    if (field) {
      rows.push(row("cut", words.cut, !asked.text), row("copy", words.copy, !asked.text));
      rows.push(row("paste", words.paste), row("all", words.all));
    } else if (asked.text.trim()) {
      rows.push(row("copy", words.copy), row("search", words.search));
    }
    if (link) {
      if (rows.length) rows.push(document.createElement("hr"));
      rows.push(row("openlink", link.origin === location.origin ? words.newwindow : words.browser));
      rows.push(row("copylink", words.copylink));
    }
    if (!field && !link) {
      if (rows.length) rows.push(document.createElement("hr"));
      rows.push(row("back", words.back, $("back").disabled), row("reload", words.reload));
      rows.push(row("link", words.link), row("lookup", words.lookup), row("print", words.print));
    }
    menu.replaceChildren.apply(menu, rows);
    bar.closeMenus();
    menu.hidden = false;
    var at = $("site").getBoundingClientRect();
    var zoom = bar.size();
    var left = at.left + event.clientX * zoom;
    var top = at.top + event.clientY * zoom;
    // 端では内側へ
    menu.style.left = Math.max(4, Math.min(left, innerWidth - menu.offsetWidth - 4)) + "px";
    menu.style.top = Math.max(4, Math.min(top, innerHeight - menu.offsetHeight - 4)) + "px";
    if (event.button !== 2) menu.querySelector("button:not(:disabled)").focus(); // キーボードのメニューキー
  };
  // 押しても、ページの選んだところと欄のカーソルはそのまま
  ["context", "page-menu"].forEach(function (id) {
    $(id).addEventListener("mousedown", function (event) {
      event.preventDefault();
    });
    $(id).addEventListener("click", function (event) {
      var button = event.target.closest("[data-do]");
      if (!button) return;
      bar.closeMenus();
      run[button.getAttribute("data-do")]();
    });
    $(id).addEventListener("keydown", function (event) {
      if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
      event.preventDefault();
      var all = Array.prototype.slice.call(this.querySelectorAll("button:not(:disabled)"));
      var step = event.key === "ArrowDown" ? 1 : all.length - 1;
      all[(all.indexOf(document.activeElement) + step) % all.length].focus();
    });
  });

  // --- ページ内検索（Ctrl+F） -----------------------------------------------------------------
  var box = $("lookup");
  var field = $("lookup-text");
  var count = $("lookup-count");
  var found = [];
  var at = 0;
  /** 見えている文字を 1 本につなぎ、どこがどの文字のものかも返す。文節の間の <wbr> で切れた言葉も当たるように、
   *  同じ段落の中はつなげ、段落の変わり目には改行を入れる。 */
  function readable(win) {
    var doc = win.document;
    var blocks = new WeakMap();
    function block(element) {
      if (!element || element === doc.body) return doc.body;
      var known = blocks.get(element);
      if (known === undefined) {
        var style = win.getComputedStyle(element);
        if (style.display === "none" || style.visibility === "hidden") known = null;
        else if (/^(inline|contents)$/.test(style.display)) known = block(element.parentElement);
        else known = block(element.parentElement) && element;
        blocks.set(element, known);
      }
      return known;
    }
    var walk = doc.createTreeWalker(doc.body, win.NodeFilter.SHOW_TEXT);
    var text = "";
    var from = [];
    var before = null;
    while (walk.nextNode()) {
      var node = walk.currentNode;
      if (!node.data || /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|TEXTAREA|OPTION)$/.test(node.parentNode.nodeName)) continue;
      var inside = block(node.parentElement);
      if (!inside) continue;
      if (inside !== before) {
        text += "\n";
        from.push(null);
        before = inside;
      }
      for (var i = 0; i < node.data.length; i++) {
        var letter = node.data[i];
        if (letter === "\u200b" || letter === "\u2060") continue; // 改行の印
        letter = letter.toLowerCase();
        text += letter.length === 1 ? letter : node.data[i];
        from.push([node, i]);
      }
    }
    return { text: text, from: from };
  }
  function paint(win) {
    if (!win || !win.CSS || !win.CSS.highlights) return;
    win.CSS.highlights.delete("hangar-found");
    win.CSS.highlights.delete("hangar-found-now");
    if (!found.length) return;
    win.CSS.highlights.set("hangar-found", Reflect.construct(win.Highlight, found));
    var now = new win.Highlight(found[at]);
    now.priority = 1;
    win.CSS.highlights.set("hangar-found-now", now);
    var place = found[at].getBoundingClientRect();
    if (place.top < 80 || place.bottom > win.innerHeight - 40 || place.left < 0 || place.right > win.innerWidth) {
      found[at].startContainer.parentElement.scrollIntoView({ block: "center", inline: "nearest" });
    }
  }
  function look(step) {
    var win = bar.inside();
    var asked = field.value.toLowerCase();
    if (step && found.length) at = (at + step + found.length) % found.length;
    else {
      found = [];
      at = 0;
      if (win && asked.trim()) {
        var page = readable(win);
        for (
          var i = page.text.indexOf(asked);
          i >= 0 && found.length < 2000;
          i = page.text.indexOf(asked, i + asked.length)
        ) {
          var first = page.from[i];
          var last = page.from[i + asked.length - 1];
          if (!first || !last) continue;
          var range = win.document.createRange();
          range.setStart(first[0], first[1]);
          range.setEnd(last[0], last[1] + 1);
          found.push(range);
        }
        // いま見えている所から
        while (at < found.length - 1 && found[at].getBoundingClientRect().bottom < 0) at++;
      }
    }
    count.textContent = asked.trim() ? (found.length ? at + 1 + " / " + found.length : words.nothing) : "";
    $("lookup-back").disabled = $("lookup-next").disabled = found.length < 2;
    paint(win);
  }
  run.lookup = function () {
    if ($("find").open) $("find").close();
    var win = bar.inside();
    var chosen = win ? String(win.getSelection()).trim() : "";
    box.hidden = false;
    if (chosen && chosen.length < 80 && chosen.indexOf("\n") < 0) field.value = chosen;
    field.focus();
    field.select();
    look(0);
  };
  function shut() {
    box.hidden = true;
    found = [];
    paint(bar.inside());
    $("site").focus();
  }
  field.addEventListener("input", function (event) {
    if (!event.isComposing) look(0);
  });
  field.addEventListener("compositionend", function () {
    look(0);
  });
  box.addEventListener("keydown", function (event) {
    if (event.isComposing || event.keyCode === 229) return;
    if (event.key === "Escape") shut();
    else if (event.key === "Enter" && event.target === field) look(event.shiftKey ? -1 : 1);
    else return;
    event.preventDefault();
  });
  $("lookup-back").addEventListener("click", function () {
    look(-1);
  });
  $("lookup-next").addEventListener("click", function () {
    look(1);
  });
  $("lookup-close").addEventListener("click", shut);
  $("site").addEventListener("load", function () {
    if (!box.hidden) look(0); // 別のページへ移っても、開いている間は同じ言葉を探す
  });

  // --- キー（shell/bar.js の key から） ---------------------------------------------------------
  bar.more = function (event) {
    var ctrl = (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey;
    var name = event.key.toLowerCase();
    if (ctrl && name === "f") run.lookup();
    else if (ctrl && name === "p") run.print();
    else if (event.key === "F3" && !box.hidden) look(event.shiftKey ? -1 : 1);
    else if (event.key === "F3") run.lookup();
    else if (event.key === "Escape" && !box.hidden) shut();
    else return false;
    return true;
  };
})();
