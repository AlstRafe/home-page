"""ページごとの共有カード（og:image、1200×630 の PNG）を、そのページの題名から作る。

リンクを LINE・X・Discord などに貼ると、サイトのトップと同じ絵ではなく、そのページ（記事・プレイヤー・ミッション…）の
題名が大きく入った絵が出る。common.Layer がページの og:image をここのアドレスに書き換え、アドレスには題名と
署名（instance/common.key の HMAC）が入る: 署名のない文字は描かない（よその人が好きな文字を描かせられない）。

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

from homepage import HOME

FOLDER = HOME / "instance"
KEY = FOLDER / "common.key"
CACHE = FOLDER / "og"
KEEP = 400
WIDTH, HEIGHT = 1200, 630
#: 題名の後ろに付くサイト名の区切り（「Player#JP1 | VAL Tracker」→ 題名と「VAL Tracker」）
SEPARATORS = (" | ", "｜", " – ", " — ", " - ", " · ")
#: CJK の太字と標準（Linux: fonts-noto-cjk、Windows: 游ゴシック／メイリオ）。Pan-CJK の ttc は日本語の字形が 0 番
FONTS = (
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    ("/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc", "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc"),
    ("C:/Windows/Fonts/YuGothB.ttc", "C:/Windows/Fonts/YuGothM.ttc"),
    ("C:/Windows/Fonts/meiryob.ttc", "C:/Windows/Fonts/meiryo.ttc"),
)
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


def sign(title: str, label: str, host: str) -> str:
    """題名・サイト名・アドレス（絵の左下に描く）の署名。Host を書き換えた依頼では合わない。"""
    return hmac.new(key(), f"{title}\0{label}\0{host}".encode(), hashlib.sha256).hexdigest()[:24]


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
    """「題名 | サイト名」→ (題名, サイト名)。区切りが無ければ (題名, "")。"""
    title = " ".join(title.split())
    for separator in SEPARATORS:
        head, found, tail = title.rpartition(separator)
        if found and head.strip() and 0 < len(tail.strip()) <= 32:
            return head.strip(), tail.strip()
    return title, ""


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


def render(title: str, label: str, host: str) -> bytes:
    """カードの PNG。白い面に大きな題名、左上にサイト名、左下にアドレス（v3 の色: --ink・--soft・--link）。"""
    from PIL import Image, ImageDraw, ImageFont

    bold, regular = fonts() or ("", "")
    image = Image.new("RGB", (WIDTH, HEIGHT), "#fbfbfa")
    draw = ImageDraw.Draw(image)
    left, right = 88, 88
    draw.rectangle((0, 0, 16, HEIGHT), fill="#1f5fd1")
    small = ImageFont.truetype(regular, 34)
    if label:
        draw.text((left, 76), label, font=small, fill="#5f6166")
    size = 76 if len(title) <= 24 else 64 if len(title) <= 48 else 54
    big = ImageFont.truetype(bold, size)
    rows = wrap(title, big, WIDTH - left - right, 3 if size > 54 else 4)
    step = int(size * 1.32)
    top = (HEIGHT - step * len(rows)) // 2 + 6
    for n, row in enumerate(rows):
        draw.text((left, top + n * step), row, font=big, fill="#1a1a1c")
    draw.text((left, HEIGHT - 76 - 34), host, font=small, fill="#5f6166")
    out = io.BytesIO()
    image.quantize(colors=64).save(out, "PNG")
    return out.getvalue()


def card(title: str, label: str, host: str, signature: str) -> bytes | None:
    """署名が合っていれば PNG（取っておいたものか、今描いたもの）、合わなければ None。"""
    if not hmac.compare_digest(signature, sign(title, label, host)):
        return None
    name = hashlib.sha256(f"{title}\0{label}\0{host}".encode()).hexdigest()[:32] + ".png"
    kept = CACHE / name
    try:
        return kept.read_bytes()
    except OSError:
        pass
    body = render(title[:200], label[:40], host)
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
