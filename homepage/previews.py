"""What each site last showed on the list (its preview), in a file (``instance/previews.json``).

After a deploy the list and the sites' own processes (homepage/split.py) start at the same time on an eighth of a CPU,
and the list waited for each site's answer: 15 seconds for the first visitor. With the file, the list shows what each
site had before the restart at once, and asks the sites in the background. Standard library only.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

#: Older than this, a preview is no longer what the site has now.
KEEP_SECONDS = 86400.0


class Previews:
    def __init__(self, file: Path):
        self.file = file
        self._lock = threading.Lock()
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except OSError, ValueError:
            data = {}
        self._data = data if isinstance(data, dict) else {}

    def get(self, mount: str, lang: str):
        """The preview as it was given to ``put``, or None when there is none of the last day."""
        entry = self._data.get(f"{mount} {lang}")
        if not isinstance(entry, dict) or not isinstance(entry.get("at"), (int, float)):
            return None
        return entry.get("preview") if 0 <= time.time() - entry["at"] < KEEP_SECONDS else None

    def put(self, mount: str, lang: str, preview: dict) -> None:
        with self._lock:
            self._data[f"{mount} {lang}"] = {"at": int(time.time()), "preview": preview}
            part = self.file.with_suffix(".part")
            try:
                self.file.parent.mkdir(parents=True, exist_ok=True)
                part.write_text(json.dumps(self._data, ensure_ascii=False), encoding="utf-8")
                os.replace(part, self.file)
            except OSError:  # only a restart finds nothing then
                return
