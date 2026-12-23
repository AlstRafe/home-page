"""診断のまとめ（/survey, homepage/survey.py）と、全サイト共通の設問の部品（homepage/survey/）。"""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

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


class SurveyTests(unittest.TestCase):
    def setUp(self):
        self.portal = homepage.build([], allowed_hosts=lambda host: True)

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
        self.assertEqual(survey.entry([], "ja", "/"), "")

    @unittest.skipUnless(shutil.which("node"), "Node.js が無い")
    def test_the_questions(self):
        done = subprocess.run(
            ["node", "-e", CHECK, str(FOLDER)], capture_output=True, text=True, encoding="utf-8", check=False
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), [])


if __name__ == "__main__":
    unittest.main()
