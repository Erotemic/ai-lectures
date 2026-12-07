"""The read-only integrity audit: findings, identity comparison, no writes."""
import json
import os

from ailectures.__main__ import main
from ailectures.integrity_audit import audit_library
from ailectures.core import read_json, write_json_durable
from ailectures.reclaim import apply_reclaim, plan_reclaim
from test_storage_reclaim import PACK_ID, old_style_library


def tree_state(root):
    """Every path with its size, mtime and inode: any write would change it."""
    return sorted((str(p.relative_to(root)), s.st_size, s.st_mtime_ns, s.st_ino)
                  for p in [root, *root.rglob("*")] for s in [p.lstat()])


def test_audit_reports_a_clean_reclaimed_library_without_writing(tmp_path):
    store, releases, _orphan = old_style_library(tmp_path)
    before = audit_library(store.root)
    plan = plan_reclaim(store)
    apply_reclaim(store, plan["plan_id"])
    untouched = tree_state(store.root)
    report = audit_library(store.root, baseline=before)
    assert tree_state(store.root) == untouched
    assert report["releases"]["failures"] == [] and report["releases"]["missing_directories"] == []
    assert report["releases"]["cached_validation_accepts_but_direct_rejects"] == []
    assert report["identity"]["differences"] == {}
    assert report["removed_staging"]["directories"] == 2
    assert report["removed_staging"]["outcomes"] == {"removed": 2}
    assert report["removed_staging"]["byte_total_mismatches"] == []
    assert report["usage"]["allocated_bytes"] < before["usage"]["allocated_bytes"]
    assert str(tmp_path) not in json.dumps(report)  # Portable: paths are root-relative.


def test_audit_finds_damage_that_cached_validation_would_accept(tmp_path):
    store, releases, _orphan = old_style_library(tmp_path)
    damaged = store.packs / PACK_ID / releases[1] / "artifacts/narrator-a/000.wav"
    stat = damaged.stat()
    data = bytearray(damaged.read_bytes())
    data[-1] ^= 0xFF
    with damaged.open("r+b") as stream:
        stream.write(bytes(data))
    os.utime(damaged, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    report = audit_library(store.root)
    assert [item["release"] for item in report["releases"]["failures"]] == [releases[1]]
    assert report["releases"]["cached_validation_accepts_but_direct_rejects"] == [releases[1]]


def test_cli_writes_only_its_output(tmp_path, capsys):
    store, _releases, _orphan = old_style_library(tmp_path)
    untouched = tree_state(store.root)
    output = tmp_path / "evidence.json"
    assert main(["--library", str(store.root), "integrity-audit", "--output", str(output)]) in (None, 0)
    assert tree_state(store.root) == untouched
    assert json.loads(output.read_text())["schema"] == "library-integrity-audit-v2"
    assert json.loads(capsys.readouterr().out)["releases"]["failures"] == 0


def test_audit_reports_actual_outcomes_once_across_reapplication(tmp_path):
    store, _releases, _orphan = old_style_library(tmp_path)
    plan = plan_reclaim(store)
    kept, removed = sorted(item["path"] for item in plan["operations"]["staging"])
    (store.root / kept / "added-after-preview.txt").write_text("unique")
    apply_reclaim(store, plan["plan_id"])
    for _application in range(2):
        staging = audit_library(store.root)["removed_staging"]
        assert staging["directories"] == 1 and [r["path"] for r in staging["records"]] == [removed]
        assert staging["outcomes"] == {"removed": 1, "skipped": 1}
        assert [(r["path"], r["state"], r["present_now"]) for r in staging["not_removed"]] == [(kept, "skipped", True)]
        apply_reclaim(store, plan["plan_id"])  # A repeated application changes nothing.
    assert (store.root / kept / "added-after-preview.txt").read_text() == "unique"


def test_audit_reads_historical_v1_receipts(tmp_path):
    store, _releases, _orphan = old_style_library(tmp_path)
    plan = plan_reclaim(store)
    receipt = apply_reclaim(store, plan["plan_id"])
    journal = store.state / "reclaim-receipts" / f"{receipt['id']}.json"
    v1 = {k: v for k, v in read_json(journal).items() if k not in ("staging", "phase", "uncertified")}
    write_json_durable(journal, v1)  # The shape written before per-path records.
    staging = audit_library(store.root)["removed_staging"]
    assert staging["outcomes"] == {"removed": 2}
    assert all(r["basis"].startswith("v1") for r in staging["records"])
    write_json_durable(journal, dict(v1, removed_staging=1))  # Count disagrees with the plan.
    staging = audit_library(store.root)["removed_staging"]
    assert staging["directories"] == 0 and staging["outcomes"] == {"unattributed": 2}
