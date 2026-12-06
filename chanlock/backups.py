"""Automatic backups: every read and every write leaves a restorable copy.

Each backup is two files in the backup folder:
    20261206-173012_before-write.bin   the full 0x400-byte memory image
    20261206-173012_before-write.json  metadata (time, reason, ident, channel summary)
Backups are never deleted by the app.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import APP_NAME
from .image import RadioImage

REASONS = ("read", "before-write", "after-write", "before-restore", "manual", "import")


def default_backup_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home()))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / APP_NAME / "backups"


@dataclass
class Backup:
    path: Path
    created: datetime
    reason: str
    ident: str
    summary: str
    note: str = ""

    def load(self) -> RadioImage:
        return RadioImage.load(self.path)


class BackupStore:
    def __init__(self, folder: Path | None = None):
        self.folder = Path(folder) if folder else default_backup_dir()
        self.folder.mkdir(parents=True, exist_ok=True)

    def save(self, image: RadioImage, reason: str, ident: bytes = b"", note: str = "") -> Backup:
        now = datetime.now()
        stem = f"{now:%Y%m%d-%H%M%S}_{reason}"
        path = self.folder / f"{stem}.bin"
        n = 1
        while path.exists():   # two backups in the same second
            n += 1
            path = self.folder / f"{stem}-{n}.bin"
        image.save(path)
        summary = _summary(image)
        meta = {
            "created": now.isoformat(timespec="microseconds"),
            "reason": reason,
            "ident": ident.hex(" "),
            "summary": summary,
            "note": note,
            "sha256_12": image.digest(),
        }
        path.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                             encoding="utf-8")
        return Backup(path, now, reason, meta["ident"], summary, note)

    def list(self) -> list[Backup]:
        """Newest first."""
        out = []
        for bin_path in self.folder.glob("*.bin"):
            meta_path = bin_path.with_suffix(".json")
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                created = datetime.fromisoformat(meta["created"])
            except (OSError, ValueError, KeyError):
                created = datetime.fromtimestamp(bin_path.stat().st_mtime)
                meta = {"reason": "import", "ident": "", "summary": "", "note": ""}
            out.append(Backup(bin_path, created, meta.get("reason", ""), meta.get("ident", ""),
                              meta.get("summary", ""), meta.get("note", "")))
        out.sort(key=lambda b: (b.created, b.path.name), reverse=True)
        return out

    def oldest(self) -> Backup | None:
        items = self.list()
        return items[-1] if items else None


def _summary(image: RadioImage) -> str:
    """'446.10625 D731N ×16' or '452.87500 82.5, 454.32500 D023N, … (16 different)'."""
    try:
        chans = image.channels()
    except ValueError:
        return "?"
    descs = [c.describe() for c in chans]
    if len(set(descs)) == 1:
        return f"{descs[0]} ×{len(descs)}"
    uniq = list(dict.fromkeys(descs))
    return f"{uniq[0]} + {len(uniq) - 1} more"
