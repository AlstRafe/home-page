"""診断のまとめ（/survey, homepage/survey.py）と、全サイト共通の設問の部品（homepage/survey/）。"""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace

import homepage
from homepage import survey

FOLDER = Path(survey.__file__).with_name("survey")
PUBLIC = "sites.duckdns.org"

#: 設問のデータを確かめる: 4 言語とも埋まっている、かなが残っていない、どの型にもなりうる、ID が重ならない。
CHECK = """
const fs = require("fs");
const window = (globalThis.window = {});
globalThis.document = { documentElement: { lang: "ja" } };
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
for (const file of ["survey.js", "survey-data.js"]) (0, eval)(fs.readFileSync(process.argv[1] + "/" + file, "utf8"));
const def = window.SURVEY;
const problems = [];
const text = (t, where) => {
  if (!Array.isArray(t) || t.length !== 4 || t.some((s) => !s)) return problems.push(where + ": not 4 texts");
  if (/[ぁ-ヿ]/.test(t[1] + t[2] + t[3])) problems.push(where + ": Japanese left: " + t.slice(1));
};
text(def.title, "title");
for (const kind of ["groups", "axes", "types", "gaps", "advice"])
  for (const [n, one] of (def[kind] || []).entries())
    for (const key of ["name", "body", "text", "label", "gap"]) if (one[key]) text(one[key], `${kind}[${n}].${key}`);
const ids = (def.tasks || []).map((t) => t.id);
if (new Set(ids).size !== ids.length || ids.some((id) => ["again", "review"].includes(id))) problems.push("task ids clash");
for (const t of def.tasks || []) {
  text(t.text, t.id + ".text");
  text(t.pass, t.id + ".pass");
  if (!(t.min > 0 && t.min <= 30) || typeof t.href !== "string") problems.push(t.id + ": minutes or address");
}
for (const q of def.questions) {
  text(q.text, q.id);
  if (new Set(q.options.map((o) => o.id)).size !== q.options.length) problems.push(q.id + ": the same id twice");
  for (const o of q.options) text(o.text, `${q.id}.${o.id}`);
}
const seen = new Set();
let state = 7;
const random = (n) => (state = (state * 48271) % 2147483647) % n;
for (let n = 0; n < 2000; n++) {
  const answers = Object.fromEntries(def.questions.map((q) => [q.id, [q.options[random(q.options.length)].id]]));
  const made = window.Survey.score(def, answers);
  seen.add(made.type.name[0]);
  if (made.axes.some((a) => !(a.n >= 0 && a.n <= 100)) || made.leans.some((l) => !(Math.abs(l.n) <= 100))) problems.push("out of range");
  if (!made.next.length) problems.push("nothing to do next");
  if (def.tasks) {
    const items = window.Survey.planOf(def, made, [def.tasks[n % def.tasks.length].id]).items;
    if (items.length !== 7) problems.push("a plan of " + items.length + " days");
    if (new Set(items.map((i) => i.id)).size !== items.length) problems.push("the same task twice");
  }
}
if (seen.size !== def.types.length) problems.push("types never reached: " + [...seen]);
console.log(JSON.stringify([...new Set(problems)]));
"""


def call(portal, path, **environ):
    seen = {}

    def start_response(status, headers, exc_info=None):
        seen["status"], seen["headers"] = status, dict(headers)

    asked = {
        "REQUEST_METHOD": "GET",
        "SCRIPT_NAME": "",
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "HTTP_HOST": PUBLIC,
        "wsgi.url_scheme": "https",
        **environ,
    }
    body = b"".join(portal(asked, start_response))
    return seen["status"], seen["headers"], body.decode("utf-8")


