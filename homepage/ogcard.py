"""ページごとの共有カード（og:image、1200×630 の PNG）を、そのページの題名から作る。

リンクを LINE・X・Discord などに貼ると、サイトのトップと同じ絵ではなく、そのページ（記事・プレイヤー・ミッション…）の
題名が大きく入った絵が出る。地と印はそのサイトの顔（FACES）。common.Layer がページの og:image をここのアドレスに
書き換え、アドレスには題名と署名（instance/common.key の HMAC）が入る: 署名のない文字は描かない（よその人が好きな
文字を描かせられない）。

作った絵は instance/og/ に取っておき（新しい 400 枚まで）、2 度目からはそれを返す。絵を描くのは Pillow と
CJK のフォント（VM: fonts-noto-cjk、deploy/setup.sh）。どちらかが無ければ書き換えない（各サイトの og.png のまま）。
"""

from __future__ import annotations

import hashlib
import hmac
import html
import io
import os
import re
import secrets
import threading
from pathlib import Path

from homepage import HOME, web

FOLDER = HOME / "instance"
KEY = FOLDER / "common.key"
CACHE = FOLDER / "og"
KEEP = 400
WIDTH, HEIGHT = 1200, 630
#: 題名の後ろに付くサイト名の区切り（「Player#JP1 | VAL Tracker」→ 題名と「VAL Tracker」）
SEPARATORS = (" | ", "｜", " – ", " — ", " - ", " · ")
#: 区切りの後ろの長さ（文字）: これより長ければ、サイト名ではなく題名の続き
LABEL = 32
#: CJK の太字と標準（Linux: fonts-noto-cjk、Windows: 游ゴシック／メイリオ）。Pan-CJK の ttc は日本語の字形が 0 番
FONTS = (
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    ("/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc", "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc"),
    ("C:/Windows/Fonts/YuGothB.ttc", "C:/Windows/Fonts/YuGothM.ttc"),
    ("C:/Windows/Fonts/meiryob.ttc", "C:/Windows/Fonts/meiryo.ttc"),
)
#: 新聞の見出し（NewsBridge）の明朝。無ければ太字のゴシック
SERIF = ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc", "/usr/share/fonts/noto-cjk/NotoSerifCJK-Bold.ttc")
#: サイトの顔: 地、題名、補助の文字、印。色は一覧の区画（homepage/floor.css）と同じ。"": 一覧のページ
FACES = {
    "": ("#b9beba", "#141614", "#373c39", "#a6aca7"),
    "/news": ("#ffffff", "#111111", "#555555", "#c9211e"),
    "/infra": ("#17191b", "#ecebe5", "#a0a6ab", "#ff7a2b"),
    "/val": ("#101a26", "#f4f1ea", "#aab2bb", "#ff4b57"),
    "/y2": ("#ffd400", "#141614", "#3d3a20", "#141614"),
    "/survey": ("#e9ecf4", "#16213f", "#45506e", "#d3daea"),
}
LEFT = 72
#: 行頭に来てはいけない文字・行末に来てはいけない文字（禁則）
NO_START = set("、。，．・：；？！）」』】〕〉》”’ー…‐-,.:;?!)]}%")
NO_END = set("（「『【〔〈《“‘([{#@")

_lock = threading.Lock()
_key: bytes | None = None


