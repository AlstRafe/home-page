// サイト一覧の「診断」の区画: このブラウザに 7 日間の課題（survey.js が localStorage "survey" に残したもの）があれば、
// 説明の代わりに今日の分を出す。印を付ける場所は /survey と各サイトの結果のページ。
(() => {
  "use strict";
  const box = document.getElementById("tasks");
  if (!box) return;
  const words = JSON.parse(box.dataset.words || "{}");
  const lang = Math.max(0, ["ja", "ko", "en-GB", "zh-TW"].indexOf(document.documentElement.lang));
  const two = (n) => String(n).padStart(2, "0");
  const day = (at) => `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())}`;
  const today = day(new Date());

  /** その日の課題。終えていれば null。遅れているときは、残っているうちでいちばん古いもの。 */
  function due(plan) {
    if (!plan || !/^\d{4}-\d\d-\d\d$/.test(plan.start) || !Array.isArray(plan.items)) return null;
    const [y, m, d] = plan.start.split("-").map(Number);
    const open = plan.items
      .map((item, n) => ({ item, day: day(new Date(y, m - 1, d + n)) }))
      .filter((one) => one.day <= today && !(plan.done || {})[one.item.id]);
    return open.find((one) => one.day === today) || open[0] || null;
  }
  function draw() {
    let kept = {};
    try {
      kept = JSON.parse(localStorage.getItem("survey") || "{}") || {};
    } catch (_) {
      return; // 読めない（プライベートブラウズなど）: 説明のまま
    }
    const rows = Object.values(kept)
      .map((entry) => due(entry && entry.plan))
      .filter((one) => one && Array.isArray(one.item.text))
      .slice(0, 3)
      .map(({ item }) => {
        const li = document.createElement("li");
        const a = document.createElement("a");
        const min = document.createElement("small");
        const text = document.createElement("span");
        a.href = typeof item.href === "string" && /^\/(?!\/)/.test(item.href) ? item.href : "/survey";
        min.textContent = words.min.replace("{n}", item.min);
        text.textContent = item.text[lang];
        a.append(min, text);
        li.append(a);
        return li;
      });
    if (!rows.length) return;
    const head = document.createElement("p");
    const list = document.createElement("ol");
    head.className = "now-head";
    head.textContent = words.today;
    list.append(...rows);
    const now = document.createElement("div");
    now.className = "now";
    now.append(head, list);
    box.replaceChildren(now);
  }
  draw();
  addEventListener("pageshow", (e) => e.persisted && draw());
})();
