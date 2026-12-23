"""v0.63 data continuity: schema version, cold backups, corruption recovery."""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path
import shutil
import time
from typing import Any

logger = logging.getLogger(__name__)
CURRENT_STATE_SCHEMA = 2
CURRENT_WORLD_SCHEMA = 1
BACKUP_DIRNAME = "backups"
BACKUP_KEEP = 5
DATA_FILES = ("life_state.json", "memory.json", "world_state.json")


class StateSchemaNewer(ValueError):
    """Raised when a state file was written by a newer schema than this code knows."""


def migrate_state_dict(raw: Any) -> dict[str, Any]:
    """Migrate old LifeState JSON (missing schema_version = v1) to current v2."""
    if not isinstance(raw, dict):
        raise ValueError("bad_state_object")
    raw = dict(raw)
    version = raw.get("schema_version", 1)
    if type(version) is not int or version < 1:
        raise ValueError("bad_state_schema")
    if version > CURRENT_STATE_SCHEMA:
        raise StateSchemaNewer("state_schema_newer")
    if version < 2:
        raw["schema_version"] = 2
    return raw


def backup_file(path: str | Path, *, now: float | None = None,
                keep: int = BACKUP_KEEP) -> Path | None:
    src = Path(path)
    if not src.is_file():
        return None
    bdir = src.parent / BACKUP_DIRNAME
    bdir.mkdir(parents=True, exist_ok=True)
    current = hashlib.sha256(src.read_bytes()).hexdigest()
    existing = list_backups(src.parent, src.name)
    if existing and hashlib.sha256(existing[-1].read_bytes()).hexdigest() == current:
        return None
    stamp = int(now if now is not None else time.time())
    n = len(existing) + 1
    while True:
        tail = "" if n == 1 else f"-{n:06d}"
        dest = bdir / f"{src.stem}-{stamp}{tail}{src.suffix}"
        if not dest.exists():
            break
        n += 1
    tmp = dest.with_name(dest.name + ".tmp")
    shutil.copy2(src, tmp)
    tmp.replace(dest)
    prune_backups(src.parent, src.name, keep=keep)
    return dest


def list_backups(data_dir: str | Path, filename: str) -> list[Path]:
    src = Path(filename)
    bdir = Path(data_dir) / BACKUP_DIRNAME
    rows = []
    for item in bdir.glob(f"{src.stem}-*{src.suffix}"):
        rest = item.name[len(src.stem) + 1:-len(src.suffix)]
        parts = rest.split("-")
        try:
            key = (int(parts[0]), int(parts[1]) if len(parts) > 1 else 1)
        except (ValueError, IndexError):
            key = (0, 0)
        rows.append((key, item))
    return [item for _, item in sorted(rows, key=lambda pair: pair[0])]


def prune_backups(data_dir: str | Path, filename: str, keep: int = BACKUP_KEEP) -> None:
    backups = list_backups(data_dir, filename)
    for old in backups[:-max(1, int(keep))]:
        try:
            old.unlink()
        except OSError:
            continue


def backup_data_files(data_dir: str | Path, *, now: float | None = None,
                      keep: int = BACKUP_KEEP) -> list[Path]:
    out = []
    for name in DATA_FILES:
        saved = backup_file(Path(data_dir) / name, now=now, keep=keep)
        if saved is not None:
            out.append(saved)
    return out


def quarantine_file(path: str | Path, now: float | None = None) -> Path | None:
    src = Path(path)
    if not src.exists():
        return None
    stamp = int(now if now is not None else time.time())
    target = src.with_name(src.name + f".corrupt-{stamp}")
    n = 2
    while target.exists():
        target = src.with_name(src.name + f".corrupt-{stamp}-{n}")
        n += 1
    try:
        src.replace(target)
        return target
    except OSError:
        return None


def load_state_with_recovery(data_dir: str | Path, today: str,
                             now: float | None = None) -> tuple[Any, dict[str, Any]]:
    """Load LifeEngine; on bad JSON quarantine and try newest good cold backup."""
    from maimai_daily.core import LifeEngine, LifeState

    d = Path(data_dir)
    path = d / "life_state.json"
    if not path.exists():
        return LifeEngine(LifeState(date=today)), {"recovered": False, "source": "new"}
    try:
        return LifeEngine.load(path), {"recovered": False, "source": "state"}
    except StateSchemaNewer:
        raise
    except (OSError, ValueError, TypeError, KeyError):
        stamp = int(now if now is not None else time.time())
        bad = quarantine_file(path, stamp)
        logger.warning("life_state corrupt/unreadable; quarantined to %s", bad)
        for backup in reversed(list_backups(d, path.name)):
            try:
                engine = LifeEngine.load(backup)
                tmp = path.with_name(path.name + ".restore.tmp")
                shutil.copy2(backup, tmp)
                tmp.replace(path)
                logger.warning("life_state restored from backup %s", backup.name)
                return engine, {"recovered": True, "source": str(backup),
                                "quarantined": str(bad) if bad else ""}
            except (OSError, ValueError, TypeError, KeyError):
                continue
        engine = LifeEngine(LifeState(date=today))
        try:
            engine.save(path)
        except OSError:
            pass
        return engine, {
            "recovered": False, "source": "new_after_corrupt",
            "quarantined": str(bad) if bad else ""}
