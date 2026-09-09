"""Keys and settings, asked for once and kept locally.

Nothing is sent anywhere except the API it belongs to, and the file sits in
the repository directory rather than a home directory so it is obvious where
it lives and easy to delete.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config.json"


def load() -> Dict[str, Any]:
    if not CONFIG.exists():
        return {}
    try:
        return json.loads(CONFIG.read_text())
    except json.JSONDecodeError:
        return {}


def save(cfg: Dict[str, Any]) -> None:
    CONFIG.write_text(json.dumps(cfg, indent=2) + "\n")

    # Readable by the owner only. It holds API keys, and a repository directory
    # is exactly the kind of place that ends up shared.
    try:
        CONFIG.chmod(stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def get(key: str, default: Optional[str] = None) -> Optional[str]:
    """Config first, then the environment.

    The environment wins nothing here on purpose: if somebody has been through
    setup, that is the answer they gave, and quietly using a different key from
    the shell is the sort of thing that wastes an afternoon.
    """
    cfg = load()
    if key in cfg and cfg[key]:
        return str(cfg[key])
    return os.environ.get(key.upper(), default)


def put(key: str, value: Any) -> None:
    cfg = load()
    cfg[key] = value
    save(cfg)


def forget(key: str) -> None:
    cfg = load()
    cfg.pop(key, None)
    save(cfg)
