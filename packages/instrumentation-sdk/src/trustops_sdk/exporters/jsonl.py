"""JSONL file exporter for offline trace replay and debugging."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class JsonlTraceExporter:
    """Appends redacted trace envelopes to a JSON Lines file."""

    def __init__(self, output_path: str | Path) -> None:
        self.output_path = Path(output_path)

    def export_trace(self, trace_envelope: dict[str, Any]) -> Path:
        """Append one trace envelope as a single UTF-8 JSON line."""
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(trace_envelope, ensure_ascii=False, separators=(",", ":"))
        with self.output_path.open("a", encoding="utf-8") as handle:
            handle.write(serialized + "\n")
        return self.output_path
