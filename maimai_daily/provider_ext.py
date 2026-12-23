"""v0.62 external Provider loader: explicit allowlist + contract check (no core edits)."""
from __future__ import annotations

import importlib.util
import logging
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)
PROVIDER_API_VERSION = 1
EXTENSIONS_DIR = "provider_extensions"


def load_external_providers(registry: Any, data_dir: str | Path,
                            permitted: Callable[[str], bool] | None = None,
                            hook_bus: Any = None) -> list[str]:
    """Load explicitly enabled local provider extensions (admin-installed code)."""
    if not bool(getattr(registry, "enabled", False)):
        return []
    allowed_ids = list(getattr(registry, "allowed_ids", []) or [])
    if not allowed_ids:
        return []
    root = Path(data_dir) / EXTENSIONS_DIR
    if not root.is_dir():
        return []
    loaded: list[str] = []
    for path in sorted(root.glob("*.py")):
        pid = path.stem
        if pid not in allowed_ids or not registry.is_allowed(pid) or (
                permitted is not None and not permitted(pid)):
            continue
        if pid in getattr(registry, "_providers", {}):
            continue
        snapshot = hook_bus.snapshot() if hook_bus is not None else None
        try:
            spec = importlib.util.spec_from_file_location("maimai_ext_" + pid, path)
            if spec is None or spec.loader is None:
                raise ImportError("no_loader")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            factory = getattr(module, "create_provider", None)
            if not callable(factory):
                raise ValueError("provider_factory_missing")
            provider = factory()
            if str(getattr(provider, "id", "") or "") != pid:
                raise ValueError("provider_id_mismatch")
            if int(getattr(provider, "api_version", PROVIDER_API_VERSION)) != PROVIDER_API_VERSION:
                raise ValueError("provider_api_version_mismatch")
            if hook_bus is not None:
                register_hooks = getattr(module, "register_hooks", None)
                if callable(register_hooks):
                    register_hooks(hook_bus)
            registry.register(provider)
            loaded.append(pid)
        except Exception as exc:
            if hook_bus is not None:
                hook_bus.restore(snapshot)
            registry._providers.pop(pid, None)
            logger.warning("external provider load failed: %s (%s)", pid, type(exc).__name__)
            continue
    return loaded
