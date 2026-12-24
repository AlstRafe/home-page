"""Where Japanese and Chinese lines may break (homepage.phrases). Run: python -m unittest discover -s tests"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from homepage.phrases import mark


class PhrasesTest(unittest.TestCase):
    def test_japanese_breaks_between_phrases_only(self):
        self.assertEqual(mark("障害対応を練習。", "ja"), "障害対応を<wbr>練習。")
        self.assertEqual(
            mark("アドレスが変わったか、なくなった可能性があります。", "ja"),
            "アドレスが<wbr>変わったか、<wbr>なくなった<wbr>可能性が<wbr>あります。",
        )

    def test_chinese_keeps_one_character_words_with_their_neighbours(self):
        self.assertEqual(mark("在瀏覽器裡練習排除故障。", "zh-TW"), "在瀏覽器裡<wbr>練習排除故障。")
        self.assertEqual(mark("挑一個感興趣的打開看看吧。", "zh-TW"), "挑一個<wbr>感興趣的<wbr>打開<wbr>看看吧。")
        self.assertIn("<wbr>與各特務、", mark("近期對戰與各特務、各地圖的戰績。", "zh-TW"))
        self.assertIn("<wbr>並列閱讀。", mark("原文與譯文並列閱讀。", "zh-TW"))
        marked = mark("每小時收集 BBC、中央社、韓聯社與 InfoQ、iThome 的報導", "zh-TW")
        for word in ("每小時", "中央社", "韓聯社", "InfoQ", "iThome"):
            self.assertIn(word, marked)
        for chunk in marked.split("<wbr>"):
            self.assertGreater(len(chunk.strip()), 1, marked)

    def test_latin_words_and_spaces_get_no_extra_break(self):
        self.assertEqual(mark("Kubernetes と Docker を学ぶ", "ja"), "Kubernetes\u00a0と Docker\u00a0を<wbr>学ぶ")
        self.assertEqual(mark("InfoQ iThome BBC Yonhap", "zh-TW"), "InfoQ iThome BBC Yonhap")

    def test_a_short_name_and_the_word_after_it_stay_on_one_line(self):
        self.assertEqual(
            mark("成績を、Riot ID を入れるだけで。", "ja"), "成績を、<wbr>Riot\u00a0ID\u00a0を<wbr>入れるだけで。"
        )
        self.assertEqual(mark("Riot ID만 입력하면", "ko"), "Riot\u00a0ID만 입력하면")
        self.assertEqual(mark("another site’s search, its pages", "en-GB"), "another site’s search, its pages")
        self.assertIn("iThome\u00a0的", mark("韓聯社與 InfoQ、iThome 的報導", "zh-TW"))
        self.assertEqual(
            mark("One Riot ID. Lifetime stats.", "en-GB"), "One Riot ID. Lifetime stats."
        )  # English: as it is
        self.assertIn("Google Cloud Platform", mark("Google Cloud Platform の障害", "ja"))  # three words: not a name

    def test_the_text_decides_the_model(self):
        # a Japanese news title on the English page, Chinese on the Korean one, kanji alone on the Japanese one
        self.assertEqual(
            mark("Kubernetes 新版、スケジューラを改良", "en-GB"), "Kubernetes\u00a0新版、<wbr>スケジューラを改良"
        )
        self.assertEqual(mark("中央社報導颱風接近台灣", "ko"), "中央社<wbr>報導<wbr>颱風接近<wbr>台灣")
        self.assertEqual(mark("翻訳して読み比べる", "zh-TW"), "翻訳して<wbr>読み比べる")

    def test_kanji_words_numbers_and_particles_stay_whole(self):
        # not 架|空
        self.assertEqual(mark("インストール不要・架空データ", "ja"), "インストール<wbr>不要・<wbr>架空データ")
        self.assertEqual(mark("要新增網站，請在這裡", "zh-TW").split("<wbr>")[0], "要新增網站，")  # not 網|站
        self.assertIn("（資格\u00a060\u00a0試験）", mark("分野別の学習問題（資格 60 試験）", "ja"))
        self.assertIn("約\u00a01\u00a0分", mark("master に push して約 1 分", "ja"))
        self.assertIn("（Kubernetes）\u2060を", mark("復旧せよ（Kubernetes）を見る", "ja"))
        self.assertIn("[[site]]\u2060를", mark("sites.toml에 [[site]]를 하나", "ko"))

    def test_a_long_name_breaks_at_its_space(self):
        """長い名前だけ、押さえた空白を 1 つ開ける（カードの幅より長いとはみ出した）。短い組は押さえたまま。"""
        self.assertEqual(mark("コンペティティブ 10 試合", "ja"), "コンペティティブ 10\u00a0試合")
        self.assertEqual(mark("資格 60 試験", "ja"), "資格\u00a060\u00a0試験")

    def test_a_number_keeps_its_unit(self):
        self.assertIn("6件が", mark("韓国電力の情報流出、軍事機密文書6件が流出", "ja"))
        self.assertIn("6か月延長、", mark("米中貿易休戦を6か月延長、ベッセント氏が発表", "ja"))
        self.assertIn("33萬人", mark("俄軍猛轟烏克蘭 射近30枚彈道飛彈致逾33萬人斷電", "zh-TW"))
        self.assertIn("同一個", mark("統一了同一個用語在不同地方的譯法", "zh-TW"))
        # ... and a line may break at the space before one where a phrase ends
        self.assertEqual(
            mark("読み込むファイルを 66 個から 10 個に", "ja"), "読み込む<wbr>ファイルを 66\u00a0個から 10\u00a0個に"
        )

    def test_words_the_models_cut_stay_whole(self):
        for text, word in (
            ("大会・お気に入りチームの予定", "お気に入り"),
            ("モードの切り替えボタンを付けました", "切り替え"),
            ("数字が食い違うニュースを並べます", "食い違う"),
            ("もしかしてとして先に出します", "もしか"),
        ):
            self.assertIn(word, mark(text, "ja"))
        for text, word in (
            ("伺服器重新啟動後的第一次要等", "重新啟動"),
            ("新增排行榜、商店、版本資訊", "排行榜"),
            ("用 11 題了解交火與走位的傾向", "了解"),
        ):
            self.assertIn(word, mark(text, "zh-TW"))

    def test_a_long_phrase_may_break_at_a_likely_place(self):
        # in a narrow column it would break anywhere: 「9440億ウ / ォン」
        self.assertEqual(mark("ゴールドマン・サックス傘下へ", "ja"), "ゴールドマン・<wbr>サックス傘下へ")
        self.assertIn("できるように<wbr>しました。", mark("範囲を決めて変換できるようにしました。", "ja"))
        for piece in mark("川普面對晶片出口管制法案陷兩難", "zh-TW").split("<wbr>"):
            self.assertLessEqual(len(piece), 10)

    def test_no_word_of_the_news_headlines_is_cut(self):
        """サイト一覧に出るニュースの見出し: 長い名前、かっこの中の名前、人の名前、空白のとなりの 1 文字。"""
        for text, lang, whole in (
            ("KAI、FA-50・多目的無人機複合飛行試験に成功", "ja", ("多目的無人機<wbr>複合飛行試験に",)),
            (
                "カン・デヒョンの再任、イ・スンミョンの起用…「選択と集中」の手綱",
                "ja",
                ("カン・デヒョン", "「選択と集中」"),
            ),
            ("今年の最大級の科学発見7選――そして独占公開", "ja", ("――",)),
            ("航空公司擬斥資67億美元增購波音客機", "zh-TW", ("67億美元",)),
            ("使用先進半導體的人工智慧晶片出口", "zh-TW", ("半導體", "人工智慧")),
            ("歐洲對美國《Match法案》通過作出反應……ASML", "zh-TW", ("《Match法案》", "反應……<wbr>")),
            ("日本新年度預算將創高　新發行39.5兆日圓公債", "zh-TW", ("　新發行",)),
            ("修正在平板寬度的螢幕或放大文字時的問題", "zh-TW", ("修正<wbr>在平板",)),
        ):
            for part in whole:
                self.assertIn(part, mark(text, lang))

    def test_no_line_ends_with_an_opening_bracket(self):
        marked = mark("選ぶだけで切り替わります（「表示」を押さなくてよくなりました）。", "ja")
        self.assertNotIn("（<wbr>", marked)
        self.assertNotIn("<wbr>）", marked)

    def test_the_text_is_escaped(self):
        marked = mark("<b>タグ</b>&を含むテキストです", "ja")
        self.assertNotIn("<b>", marked)
        self.assertTrue(marked.replace("<wbr>", "").startswith("&lt;b&gt;タグ&lt;/b&gt;&amp;"))

    def test_other_languages_and_short_words_stay_as_they_are(self):
        self.assertEqual(mark("인프라 운영 트레이닝 게임", "ko"), "인프라 운영 트레이닝 게임")
        self.assertEqual(mark("Practise <incident> response", "en-GB"), "Practise &lt;incident&gt; response")
        self.assertEqual(mark("毎時更新", "ja"), "毎時更新")
        self.assertEqual(mark("", "ja"), "")


if __name__ == "__main__":
    unittest.main()
