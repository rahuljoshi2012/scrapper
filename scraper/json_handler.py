"""
scraper/json_handler.py
-----------------------
Handles JSON serialisation, validation, and persistence.

Design goals:
- Never invent or infer data — missing fields stay as ``None`` / ``null``.
- Validate JSON round-trips before writing to disk.
- One JSON file per page + one combined file per domain.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional


class JsonHandler:
    """
    Serialises extracted page data to disk with validation.

    Parameters
    ----------
    json_dir:
        Directory where per-page JSON files are written.
    logger:
        Logger instance.
    """

    def __init__(self, json_dir: Path, logger: Optional[logging.Logger] = None) -> None:
        self.json_dir = json_dir
        self.json_dir.mkdir(parents=True, exist_ok=True)
        self.logger = logger or logging.getLogger(__name__)

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def save_page(self, filename: str, data: dict[str, Any]) -> Optional[Path]:
        """
        Validate *data* and write it to ``<json_dir>/<filename>.json``.

        Returns the :class:`~pathlib.Path` of the written file, or ``None``
        if validation failed.

        Parameters
        ----------
        filename:
            Stem of the output file (no extension).
        data:
            Extracted page data dict.
        """
        validated = self._validate(data)
        if validated is None:
            self.logger.error("JSON validation failed for '%s' — skipping write.", filename)
            return None

        out_path = self.json_dir / f"{filename}.json"
        try:
            out_path.write_text(
                json.dumps(validated, ensure_ascii=False, indent=2, default=self._json_default),
                encoding="utf-8",
            )
            self.logger.debug("Saved JSON → %s", out_path)
            return out_path
        except OSError as exc:
            self.logger.error("Could not write %s: %s", out_path, exc)
            return None

    def save_combined(self, output_path: Path, pages: list[dict[str, Any]]) -> Optional[Path]:
        """
        Validate and write a combined JSON file for all pages of a domain.

        Parameters
        ----------
        output_path:
            Full path (including filename) for the combined file.
        pages:
            List of per-page data dicts.
        """
        payload: dict[str, Any] = {
            "total_pages": len(pages),
            "pages": pages,
        }

        validated = self._validate(payload)
        if validated is None:
            self.logger.error("Combined JSON validation failed — skipping write.")
            return None

        output_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            output_path.write_text(
                json.dumps(validated, ensure_ascii=False, indent=2, default=self._json_default),
                encoding="utf-8",
            )
            self.logger.info("Saved combined JSON → %s", output_path)
            return output_path
        except OSError as exc:
            self.logger.error("Could not write %s: %s", output_path, exc)
            return None

    # ------------------------------------------------------------------ #
    # Validation
    # ------------------------------------------------------------------ #

    def _validate(self, data: Any) -> Optional[Any]:
        """
        Serialise *data* to a JSON string, then parse it back.

        This round-trip guarantees the object is fully JSON-serialisable and
        that no non-JSON types (e.g. sets, custom objects) sneak in.

        Returns the round-tripped object, or ``None`` on failure.
        """
        try:
            serialised = json.dumps(data, ensure_ascii=False, default=self._json_default)
            return json.loads(serialised)
        except (TypeError, ValueError) as exc:
            self.logger.error("JSON validation error: %s", exc)
            return None

    @staticmethod
    def _json_default(obj: Any) -> Any:
        """
        Fallback serialiser for types that ``json.dumps`` can't handle by
        default.  Converts sets to sorted lists; everything else becomes
        its string representation so we never crash.
        """
        if isinstance(obj, set):
            return sorted(obj)
        return str(obj)
