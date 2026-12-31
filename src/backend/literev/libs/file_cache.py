"""Results kept in files: embeddings, cut texts, answers, scores."""

from __future__ import annotations

import os
import tempfile

from hashlib import sha256
from pathlib import Path
from typing import Any

import joblib


class FileCache:
    """One joblib file per key, named by the key's SHA-256."""

    def __init__(self, target_dir: Path) -> None:
        self.target_dir = target_dir
        self.target_dir.mkdir(parents=True, exist_ok=True)

    def path(self, key: str) -> Path:
        """The file of ``key``."""
        return self.target_dir / f"{sha256(key.encode()).hexdigest()}.pkl"

    def load(self, key: str) -> Any:
        """What was saved under ``key``; ``None`` when nothing was."""
        path = self.path(key)
        return joblib.load(path) if path.exists() else None

    def save(self, key: str, data: Any) -> None:
        """Save ``data`` under ``key``: written aside, then renamed, so that
        another thread or process never reads half a file."""
        handle, name = tempfile.mkstemp(dir=self.target_dir, suffix=".tmp")
        os.close(handle)
        try:
            joblib.dump(data, name)
            os.replace(name, self.path(key))
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise
