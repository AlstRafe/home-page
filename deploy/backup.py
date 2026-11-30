"""A copy of News Site's instance/ (databases, settings, session key) as one dated file:

    python backup.py INSTANCE_FOLDER BACKUP_FOLDER [KEEP]

The databases are copied through SQLite's backup (consistent even while the site writes to them);
the newest KEEP copies (default 14) stay. A file SQLite cannot open (a broken cache) goes in as it is
and is named in the output, so one bad file never stops the whole copy (2026-11-29: every night failed). The saved articles are not in it (they are big, and the
collector keeps adding to them); the boot volume they are on stays with the VM.
"""

from __future__ import annotations

import sqlite3
import sys
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path

SKIP = {"collector.lock"}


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
    for stale in folder.glob("news-instance-*.part"):
        stale.unlink()  # 途中で止められた古いコピー（成功したコピーは .tar.gz だけ）
    target = folder / f"news-instance-{datetime.now():%Y%m%d-%H%M%S}.tar.gz"
    part = target.with_suffix(".part")
    unreadable: list[str] = []
    try:
        with tempfile.TemporaryDirectory(dir=folder) as temporary, tarfile.open(part, "w:gz") as tar:
            for path in sorted(instance.iterdir()):
                if not path.is_file() or path.name in SKIP or path.name.endswith(("-wal", "-shm", "-journal")):
                    continue
                if path.suffix == ".sqlite3" and is_sqlite(path):
                    copy = Path(temporary) / path.name
                    if copy_database(path, copy):
                        tar.add(copy, arcname=f"instance/{path.name}")
                    else:
                        unreadable.append(path.name)
                        tar.add(path, arcname=f"instance/{path.name}")
                else:
                    if path.suffix == ".sqlite3":
                        # 壊れた DB で全体を止めない（11/18〜11/29 はこれで 1 個も取れていなかった）: そのまま入れて知らせる
                        print(f"{path.name} は SQLite として開けないので、そのままの形で入れます", file=sys.stderr)
                    tar.add(path, arcname=f"instance/{path.name}")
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
    print(f"{target.name}（{target.stat().st_size // 1024} KB）、古いもの {len(old)} 個を削除")
    if unreadable:
        print(f"SQLite として開けないのでそのまま入れたもの: {', '.join(unreadable)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
