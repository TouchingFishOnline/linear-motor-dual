# -*- coding: utf-8 -*-
"""Filesystem artifact writers for the linear motor provider."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict

from axis_models import AxisExecutionRecord, AxisSnapshot, StructuredAxisEvent, model_to_data


class ArtifactStore:
    """Writes snapshots, execution records, and events to disk."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "snapshots").mkdir(parents=True, exist_ok=True)
        (self.root / "executions").mkdir(parents=True, exist_ok=True)
        (self.root / "events").mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write_snapshot(self, request_id: str, stage: str, snapshot: AxisSnapshot) -> str:
        return self._write_json(
            relative_path=Path("snapshots") / f"{self._slug(stage)}_{self._slug(request_id)}.json",
            payload=model_to_data(snapshot),
        )

    def write_execution_record(self, execution_id: str, record: AxisExecutionRecord) -> str:
        return self._write_json(
            relative_path=Path("executions") / f"{self._slug(execution_id)}.json",
            payload=model_to_data(record),
        )

    def append_event(self, event: StructuredAxisEvent) -> str:
        relative_path = Path("events") / "structured_events.jsonl"
        absolute_path = self.root / relative_path
        with self._lock:
            with absolute_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(model_to_data(event), ensure_ascii=False))
                handle.write("\n")
        return relative_path.as_posix()

    def _write_json(self, relative_path: Path, payload: Dict[str, Any]) -> str:
        absolute_path = self.root / relative_path
        absolute_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            with absolute_path.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
        return relative_path.as_posix()

    @staticmethod
    def _slug(value: str) -> str:
        safe_chars = []
        for char in value:
            safe_chars.append(char if char.isalnum() or char in {"-", "_"} else "_")
        return "".join(safe_chars)