#: 7 日間の課題: 弱い軸から組む、終えたものは出さない、今日の課題、カレンダー。
PLAN = r"""
const fs = require("fs");
const window = (globalThis.window = {});
globalThis.document = { documentElement: { lang: "ja" } };
globalThis.location = { href: "https://sites.example/survey" };
const kept = {};
globalThis.localStorage = { getItem: (k) => kept[k] ?? null, setItem: (k, v) => (kept[k] = v), removeItem: (k) => delete kept[k] };
(0, eval)(fs.readFileSync(process.argv[1] + "/survey.js", "utf8"));
const S = window.Survey;
const t = (s) => [s, s, s, s];
const task = (id, axis) => ({ id, axis, min: 5, text: t(id + ", 1; 2"), pass: t("p"), href: "/x" });
const def = {
  key: "/a", title: t("a"), groups: [{ id: "g", name: t("g"), gaps: true }], self: "/survey",
  axes: [{ id: "x", group: "g", name: t("x"), gap: t("") }, { id: "y", group: "g", name: t("y"), gap: t("") }],
  questions: [
    { id: "q", text: t("q"), options: [{ id: "r", text: t("r"), right: true, add: { x: 1 } }, { id: "w", text: t("w") }] },
    { id: "p", text: t("p"), options: [{ id: "r", text: t("r"), right: true, add: { y: 1 } }, { id: "w", text: t("w") }] },
  ],
  types: [{ axis: "x", name: t("n"), body: t("b") }], advice: [],
  tasks: ["x1", "x2", "x3", "x4"].map((i) => task(i, "x")).concat(["y1", "y2", "y3"].map((i) => task(i, "y"))),
};
const made = S.score(def, { q: ["w"], p: ["r"] });
const plan = S.planOf(def, made);
const out = { ids: plan.items.map((i) => i.id), again: S.planOf(def, made, ["x1", "x2"]).items.map((i) => i.id) };
out.now = S.score(def, { q: ["w"], p: ["r"] }, { x: { n: 100 } }).axes.find((a) => a.id === "x").now;
localStorage.setItem("survey", JSON.stringify({ "/a": { v: 1, at: 1, answers: {}, result: made, plan } }));
S.mark("/a", "x1", true);
out.today = S.todays(S.saved()["/a"]).item.id;
out.ics = S.calendar(def, plan, 0, "/a");
console.log(JSON.stringify(out));
"""


class SurveyTests(unittest.TestCase):
    def setUp(self):
        self.portal = homepage.build([], allowed_hosts=lambda host: True)

    @unittest.skipUnless(shutil.which("node"), "node がない")
    def test_the_seven_days_start_from_the_weakest_area(self):
        run = subprocess.run(["node", "-e", PLAN, str(FOLDER)], capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        out = json.loads(run.stdout)
        self.assertEqual(out["ids"], ["x1", "x2", "y1", "review", "x3", "x4", "again"])
        self.assertEqual(out["again"][:2], ["x3", "x4"])  # 終えたものより、まだのもの
        self.assertEqual(out["now"], 40)  # 設問 0 点・記録 100 点を 6:4 で
        self.assertEqual(out["today"], "x2")
        self.assertEqual(out["ics"].count("BEGIN:VEVENT"), 7)
        self.assertIn("SUMMARY:x1\\, 1\\; 2\r\n", out["ics"])
        self.assertIn("URL:https://sites.example/a/x\r\n", out["ics"])
        self.assertTrue(all(len(line.encode()) <= 75 for line in out["ics"].split("\r\n")))

    def test_the_page_and_its_files(self):
        status, headers, page = call(self.portal, "/survey")
        self.assertEqual(status, "200 OK")
        self.assertIn("script-src 'self' 'sha256-", headers["Content-Security-Policy"])
        self.assertIn('id="survey-home"', page)
        found = re.findall(r'(?:src|href)="(/survey/[^"?]+)\?v=', page)
        self.assertEqual(sorted(found), sorted(f"/{name}" for name in (*survey.SCRIPTS, survey.STYLE)))
        for address in found:
            self.assertEqual(call(self.portal, address)[0], "200 OK", address)
        # ほかのページは今までどおり、自分のスクリプトも動かさない
        self.assertNotIn("script-src 'self'", call(self.portal, "/changes")[1]["Content-Security-Policy"])

    def test_the_links_to_each_site(self):
        sites = [site for site in self.portal.sites if site.mount in survey.SURVEYS]
        shown = survey.links(sites, "en-GB", "/")
        for site in sites:
            address = site.mount + survey.SURVEYS[site.mount][0]
            self.assertIn(f'href="{address}"', shown)
        self.assertEqual(survey.entry([], "ja", "/", 1), "")
        # the siblings are not there on CI: a stand-in for the bay itself
        bay = survey.entry([SimpleNamespace(mount="/val")], "en-GB", "/", 5)
        self.assertIn('href="/val/survey"', bay)
        self.assertIn('id="survey"', bay)
        self.assertIn('data-words="{', bay)  # what floor.js needs to show today's tasks instead

    @unittest.skipUnless(shutil.which("node"), "Node.js が無い")
    def test_the_questions(self):
        done = subprocess.run(
            ["node", "-e", CHECK, str(FOLDER)], capture_output=True, text=True, encoding="utf-8", check=False
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), [])


if __name__ == "__main__":
    unittest.main()
