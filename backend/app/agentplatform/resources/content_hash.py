"""The single canonical JSON content hash for database-backed resource content."""

from __future__ import annotations

import hashlib
import json


def canonical_json_hash(content: dict) -> str:
    """Hash one content mapping with the canonical JSON encoding.

    ``json.dumps`` with ``ensure_ascii=False``, compact separators, and sorted
    keys is the historical encoding shared by database draft/version hashing
    and bundled seed hashing. The digest contract is observable (persisted
    ``content_hash`` values and reconciliation), so it must not drift.
    """
    canonical = json.dumps(content, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    return hashlib.sha256(canonical).hexdigest()


__all__ = ["canonical_json_hash"]
