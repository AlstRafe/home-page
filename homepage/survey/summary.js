// 診断のまとめ（/survey、homepage/survey.py）: このブラウザに残っている各サイトの結果（localStorage "survey"）を並べ、
// サイトをまたいだ傾向・補うとよいところ・次にすることを出す。結果は文を 4 言語とも持っているので、各サイトの設問は知らなくてよい。
(() => {
  "use strict";
  const Survey = window.Survey;
  const total = document.getElementById("survey-total");
  const list = document.getElementById("survey-list");
  const after = document.getElementById("survey-after");
  const own = document.getElementById("survey-home");
  if (!Survey || !total || !list || !after || !own) return;
  const { make, pick, saved, remove, LEANS } = Survey;
  const lang = Survey.langNow();

  // [日本語, 한국어, English, 繁體中文]
  const WORDS = {
    all: ["全体の傾向", "전체 경향", "Across every site", "整體傾向"],
    from: ["{names} の答えから", "{names}의 답에서", "From {names}", "根據 {names} 的回答"],
    home: ["ふだんの使い方", "평소 사용 방식", "How you spend your time", "平常的使用方式"],
    strong: [
      "答えを合わせると、はっきり出ているのは「{ends}」です。",
      "여러 사이트의 답을 합치면 ‘{ends}’ 쪽이 뚜렷합니다.",
      "Put together, your answers point clearly to: {ends}.",
      "綜合各網站的回答，最明顯的是「{ends}」。",
    ],
    even: [
      "どちらかに大きく寄った傾向はありません。場面に合わせて変えています。",
      "한쪽으로 크게 치우친 경향은 없습니다. 상황에 맞춰 바꾸고 있습니다.",
      "Nothing leans far to one side: you change with the situation.",
      "沒有明顯偏向哪一邊，會依情況調整。",
    ],
    differ: [
      "{a} では「{x}」、{b} では「{y}」と、場面で変わります。",
      "{a}에서는 ‘{x}’, {b}에서는 ‘{y}’로 상황에 따라 달라집니다.",
      "It changes with the setting: {x} on {a}, {y} on {b}.",
      "會依場合改變：在 {a} 是「{x}」，在 {b} 則是「{y}」。",
    ],
    each: ["サイトごとの違い", "사이트별 차이", "Where the sites differ", "各網站的差異"],
    order: [
      "サイトによる差が大きい順です。棒が長いほど、その側に寄っています。",
      "사이트별 차이가 큰 순서입니다. 막대가 길수록 그쪽으로 치우친 것입니다.",
      "Biggest differences between sites first. The longer the bar, the stronger the lean.",
      "依網站間的差異由大到小排列。橫條越長，表示越偏向那一邊。",
    ],
    whole: ["全体", "전체", "Overall", "整體"],
    middle: ["どちらとも言えない", "어느 쪽도 아님", "In between", "介於兩者之間"],
    gaps: ["補うとよいところ", "보완하면 좋은 점", "Worth working on", "可以加強的地方"],
    next: ["次にすること", "다음에 할 일", "What to do next", "接下來可以做的事"],
    more: [
      "あと {n} つのサイトで答えると、サイトをまたいだ傾向がはっきりします。",
      "{n}개 사이트에서 더 답하면 사이트를 아우르는 경향이 뚜렷해집니다.",
      "Answer on {n} more to sharpen the picture across sites.",
      "再回答 {n} 個網站的題目，跨網站的傾向會更清楚。",
    ],
    see: ["結果をくわしく見る", "결과 자세히 보기", "See the full result", "查看完整結果"],
    copy: ["まとめをコピー", "요약 복사", "Copy the summary", "複製總結"],
    copied: ["コピーしました", "복사했습니다", "Copied", "已複製"],
    clear: ["すべての結果を消す", "모든 결과 지우기", "Delete every result", "刪除所有結果"],
    sure: [
      "全サイトの診断の結果を、このブラウザから消します。元には戻せません。",
      "모든 사이트의 진단 결과를 이 브라우저에서 지웁니다. 되돌릴 수 없습니다.",
      "This deletes the results of every site from this browser. It can't be undone.",
      "將從這個瀏覽器刪除所有網站的診斷結果，無法復原。",
    ],
    at: ["{day} に回答", "{day}에 답함", "Answered on {day}", "{day} 作答"],
  };
  const w = (key, values) =>
    pick(WORDS[key], lang).replace(/\{(\w+)\}/g, (all, k) => (values && k in values ? values[k] : all));
  const join = (names) => names.join(["・", "·", ", ", "、"][lang]);

  // サイトの並びと名前はサーバーが書いた一覧から。入口の中身は、結果に替えるときのために取っておく
  const rows = [...list.querySelectorAll("li[data-site]")].map((li) => ({
    li,
    site: li.dataset.site,
    name: li.dataset.name,
    href: li.querySelector("a").getAttribute("href"),
    before: [...li.childNodes],
  }));

  /** 各サイトの行: 結果があれば型と、いちばん高かったもの。無ければ診断への入口。 */
  function drawRows(results) {
    for (const row of rows) {
      const entry = results[row.site];
      row.li.classList.toggle("done", Boolean(entry));
      if (!entry) {
        row.li.replaceChildren(...row.before);
        continue;
      }
      const day = new Date(entry.at).toLocaleDateString(Survey.LANGS[lang], {
        year: "numeric",
        month: "long",
        day: "numeric",
      });
      const link = make("a", "", w("see"));
      link.href = row.href;
      const more = make("p");
      more.append(link);
      row.li.replaceChildren(
        make("p", "who", `${row.name} · ${w("at", { day })}`),
        make("h3", "", pick(entry.result.type.name, lang)),
        make("p", "", pick(entry.result.type.body, lang)),
        tops(entry.result),
        more,
      );
    }
  }

  /** グループ（ジャンル、分野ごとの正解数など）ごとに、いちばん高かったもの。 */
  function tops(result) {
    const el = make("dl", "survey-tops");
    for (const g of result.groups || []) {
      const axis = result.axes.find((a) => a.group === g.id && a.n > 0); // 高い順に並んでいる
      if (!axis) continue;
      const value = make("dd", "", pick(axis.name, lang));
      if (g.marks) value.append(make("span", "", ` ${axis.got} / ${axis.of}`));
      el.append(make("dt", "", pick(g.name, lang)), value);
    }
    return el;
  }

  /** サイトをまたいだ傾向: {id, n（平均）, from: [{site, name, n}]}。 */
  function leansOf(answered) {
    return Object.keys(LEANS)
      .map((id) => {
        const from = answered.flatMap(({ site, name, result }) =>
          (result.leans || []).filter((l) => l.id === id && Number.isFinite(l.n)).map((l) => ({ site, name, n: l.n })),
        );
        return { id, from, n: from.length ? Math.round(from.reduce((sum, f) => sum + f.n, 0) / from.length) : 0 };
      })
      .filter((lean) => lean.from.length);
  }
  const end = (id, n) => pick(LEANS[id][n < 0 ? 0 : 1], lang);
  const spread = ({ from }) => Math.max(...from.map((f) => f.n)) - Math.min(...from.map((f) => f.n));

  /** 1 つの傾向を、全体と各サイトで 1 本ずつ、同じ目盛りに並べる。棒は中央からどちらかの端へ伸びる。 */
  function compare({ id, n, from }) {
    const el = make("div", "survey-lean");
    const ends = make("p", "ends");
    ends.append(...LEANS[id].map((side) => make("span", "", pick(side, lang))));
    const list = make("ul");
    for (const [name, value, kind] of [[w("whole"), n, "whole"], ...from.map((f) => [f.name, f.n, ""])]) {
      const li = make("li", kind);
      const track = make("span", value < 0 ? "track left" : "track");
      track.style.setProperty("--long", `${Math.min(100, Math.abs(value)) / 2}%`);
      track.setAttribute("role", "img");
      track.setAttribute("aria-label", Math.abs(value) < 15 ? w("middle") : `${end(id, value)} ${Math.abs(value)}`);
      const number = make("span", "n", String(Math.abs(value)));
      number.setAttribute("aria-hidden", "true");
      li.append(make("span", "who", String(name)), track, number);
      list.append(li);
    }
    el.append(ends, list);
    return el;
  }

  function drawTotal(results) {
    const known = [{ site: "/", name: w("home"), href: "" }, ...rows];
    const answered = known.filter((k) => results[k.site]).map((k) => ({ ...k, result: results[k.site].result }));
    total.replaceChildren();
    after.replaceChildren();
    total.hidden = after.hidden = !answered.length;
    if (!answered.length) return;
    const lines = []; // コピー用の文
    const part = (place, title, ...nodes) => {
      const section = make("section", "notes-day survey-part");
      const body = make("div", "sv");
      body.append(...nodes);
      section.append(make("h2", "", title), body);
      place.append(section);
      return body;
    };

    const leans = leansOf(answered);
    const says = [];
    const clear = leans
      .filter((l) => Math.abs(l.n) >= 25 && l.from.length > 1)
      .sort((a, b) => Math.abs(b.n) - Math.abs(a.n));
    if (answered.length > 1)
      says.push(clear.length ? w("strong", { ends: join(clear.slice(0, 2).map((l) => end(l.id, l.n))) }) : w("even"));
    // 場面による違い: サイトどうしで、離れているものから 2 つ
    const apart = leans
      .map((lean) => {
        const sites = lean.from.filter((f) => f.site !== "/").sort((a, b) => a.n - b.n);
        return { id: lean.id, low: sites[0], high: sites[sites.length - 1] };
      })
      .filter(({ low, high }) => low && low.n <= -30 && high.n >= 30)
      .sort((a, b) => b.high.n - b.low.n - (a.high.n - a.low.n));
    for (const { id, low, high } of apart.slice(0, 2))
      says.push(w("differ", { a: low.name, x: end(id, low.n), b: high.name, y: end(id, high.n) }));
    const left = rows.filter((row) => !results[row.site]).length;
    if (left) says.push(w("more", { n: left }));
    const all = part(total, w("all"), ...says.slice(0, 4).map((text) => make("p", "sv-body", text)));
    if (answered.length < 2) all.append(...leans.map((l) => Survey.leanRow(l.id, l.n, lang)));
    all.append(make("p", "sv-hint", w("from", { names: join(answered.map((a) => a.name)) })));
    if (answered.length > 1 && leans.length) {
      const grid = make("div", "survey-leans");
      grid.append(...[...leans].sort((a, b) => spread(b) - spread(a)).map(compare));
      part(total, w("each"), make("p", "sv-hint", w("order")), grid);
    }
    const side = (id, n) => (Math.abs(n) < 15 ? w("middle") : `${end(id, n)} ${Math.abs(n)}`);
    lines.push(
      w("all"),
      ...says,
      ...leans.map((l) => {
        const each = l.from.length > 1 ? ` (${l.from.map((f) => `${f.name}: ${side(l.id, f.n)}`).join(", ")})` : "";
        return `- ${LEANS[l.id].map((name) => pick(name, lang)).join(" / ")}: ${side(l.id, l.n)}${each}`;
      }),
    );

    lines.push("", ...answered.map((a) => `- ${a.name}: ${pick(a.result.type.name, lang)}`));

    // 補うところ・次にすること: サイトごとに順番に 1 つずつ取って並べる（1 つのサイトで埋まらないように）
    const turn = (key, most) => {
      const out = [];
      for (let n = 0; out.length < most && n < 4; n++)
        for (const { name, result } of answered)
          if ((result[key] || [])[n] && out.length < most) out.push({ ...result[key][n], from: name });
      return out;
    };
    const gaps = turn("gaps", 6);
    if (gaps.length) {
      const items = gaps.map((g) => ({ ...g, name: named(g) }));
      part(after, w("gaps"), Survey.links(items, lang, ""));
      lines.push("", w("gaps"), ...gaps.map((g) => `- ${named(g)}: ${pick(g.text, lang)}`));
    }
    const next = turn("next", 5);
    if (next.length) {
      part(
        after,
        w("next"),
        Survey.links(
          next.map(({ text, label, href }) => ({ text, label, href })),
          lang,
          "",
        ),
      );
      lines.push("", w("next"), ...next.map((n) => `- ${pick(n.text, lang)}`));
    }

    const foot = make("p", "sv-go");
    const said = make("span", "sv-hint");
    said.setAttribute("role", "status");
    const button = (name, text, act) => {
      const el = make("button", name, text);
      el.type = "button";
      el.addEventListener("click", act);
      return el;
    };
    foot.append(
      button("sv-quiet", w("copy"), () =>
        navigator.clipboard.writeText(lines.join("\n")).then(
          () => said.replaceChildren(w("copied")),
          () => {},
        ),
      ),
      button("sv-quiet", w("clear"), () => {
        if (!confirm(w("sure"))) return;
        Object.keys(saved()).forEach(remove);
        ownPart();
        draw();
      }),
      said,
    );
    (after.lastElementChild || total.lastElementChild).querySelector(".sv").append(foot);
  }
  /** 「CoreLab: Kubernetes」のように、どのサイトの話かを添えた名前。 */
  function named(g) {
    return `${g.from}: ${pick(g.name, lang)}`;
  }

  function draw() {
    const results = saved();
    drawRows(results);
    drawTotal(results);
  }
  function ownPart() {
    Survey.mount(own, window.SURVEY, { base: "", home: "", onChange: draw });
  }
  ownPart();
  draw();
  // 別のタブで答えたとき、戻ってきたとき（bfcache）
  addEventListener("storage", (e) => (e.key === "survey" || e.key === null) && draw());
  addEventListener("pageshow", (e) => e.persisted && draw());
})();
