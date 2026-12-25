"""A copy of News Site's instance/ (databases, settings, session key) and of the accounts (``state/accounts.sqlite3``
beside BACKUP_FOLDER, homepage/accounts.py) as one dated file:

    python backup.py INSTANCE_FOLDER BACKUP_FOLDER [KEEP]

The newest copy is also written encrypted, as ``offsite.tar.gz.age`` beside them, for the age public keys in
deploy/backup-recipients.txt (``age`` must be installed; setup.sh does): /_ops/backup hands that file to
.github/workflows/offsite-backup.yml, which keeps it on GitHub, away from this VM and its region.

The databases are copied through SQLite's backup (consistent even while the site writes to them);
the newest KEEP copies (default 14) stay. The saved articles are not in it (they are big, and the
collector keeps adding to them); the boot volume they are on stays with the VM.
"""

from __future__ import annotations

import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path

SKIP = {"collector.lock"}
RECIPIENTS = Path(__file__).resolve().with_name("backup-recipients.txt")
OFFSITE = "offsite.tar.gz.age"


def encrypt(source: Path, folder: Path, recipients: Path = RECIPIENTS) -> str:
    """``folder/offsite.tar.gz.age``: ``source`` encrypted for the recipients (a word on what happened)."""
    age = shutil.which("age")
    if age is None:
        return "age がないので暗号化した写しは作りません"
    if not recipients.is_file():
        return "受け取り手の鍵（backup-recipients.txt）がありません"
    part = folder / (OFFSITE + ".part")
    try:
        subprocess.run([age, "-R", str(recipients), "-o", str(part), str(source)], check=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as error:
        part.unlink(missing_ok=True)
        return f"暗号化に失敗: {error}"
    part.chmod(0o600)
    part.replace(folder / OFFSITE)
    return f"{OFFSITE}（{(folder / OFFSITE).stat().st_size // 1024} KB）"


def is_sqlite(path: Path) -> bool:
    """Whether the file starts like an SQLite database (an empty file is one SQLite would make)."""
    with path.open("rb") as file:
        head = file.read(16)
    return not head or head == b"SQLite format 3\x00"


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3):
        print(__doc__, file=sys.stderr)
        return 2
    instance, folder = Path(argv[0]), Path(argv[1])
    keep = max(1, int(argv[2])) if len(argv) == 3 else 14  # 0 would delete the copy just made too
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"news-instance-{datetime.now():%Y%m%d-%H%M%S}.tar.gz"
    part = target.with_suffix(".part")
    try:
        with tempfile.TemporaryDirectory(dir=folder) as temporary, tarfile.open(part, "w:gz") as tar:
            sources = [(path, "instance") for path in sorted(instance.iterdir())]
            if (accounts := folder.parent / "state" / "accounts.sqlite3").is_file():
                sources.append((accounts, "state"))
            for path, inside in sources:
                if not path.is_file() or path.name in SKIP or path.name.endswith(("-wal", "-shm", "-journal")):
                    continue
                if path.suffix == ".sqlite3" and is_sqlite(path):
                    copy = Path(temporary) / path.name
                    source, dest = sqlite3.connect(f"file:{path}?mode=ro", uri=True), sqlite3.connect(copy)
                    try:
                        source.backup(dest)
                    finally:
                        source.close()
                        dest.close()
                    tar.add(copy, arcname=f"{inside}/{path.name}")
                else:
                    if path.suffix == ".sqlite3":
                        # 壊れた DB で全体を止めない（11/18〜11/29 はこれで 1 個も取れていなかった）: そのまま入れて知らせる
                        print(f"{path.name} は SQLite として開けないので、そのままの形で入れます", file=sys.stderr)
                    tar.add(path, arcname=f"{inside}/{path.name}")
    except BaseException:
        part.unlink(missing_ok=True)  # a half-written copy is no backup (and would pile up night after night)
        raise
    part.rename(target)
    target.chmod(0o600)
    old = sorted(folder.glob("news-instance-*.tar.gz"))[:-keep]
    for path in old:
        path.unlink()
    for path in folder.glob("news-instance-*.part"):
        path.unlink()  # 途中で止まった古い版が残した書きかけ（今は失敗時にその場で消す）
    print(
        f"{target.name}（{target.stat().st_size // 1024} KB）、古いもの {len(old)} 個を削除、{encrypt(target, folder)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
