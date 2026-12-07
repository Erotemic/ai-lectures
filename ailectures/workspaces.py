"""Explicit identity of a library root: the official library or a custom workspace.

The kind is recorded in ``state/workspace.json`` by the authority that owns the
root (the server for each workspace it serves; saving a custom reading). Lifecycle
policies that only make sense in one workspace, such as collecting discarded
custom readings, read this marker instead of inferring ownership from pack
namespaces: a custom reading exported and installed in the official library is
official content there. An unmarked root is treated as official, which keeps the
conservative official retention rules.
"""
from __future__ import annotations

from pathlib import Path

from .core import read_json, write_json_durable

OFFICIAL = "official"
CUSTOM_READER = "custom-reader"
KINDS = {OFFICIAL, CUSTOM_READER}


def _marker(root):
    return Path(root) / "state" / "workspace.json"


def workspace_kind(root):
    try:
        kind = read_json(_marker(root)).get("kind")
    except FileNotFoundError:
        return OFFICIAL
    if kind not in KINDS:
        raise ValueError(f"Unknown workspace kind in {_marker(root)}")
    return kind


def mark_workspace(root, kind):
    """Record ``kind``; refuse to reinterpret a root marked as the other kind."""
    if kind not in KINDS:
        raise ValueError("Unknown workspace kind")
    marker = _marker(root)
    if marker.is_file():
        current = workspace_kind(root)
        if current != kind:
            raise ValueError(f"{Path(root)} is a {current} workspace, not {kind}")
        return
    write_json_durable(marker, {"kind": kind, "schema_version": 1})
