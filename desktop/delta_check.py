"""desktop.yml: 差分更新（valtracker/update.py の delta）を、ビルドしたアプリとその packs で確かめる。

古いアプリ = ビルドの写しで、スタンプと homepage の 1 ファイルだけ違うもの。delta が組み立てたものがビルドと
1 バイトも違わず、ダウンロードしたのが一部の packs だけであることを確かめ、その大きさを出す。

    python desktop/delta_check.py dist/Hangar packs Hangar-windows.zip
"""

import hashlib
import shutil
import sys
import tempfile
from pathlib import Path

from valtracker import update


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(built: Path, packs: Path, whole: Path) -> int:
    commit = (built / "_internal" / "valtracker" / "BUILD").read_text("ascii").split()[0]
    work = Path(tempfile.mkdtemp())
    old = work / "old"
    shutil.copytree(built, old)
    (old / "_internal" / "valtracker" / "BUILD").write_text("0" * 40 + " 1", "ascii")
    changed = next((old / "_internal" / "homepage").rglob("*.css"))
    changed.write_bytes(changed.read_bytes() + b"\n/* old */")
    update.MANIFEST = "https://github.com/AlstRafe/home-page/releases/download/app/Hangar-files.json"
    update.TOP, update.EXE = "Hangar", "Hangar.exe"
    fetched: list[int] = []

    def fetch(url, target, told, rate=0):
        source = packs / url.rsplit("/", 1)[-1]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        fetched.append(source.stat().st_size)
        told(source.stat().st_size, source.stat().st_size)

    new = update.delta(old, work / "update", commit, fetch, lambda done, total: None)
    wrong = [
        str(path.relative_to(built))
        for path in built.rglob("*")
        if path.is_file() and digest(path) != digest(new / path.relative_to(built))
    ]
    extra = [p for p in new.rglob("*") if p.is_file() and not (built / p.relative_to(new)).is_file()]
    total = sum(fetched)
    print(f"delta: {len(fetched) - 1} packs, {total / 1e6:.1f} MB (whole zip {whole.stat().st_size / 1e6:.1f} MB)")
    if wrong or extra:
        print(f"DIFFERENT FROM THE BUILD: {wrong[:5]} {extra[:5]}")
        return 1
    if total >= whole.stat().st_size:
        print("THE DELTA IS NOT SMALLER THAN THE ZIP")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])))
