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


def copy_database(path: Path, copy: Path) -> bool:
    """A consistent copy through SQLite's backup; False when the file is not a readable database."""
    source, dest = sqlite3.connect(f"file:{path}?mode=ro", uri=True), sqlite3.connect(copy)
    try:
        source.backup(dest)
        return True
    except sqlite3.DatabaseError as exc:
        if isinstance(exc, sqlite3.OperationalError):
            raise  # locked など: 壊れてはいないので、その日は失敗として残す
        return False
    finally:
        source.close()
        dest.close()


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
                if path.suffix == ".sqlite3":
                    copy = Path(temporary) / path.name
                    if copy_database(path, copy):
                        tar.add(copy, arcname=f"instance/{path.name}")
                    else:
                        unreadable.append(path.name)
                        tar.add(path, arcname=f"instance/{path.name}")
                else:
                    tar.add(path, arcname=f"instance/{path.name}")
    except BaseException:
        part.unlink(missing_ok=True)  # a half-written copy is no backup (and would pile up night after night)
        raise
    part.rename(target)
    target.chmod(0o600)
    old = sorted(folder.glob("news-instance-*.tar.gz"))[:-keep]
    for path in old:
        path.unlink()
    print(f"{target.name}（{target.stat().st_size // 1024} KB）、古いもの {len(old)} 個を削除")
    if unreadable:
        print(f"SQLite として開けないのでそのまま入れたもの: {', '.join(unreadable)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
