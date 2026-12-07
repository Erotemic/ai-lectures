"""Server-owned pasted text as immutable draft packs in a separate library root.

The active pack selection is the history index. No parallel transcript, job,
recording or progress store is needed. Export uses the ordinary pack exporter.
"""
from datetime import datetime, timezone
from pathlib import Path
import re
import tempfile
import time
from uuid import uuid4

from .audio_status import published_status
from .core import digest, lecture_revision, text_digest
from .maintenance import media_operation
from .packs import export_release

DRAFT_NAMESPACE = re.compile(r"custom-reader-[0-9a-f]{32}")
MAX_TEXT_BYTES = 2 * 1024 * 1024


def draft_pack_id(row):
    namespace = row.get("namespace", "")
    if (DRAFT_NAMESPACE.fullmatch(namespace)
            and row.get("id") == namespace + ":000000"
            and row.get("source_format") == "plain-text"
            and row.get("metadata", {}).get("custom_reader")):
        return namespace
    return None


def is_draft(row):
    pack_id = draft_pack_id(row)
    return bool(pack_id and row.get("origin", {}).get("pack") == pack_id)


def workspace_root(official_root, configured=None):
    """Never share a directory tree with the official library."""
    official = Path(official_root).resolve()
    root = Path(configured).resolve() if configured else official.with_name(official.name + "-custom-reader")
    if root.is_relative_to(official) or official.is_relative_to(root):
        raise ValueError("Custom reader root must be separate from the official library root")
    return root


def history(library):
    from .jobs import JobStore

    active = {}
    if (library.store.state / "production.sqlite3").exists():
        for job in JobStore(library.store.state).active_audio():
            active.setdefault((job["lecture_id"], job["spoken_sha256"]), []).append(job)
    rows = []
    for row in library.snapshot(copy=False)["lectures"].values():
        if not is_draft(row):
            continue
        words = len(row["transcript"].split())
        status = published_status(row)
        rows.append(dict(id=row["id"], pack_id=draft_pack_id(row), title=row["title"],
                         created_at=row["metadata"]["custom_reader"]["created_at"],
                         words=words, estimated_minutes=round(words / 145, 1),
                         complete=status["availability"] == "complete",
                         recordings=len(status["narrations"]),
                         partial=status["availability"] == "partial", audio_status=status,
                         active_jobs=len(active.get((row["id"], row["spoken_sha256"]), []))))
    return sorted(rows, key=lambda row: (row["created_at"], row["id"]), reverse=True)


@media_operation
def create_draft(library, text, title=None):
    if not isinstance(text, str):
        raise ValueError("Paste some plain text")
    # The speech engine uses stripped transcripts. Preserve internal whitespace,
    # punctuation and markup literally, rather than interpreting Markdown.
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text or "\x00" in text:
        raise ValueError("Paste nonempty text without NUL characters")
    try:
        size = len(text.encode("utf-8"))
    except UnicodeError as exc:
        raise ValueError("Text must be valid Unicode") from exc
    if size > MAX_TEXT_BYTES:
        raise ValueError("Pasted text exceeds the 2 MiB limit; split it into smaller readings")
    if title is not None and not isinstance(title, str):
        raise ValueError("Title must be text")
    title = " ".join((title or "").split())
    if len(title) > 200:
        raise ValueError("Title must be at most 200 characters")
    if not title:
        first = " ".join(text.splitlines()[0].split())
        title = first[:100].rstrip() + ("…" if len(first) > 100 else "")
    from .workspaces import CUSTOM_READER, mark_workspace

    mark_workspace(library.store.root, CUSTOM_READER)
    namespace = "custom-reader-" + uuid4().hex
    key = namespace + ":000000"
    row = dict(id=key, namespace=namespace, title=title, kind="audio",
               source_format="plain-text", source=text, transcript=text,
               spoken_sha256=text_digest(text), recordings=[], sources={},
               section="", metadata={"custom_reader": {
                   "created_at": datetime.now(timezone.utc).isoformat()},
                   "categories": ["Custom reader"]})
    row["revision"] = lecture_revision(row)
    pack = dict(id=namespace, title=title, lectures={key: row}, courses={}, relationships=[])
    with tempfile.TemporaryDirectory(prefix=".custom-reader-", dir=library.store.root) as temporary:
        release = Path(temporary) / "release"
        export_release(pack, release)
        library.store.install(release)
    return {"id": key, "pack_id": namespace, "title": title}


DISCARDS = """CREATE TABLE IF NOT EXISTS custom_discards (
    lecture_id TEXT PRIMARY KEY, pack_id TEXT NOT NULL, media_pack_id TEXT NOT NULL,
    discarded_at REAL NOT NULL)"""


@media_operation
def discard_draft(library, lecture_id):
    from .workspaces import CUSTOM_READER, workspace_kind

    if workspace_kind(library.store.root) != CUSTOM_READER:
        raise ValueError("Readings can only be discarded in the custom reader workspace")
    row = library.snapshot(copy=False)["lectures"].get(lecture_id)
    if not row or not is_draft(row):
        raise KeyError("No active custom reader draft with this identity")
    # Disable both selections in one transaction. Draft audio releases require
    # the source release, so concurrent publication cannot resurrect a draft.
    pack_id, media_pack_id = draft_pack_id(row), "audio-" + digest(lecture_id)[:24]
    library.store.remove_many([pack_id, media_pack_id])
    # Explicit discard intent and time: the only basis for later collection.
    # If this is interrupted, the reading is simply retained.
    with library.store.connect() as db:
        db.execute(DISCARDS)
        db.execute("INSERT OR REPLACE INTO custom_discards VALUES (?,?,?,?)",
                   (lecture_id, pack_id, media_pack_id, time.time()))
    return {"id": lecture_id, "discarded": True}


def media_dependencies(row):
    """The draft source and its generated media share one lifecycle.

    Ordinary portable exports already include source and need no dependency.
    """
    if not is_draft(row):
        return {}
    origin = row["origin"]
    return {draft_pack_id(row): origin.get("pack_release", origin["release"])}
