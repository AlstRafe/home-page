// どのサイトのページにも <head> で最初に読まれる小さなスクリプト（homepage/common.py が足す）:
// 設定ページ（/settings）で選んだ文字の大きさを、最初の描画の前に <html data-text-size> へ。
(function () {
  try {
    var size = localStorage.getItem("text-size");
    if (size === "s" || size === "l" || size === "xl") document.documentElement.setAttribute("data-text-size", size);
  } catch (e) {
    // 保存できないブラウザ（プライベートモードの一部）は標準の大きさのまま
  }
})();
