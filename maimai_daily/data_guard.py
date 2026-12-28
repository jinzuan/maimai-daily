"""v0.63 data continuity: schema version, cold backups, corruption recovery."""
from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
import re
import shutil
import tempfile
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


def _copy_atomic(src: Path, target: Path) -> None:
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=target.name + ".", suffix=".tmp",
                                     delete=False) as handle:
        tmp = Path(handle.name)
    try:
        shutil.copy2(src, tmp)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def _backup_key(item: Path, src: Path) -> tuple[int, int] | None:
    pattern = rf"{re.escape(src.stem)}-([0-9]+)(?:-([0-9]+))?{re.escape(src.suffix)}"
    match = re.fullmatch(pattern, item.name)
    return (int(match[1]), int(match[2] or 1)) if match else None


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
    # Rotation and clock changes must never make the newest copy sort before an old one.
    previous = _backup_key(existing[-1], src) if existing else None
    stamp, n = (previous[0], previous[1] + 1) if previous and previous[0] >= stamp else (stamp, 1)
    while True:
        tail = "" if n == 1 else f"-{n:06d}"
        dest = bdir / f"{src.stem}-{stamp}{tail}{src.suffix}"
        if not dest.exists():
            break
        n += 1
    _copy_atomic(src, dest)
    prune_backups(src.parent, src.name, keep=keep)
    return dest


def list_backups(data_dir: str | Path, filename: str) -> list[Path]:
    src = Path(filename)
    bdir = Path(data_dir) / BACKUP_DIRNAME
    rows = []
    try:
        entries = list(bdir.iterdir())
    except FileNotFoundError:
        if _present(bdir):
            raise
        return []
    for item in entries:
        key = _backup_key(item, src)
        if key is not None and item.is_file():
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


def quarantine_file(path: str | Path, now: float | None = None) -> Path:
    """Keep the primary in place until the restoration itself succeeds."""
    src = Path(path)
    stamp = int(now if now is not None else time.time())
    target = src.with_name(src.name + f".corrupt-{stamp}")
    n = 2
    while target.exists():
        target = src.with_name(src.name + f".corrupt-{stamp}-{n}")
        n += 1
    _copy_atomic(src, target)
    return target


def _present(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _has_history(path: Path) -> bool:
    if list_backups(path.parent, path.name) or _present(path.with_name(path.name + ".tmp")):
        return True
    try:
        return any(p.name.startswith(path.name + ".corrupt-") for p in path.parent.iterdir())
    except FileNotFoundError:
        return False


def require_new_file(path: Path) -> None:
    """Distinguish an empty installation from a failed read or a missing old file."""
    if _present(path):
        raise FileNotFoundError(f"unreadable_existing_file: {path.name}")
    if _has_history(path):
        raise ValueError(f"missing_saved_file: {path.name}")


def _require_no_world(folder: Path) -> None:
    # Cold copies are made independently. A life-only rollback can duplicate purchases.
    world = folder / "world_state.json"
    if _present(world) or _has_history(world):
        raise ValueError("paired_life_world_restore_required")


def read_world_data(path: Path) -> dict[str, Any]:
    """Apply the same no-reset rule at service startup and on subsequent world reads."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        require_new_file(path)
        return {}
    if not isinstance(data, dict):
        raise ValueError("bad_world_object")
    version = data.get("schema_version", 1)
    if type(version) is not int or version != CURRENT_WORLD_SCHEMA:
        raise ValueError("world_schema_unsupported")
    return data


def load_state_with_recovery(data_dir: str | Path, today: str,
                             now: float | None = None) -> tuple[Any, dict[str, Any]]:
    """Load LifeEngine; on bad JSON quarantine and try newest good cold backup."""
    from maimai_daily.core import LifeEngine, LifeState

    d = Path(data_dir)
    path = d / "life_state.json"
    try:
        return LifeEngine.load(path), {"recovered": False, "source": "state"}
    except FileNotFoundError:
        require_new_file(path)
        _require_no_world(d)
        return LifeEngine(LifeState(date=today)), {"recovered": False, "source": "new"}
    except (json.JSONDecodeError, UnicodeDecodeError):
        _require_no_world(d)

    # An I/O failure or an unsupported schema must stop recovery, even on a backup.
    for backup in reversed(list_backups(d, path.name)):
        try:
            engine = LifeEngine.load(backup)
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        bad = quarantine_file(path, now)
        _copy_atomic(backup, path)
        logger.warning("life_state malformed; restored from %s, archived as %s", backup.name, bad.name)
        return engine, {"recovered": True, "source": str(backup), "quarantined": str(bad)}
    raise ValueError("life_state_restore_required")