def key() -> bytes:
    """署名の鍵（どのプロセスも同じファイルを読む。初めの 1 回だけ作る）。"""
    global _key
    if _key is None:
        with _lock:
            if _key is None:
                FOLDER.mkdir(parents=True, exist_ok=True)
                try:
                    with os.fdopen(os.open(KEY, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
                        out.write(secrets.token_hex(32))
                except FileExistsError:
                    pass
                _key = KEY.read_text(encoding="ascii").strip().encode()
    return _key


def sign(title: str, label: str, host: str, face: str = "") -> str:
    """題名・サイト名・アドレス（絵の左下に描く）・サイトの顔の署名。Host を書き換えた依頼では合わない。"""
    return hmac.new(key(), f"{title}\0{label}\0{host}\0{face}".encode(), hashlib.sha256).hexdigest()[:24]


def face_of(path: str) -> str:
    """そのアドレスのページの顔: 最初の区切りがサイト（か /survey）なら FACES のその名前、ほかは一覧の ""。"""
    first = "/" + path.lstrip("/").partition("/")[0]
    return first if first in FACES else ""


def fonts() -> tuple[str, str] | None:
    """使える CJK フォント（太字, 標準）、無ければ None。"""
    for bold, regular in FONTS:
        if Path(bold).is_file() and Path(regular).is_file():
            return bold, regular
    return None


def ready() -> bool:
    """カードを描けるか（Pillow とフォントがある）。"""
    if fonts() is None:
        return False
    try:
        import PIL.ImageFont  # noqa: F401
    except ImportError:
        return False
    return True


def split_title(title: str) -> tuple[str, str]:
    """「題名 | サイト名」→ (題名, サイト名)、「題名｜読み比べ | サイト名」→ (題名, サイト名 · 読み比べ): カードに大きく
    描くのは、そのページだけの言葉。区切りが無ければ (題名, "")。"""
    title, label = _last_part(" ".join(title.split()), SEPARATORS)
    title, part = _last_part(title, ("｜",)) if label else (title, "")
    return title, f"{label} · {part}" if part else label


def _last_part(title: str, separators) -> tuple[str, str]:
    """いちばん後ろの区切りで 2 つに。後ろが長いとき（区切りではなく題名の中の線）と、区切りが無いときは (題名, "")。"""
    at, separator = max((title.rfind(separator), separator) for separator in separators)
    head, tail = title[:at].strip(), title[at + len(separator) :].strip()
    return (head, tail) if at > 0 and head and 0 < len(tail) <= LABEL else (title, "")


def _tokens(text: str) -> list[str]:
    """折り返しの単位: 日本語・中国語は文節（homepage/phrases の BudouX、サイトの見出しと同じ切れ目）、
    ほかは空白で区切った語（空白は前の単位に付ける）。"""
    from homepage.phrases import mark

    found: list[str] = []
    for phrase in html.unescape(mark(text, "ja").replace("<wbr>", "\0")).split("\0"):
        for word in re.split(r"(?<= )", phrase):
            if word:
                found.append(word)
    return found


def wrap(text: str, font, width: int, lines: int) -> list[str]:
    """``width`` px に収まるよう折り返す（禁則つき）。入らない分は最後の行を「…」で切る。"""
    rows: list[str] = []
    row = ""
    tokens = _tokens(text)
    for index, token in enumerate(tokens):
        if font.getlength(token.rstrip()) > width:  # 1 行に入らない語・文節は 1 字ずつ
            tokens[index + 1 : index + 1] = list(token[1:])
            token = token[0]
        if font.getlength(row + token.rstrip()) <= width or not row:
            row += token
            continue
        if token[0] in NO_START and len(row) > 1:  # 句読点は前の行に入れる（少しはみ出しても読める）
            row += token
            continue
        if row[-1] in NO_END and len(row) > 1:
            carry, row = row[-1], row[:-1]
            rows.append(row.rstrip())
            row = carry + token
        else:
            rows.append(row.rstrip())
            row = token
        if len(rows) == lines:
            rest = "".join(tokens[index:])
            row = rest
            break
    if row:
        rows.append(row.rstrip())
    if len(rows) > lines:
        rows = rows[:lines]
        last = rows[-1]
        while last and font.getlength(last + "…") > width:
            last = last[:-1]
        rows[-1] = last.rstrip() + "…"
    while rows and font.getlength(rows[-1]) > width:  # 1 語が長すぎるとき
        rows[-1] = rows[-1][:-2] + "…"
    return rows


def _face(draw, face: str, label: str, big) -> int:
    """サイトの顔: 印とサイト名。題名に使える幅を返す。"""
    _, ink, _, act = FACES[face]
    if face == "":  # 格納庫の床: 名前を右下に、床に沈めて（右端の余白まで。アドレスには重ねない）
        name = big(180)
        draw.text((WIDTH - LEFT // 2 - name.getlength("HANGAR"), HEIGHT - 176), "HANGAR", font=name, fill=act)
    elif face == "/survey":  # 方眼紙
        for at in range(0, WIDTH, 30):
            draw.line((at, 0, at, HEIGHT), fill=act)
        for at in range(0, HEIGHT, 30):
            draw.line((0, at, WIDTH, at), fill=act)
    elif face == "/news":  # 一面: 上の赤い帯と、題字の下の太い罫
        draw.rectangle((0, 0, WIDTH, 18), fill=act)
        draw.rectangle((LEFT, 146, WIDTH - LEFT, 152), fill=ink)
    elif face == "/val":  # 中継: 右に斜めの赤い帯
        draw.polygon(((1100, 0), (WIDTH, 0), (WIDTH, HEIGHT), (1010, HEIGHT)), fill=act)
        draw.polygon(((1074, 0), (1086, 0), (996, HEIGHT), (984, HEIGHT)), fill=act)
    elif face == "/y2":  # テープのラベル: 名前の下の線と、下の目盛り
        draw.rectangle((LEFT, 146, WIDTH - LEFT, 151), fill=ink)
        draw.rectangle((0, HEIGHT - 44, WIDTH, HEIGHT), fill=ink)
        for n, at in enumerate(range(LEFT, WIDTH, 24)):
            draw.rectangle((at, HEIGHT - 44, at + 2, HEIGHT - (12 if n % 5 == 0 else 28)), fill="#ffd400")
    if label and face == "/infra":  # 端末: 鳴っている警報の行
        draw.rectangle((LEFT, 60, LEFT + 48 + int(big(38).getlength(label)), 128), fill=act)
        draw.text((LEFT + 24, 68), label, font=big(38), fill="#1d0b00")
    elif label:
        draw.text((LEFT, 72), label, font=big(42), fill=ink)
    return WIDTH - 2 * LEFT - (150 if face == "/val" else 0)


def render(title: str, label: str, host: str, face: str = "") -> bytes:
    """カードの PNG: 左上にサイト名、大きな題名、左下にアドレス。色と印はそのサイトの顔（FACES）。"""
    from PIL import Image, ImageDraw, ImageFont

    bold, regular = fonts() or ("", "")
    serif = next((name for name in SERIF if Path(name).is_file()), bold)
    ground, ink, soft, _ = FACES[face]
    image = Image.new("RGB", (WIDTH, HEIGHT), ground)
    draw = ImageDraw.Draw(image)
    small = ImageFont.truetype(regular, 32)
    room = _face(draw, face, label, lambda size: ImageFont.truetype(bold, size))
    size = 76 if len(title) <= 24 else 64 if len(title) <= 48 else 54
    big = ImageFont.truetype(serif if face == "/news" else bold, size)
    rows = wrap(title, big, room, 3 if size > 54 else 4)
    step = int(size * 1.32)
    top = 166 + (HEIGHT - 166 - 120 - step * len(rows)) // 2  # 名前とアドレスの間のまん中
    for n, row in enumerate(rows):
        draw.text((LEFT, top + n * step), row, font=big, fill=ink)
    draw.text((LEFT, HEIGHT - 110), f"~$ {host}" if face == "/infra" else host, font=small, fill=soft)
    out = io.BytesIO()
    image.quantize(colors=64).save(out, "PNG")
    return out.getvalue()


def card(title: str, label: str, host: str, signature: str, face: str = "") -> bytes | None:
    """署名が合っていれば PNG（取っておいたものか、今描いたもの）、合わなければ None。"""
    if face not in FACES or not hmac.compare_digest(signature, sign(title, label, host, face)):
        return None
    drawn = web.version(Path(__file__))  # このファイル（描き方）を変えたら、取っておいた絵は使わない
    name = hashlib.sha256(f"{drawn}\0{title}\0{label}\0{host}\0{face}".encode()).hexdigest()[:32] + ".png"
    kept = CACHE / name
    try:
        return kept.read_bytes()
    except OSError:
        pass
    body = render(title[:200], label[:40], host, face)
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        temporary = kept.with_suffix(f".{os.getpid()}.tmp")
        temporary.write_bytes(body)
        temporary.replace(kept)
        old = sorted(CACHE.glob("*.png"), key=lambda path: path.stat().st_mtime)
        for path in old[: max(0, len(old) - KEEP)]:
            path.unlink(missing_ok=True)
    except OSError:
        pass
    return body
