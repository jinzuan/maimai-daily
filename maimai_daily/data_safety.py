"""Keep the plugin's data in its own directory; refuse shared-looking locations."""
from __future__ import annotations

from pathlib import Path

FREE_OPEN_NOTICE = (
    "本插件（麦麦琐事）为免费开源的插件，至少此版本为免费开源提供的版本，"
    "由作者表（AUTHORS.md）所列作者开发维护。本插件作者的确在使用。免费插件，请勿转卖。"
    "开源地址：https://github.com/jinzuan/maimai-daily"
)


def resolve_data_dir(configured: str, plugin_dir: Path) -> Path:
    raw = (configured or "").strip()
    path = Path(raw).expanduser() if raw else plugin_dir / "data"
    if not path.is_absolute():
        path = plugin_dir / path
    return path.resolve()


def ensure_data_dir_safe(path: Path) -> None:
    """Allow a new/empty dir or our own data; refuse DBs and unowned dirs."""
    path = path.resolve()
    plugin_dir = Path(__file__).resolve().parents[1]
    protected = {Path.home().resolve(), Path(path.anchor), plugin_dir,
                 Path.cwd().resolve()}
    if path in protected:
        raise ValueError(f"unsafe_data_dir: {path}")
    if path.exists() and not path.is_dir():
        raise ValueError(f"data_dir_not_directory: {path}")
    entries = list(path.iterdir()) if path.exists() else []
    if any(x.is_file() and x.suffix.lower() in {".db", ".sqlite", ".sqlite3"}
           for x in entries):
        raise ValueError(f"data_dir_contains_database_files: {path}")
    marker = path / ".maimai-daily-data"
    ours = marker.exists() or (path / "life_state.json").exists() or (
        path / "world_state.json").exists()
    if entries and not ours:
        raise ValueError(f"unowned_nonempty_data_dir: {path}")
    path.mkdir(parents=True, exist_ok=True)
    if not marker.exists():
        marker.write_text("maimai-daily v0.1.0 data directory\n", encoding="utf-8")
