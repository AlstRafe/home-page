"""通知（Web Push）: 設定ページ（/settings）で選んだサイトに新しいリリースノートの行が載ったら、その端末に知らせる。

- 鍵: VAPID（P-256）。instance/push/vapid.pem に初回だけ作る。公開鍵は ``/push/key``
- 購読: ``POST /push/subscribe`` {subscription, sites, lang}、``/push/unsubscribe`` {endpoint}、``/push/test`` {endpoint}
  （同じオリジンのページからだけ。受け付けるのは各ブラウザの配信サービスのアドレスだけ: よそのサーバーへ送らせない）
- 送る: メインのサーバーが 5 分ごとに全サイトの changes.json を読み、初めて見た行をサイトごとにまとめて送る。
  最初の 1 回は今ある行を覚えるだけ。配信サービスが 404・410 を返した購読は消す
- 暗号: RFC 8291（aes128gcm）と RFC 8292（VAPID）。``cryptography`` が無ければ通知は出さない（/push/key が 404）

購読は instance/push/subscriptions.json に（端末ごとの配信先と鍵・選んだサイト・言語。名前やメールは持たない）。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import struct
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from homepage import HOME, i18n, notes

FOLDER = HOME / "instance" / "push"
VAPID = FOLDER / "vapid.pem"
SUBSCRIPTIONS = FOLDER / "subscriptions.json"
SEEN = FOLDER / "seen.json"
#: 受け付ける配信サービス（Chrome・Edge・Firefox・Safari・Windows）
SERVICES = (
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    "push.services.mozilla.com",
    "web.push.apple.com",
    "notify.windows.com",
)
MAX_SUBSCRIPTIONS = 5000
BODY_BYTES = 4096
CHECK_SECONDS = 300
TEST_SECONDS = 60
CONTACT = "https://haruxera.duckdns.org/"

_lock = threading.Lock()
_tested: dict[str, float] = {}


def available() -> bool:
    try:
        from cryptography.hazmat.primitives.asymmetric import ec  # noqa: F401
    except Exception:  # 入っていない、またはこの Python で動かない版
        return False
    return True


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _private_key():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    with _lock:
        if not VAPID.is_file():
            FOLDER.mkdir(parents=True, exist_ok=True)
            made = ec.generate_private_key(ec.SECP256R1())
            pem = made.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
            try:
                with os.fdopen(os.open(VAPID, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
                    out.write(pem)
            except FileExistsError:
                pass
        return serialization.load_pem_private_key(VAPID.read_bytes(), password=None)


def _point(key) -> bytes:
    from cryptography.hazmat.primitives import serialization

    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def public_key() -> str:
    """ブラウザの applicationServerKey（base64url の 65 バイト）。"""
    return _b64(_point(_private_key().public_key()))


def _vapid_header(endpoint: str) -> str:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    parts = urlsplit(endpoint)
    claims = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": CONTACT}
    head = _b64(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    body = _b64(json.dumps(claims, separators=(",", ":")).encode())
    key = _private_key()
    r, s = decode_dss_signature(key.sign(f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256())))
    token = f"{head}.{body}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    return f"vapid t={token}, k={_b64(_point(key.public_key()))}"


def encrypt(payload: bytes, p256dh: str, auth: str, salt: bytes | None = None, server_key=None) -> bytes:
    """RFC 8291 の aes128gcm（1 レコード）。``salt``・``server_key`` はテスト用。"""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    receiver = _unb64(p256dh)
    secret = _unb64(auth)
    their = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), receiver)
    mine = server_key or ec.generate_private_key(ec.SECP256R1())
    my_point = _point(mine.public_key())
    shared = mine.exchange(ec.ECDH(), their)
    ikm = HKDF(hashes.SHA256(), 32, secret, b"WebPush: info\0" + receiver + my_point).derive(shared)
    salt = salt or os.urandom(16)
    cek = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\0").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\0").derive(ikm)
    sealed = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + struct.pack("!IB", 4096, len(my_point)) + my_point + sealed


def valid_endpoint(endpoint: object) -> bool:
    if not isinstance(endpoint, str) or len(endpoint) > 1000:
        return False
    parts = urlsplit(endpoint)
    host = (parts.hostname or "").lower()
    return (
        parts.scheme == "https"
        and parts.port in (None, 443)
        and not parts.username
        and any(host == name or host.endswith("." + name) for name in SERVICES)
    )


def _load(path: Path, empty):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return empty


def _save(path: Path, data) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def subscriptions() -> dict:
    found = _load(SUBSCRIPTIONS, {})
    return found if isinstance(found, dict) else {}


def subscribe(body: dict, mounts: set[str]) -> str:
    """購読を足す・直す。うまくいけば ""、だめならその理由（英語の短い語、400 の本文）。"""
    sub = body.get("subscription")
    if not isinstance(sub, dict):
        return "subscription"
    endpoint, keys = sub.get("endpoint"), sub.get("keys")
    if not valid_endpoint(endpoint):
        return "endpoint"
    if not isinstance(keys, dict) or not all(isinstance(keys.get(name), str) for name in ("p256dh", "auth")):
        return "keys"
    try:
        if len(_unb64(keys["p256dh"])) != 65 or len(_unb64(keys["auth"])) != 16:
            return "keys"
    except ValueError:
        return "keys"
    sites = body.get("sites")
    if not isinstance(sites, list) or not sites or not all(isinstance(site, str) and site in mounts for site in sites):
        return "sites"
    lang = body.get("lang") if body.get("lang") in i18n.LANGS else i18n.DEFAULT
    with _lock:
        found = subscriptions()
        if endpoint not in found and len(found) >= MAX_SUBSCRIPTIONS:
            return "full"
        found[endpoint] = {
            "p256dh": keys["p256dh"],
            "auth": keys["auth"],
            "sites": sorted(set(sites)),
            "lang": lang,
            "since": int(time.time()),
        }
        _save(SUBSCRIPTIONS, found)
    return ""


def unsubscribe(endpoint: object) -> None:
    with _lock:
        found = subscriptions()
        if isinstance(endpoint, str) and found.pop(endpoint, None) is not None:
            _save(SUBSCRIPTIONS, found)


def send(endpoint: str, entry: dict, message: dict, opener=urllib.request.urlopen) -> int:
    """1 件送る。配信サービスの答え（201 など）、届かなければ 0。"""
    body = encrypt(json.dumps(message, ensure_ascii=False).encode(), entry["p256dh"], entry["auth"])
    request = urllib.request.Request(
        endpoint,
        data=body,
        method="POST",
        headers={
            "Authorization": _vapid_header(endpoint),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(3 * 86400),
            "Urgency": "low",
        },
    )
    try:
        with opener(request, timeout=15) as answer:
            return answer.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except OSError, ValueError:
        return 0


def test(endpoint: object) -> bool:
    """設定ページの「試しに 1 件送る」（1 端末 1 分に 1 回）。"""
    entry = subscriptions().get(endpoint) if isinstance(endpoint, str) else None
    if entry is None:
        return False
    now = time.monotonic()
    with _lock:
        if now - _tested.get(endpoint, -TEST_SECONDS) < TEST_SECONDS:
            return False
        _tested[endpoint] = now
    lang = entry.get("lang", i18n.DEFAULT)
    message = {
        "title": i18n.text(lang, "通知のテスト"),
        "body": i18n.text(lang, "この端末に届いています。リリースノートに新しい行が載ると、こうして知らせます。"),
        "url": "/settings",
        "tag": "test",
        "lang": lang,
    }
    status = send(endpoint, entry, message)
    if status in (404, 410):
        unsubscribe(endpoint)
    return 200 <= status < 300


def line_id(line: dict) -> str:
    texts = line.get("texts", {})
    raw = f"{line['source'].mount}\0{line['day'].isoformat()}\0{line.get('pr')}\0{texts.get('ja', '')}"
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def news(lines: list[dict]) -> dict[str, list[dict]]:
    """まだ知らせていない行（サイトごと）。初めての呼び出しは今の行を覚えるだけ。"""
    known = _load(SEEN, None)
    ids = {line_id(line): line for line in lines}
    if not isinstance(known, list):
        _save(SEEN, sorted(ids))
        return {}
    fresh: dict[str, list[dict]] = {}
    for found, line in ids.items():
        if found not in known:
            fresh.setdefault(line["source"].mount, []).append(line)
    if fresh:
        _save(SEEN, sorted(set(known) | set(ids))[-5000:])
    return fresh


def announce(fresh: dict[str, list[dict]], send_one=send) -> int:
    """新しい行を、そのサイトを選んだ端末に（サイトごとに 1 件）。送れた数。"""
    sent = 0
    gone = []
    for endpoint, entry in subscriptions().items():
        lang = entry.get("lang", i18n.DEFAULT)
        for mount, lines in fresh.items():
            if mount not in entry.get("sites", ()):
                continue
            name = lines[0]["source"].name(lang)
            first = lines[0].get("texts", {})
            text = notes.plain(first.get(lang) or first.get("ja", ""))
            more = len(lines) - 1
            message = {
                "title": i18n.text(lang, "{site} の更新", site=name),
                "body": text + (i18n.text(lang, "（ほか {n} 件）", n=more) if more else ""),
                "url": "/changes" + ("" if mount == "/" else f"?site={mount}"),
                "tag": f"changes{mount}",
                "lang": lang,
            }
            status = send_one(endpoint, entry, message)
            if status in (404, 410):
                gone.append(endpoint)
                break
            sent += 200 <= status < 300
    for endpoint in gone:
        unsubscribe(endpoint)
    return sent


def watch(lines_now, every: float = CHECK_SECONDS) -> threading.Thread:
    """メインのサーバーで 1 本: ``lines_now()``（全サイトのリリースノートの行）を見て、新しい行を知らせる。"""

    def loop() -> None:
        while True:
            try:
                fresh = news(lines_now())
                if fresh and available():
                    announce(fresh)
            except Exception as exc:  # 通知のせいでサーバーを止めない
                print(f"通知の確認に失敗しました: {type(exc).__name__}: {exc}", flush=True)
            time.sleep(every)

    thread = threading.Thread(target=loop, name="push-watch", daemon=True)
    thread.start()
    return thread
