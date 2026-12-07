"""Find unusable audio blocks in the library's current recordings."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import math
import re
import shutil
import subprocess

from .core import contained, digest, file_digest


SILENCE_DBFS = -55
REPAIR_CACHE_PREFIX = "audio-repair-"


def signal_problem(path):
    """Decode the entire first audio stream and check its aggregate RMS."""
    try:
        result = subprocess.run(
            ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-v", "info",
             "-xerror", "-threads", "1", "-filter_threads", "1", "-i", str(path),
             "-map", "0:a:0", "-af",
             "astats=measure_perchannel=none:measure_overall=RMS_level+Number_of_samples",
             "-f", "null", "-"],
            capture_output=True, text=True, errors="replace", timeout=60,
        )
    except subprocess.TimeoutExpired:
        return {"issue": "decoder_timeout"}
    if result.returncode:
        return {"issue": "decode_error", "detail": result.stderr.splitlines()[-1][:250] if result.stderr else "FFmpeg failed"}
    samples = re.search(r"Number of samples: (\d+)", result.stderr)
    rms = re.search(r"RMS level dB: (\S+)", result.stderr)
    if not samples or not int(samples[1]) or not rms:
        return {"issue": "no_audio_samples"}
    level = float(rms[1])
    if level == float("-inf"):
        return {"issue": "silent", "rms_dbfs": None}
    if not math.isfinite(level):
        return {"issue": "invalid_signal"}
    if level <= SILENCE_DBFS:
        return {"issue": "near_silent", "rms_dbfs": round(level, 2)}
    return None


def check_block(file_key):
    directory, relative, expected = file_key
    try:
        path = contained(directory, relative)
        if file_digest(path) != expected:
            return {"issue": "checksum_mismatch"}
    except FileNotFoundError:
        return {"issue": "missing"}
    except (OSError, ValueError) as exc:
        return {"issue": "unreadable", "detail": str(exc)}
    return signal_problem(path)


def audit_audio(library, lectures=(), *, recording_id=None, workers=4, report_progress=None, cancelled=None):
    if not shutil.which("ffmpeg"):
        raise ValueError("Audio audit requires FFmpeg on PATH")
    if not 1 <= workers <= 16:
        raise ValueError("Set --workers between 1 and 16")
    snapshot = library.snapshot(copy=False)
    rows = snapshot["lectures"]
    keys = sorted({snapshot["aliases"].get(key, key) for key in lectures}) if lectures else sorted(rows)
    releases = {pack["release"]: pack["id"] for pack in snapshot["packs"] if not pack.get("source")}
    blocks = defaultdict(list)
    for key in keys:
        for recording in rows[key]["recordings"]:
            if recording_id is not None and recording["id"] != recording_id:
                continue
            release = recording["_release"]
            directory = library.store.packs / releases[release] / release
            generator = recording.get("generator", {})
            for segment in recording["segments"]:
                relative = segment["path"]
                blocks[directory, relative, segment["sha256"]].append({
                    "lecture": key, "recording": recording["id"], "release": release,
                    "spoken_sha256": rows[key]["spoken_sha256"], "variant": recording["variant"],
                    "label": recording["label"], "profile": generator.get("profile"),
                    "repairable": bool(generator.get("profile") and generator.get("profile_revision")
                                       and releases[release] == "audio-" + digest(key)[:24]),
                    "profile_revision": generator.get("profile_revision"),
                    "block": segment["index"], "path": str((directory / relative).relative_to(library.store.root)),
                })

    if recording_id is not None and not blocks:
        raise ValueError("The selected recording has no current published blocks")
    total = len(blocks)
    if report_progress is not None:
        report_progress(0, total)
    findings = []
    checked = 0
    with ThreadPoolExecutor(max_workers=workers) as executor:
        # Bound in-flight decoder work, including when the server shuts down.
        keys = list(blocks)
        for offset in range(0, len(keys), workers * 2):
            if cancelled is not None and cancelled():
                break
            batch = keys[offset:offset + workers * 2]
            for key, problem in zip(batch, executor.map(check_block, batch)):
                checked += 1
                if problem:
                    findings.extend({**owner, **problem} for owner in blocks[key])
                if report_progress is not None:
                    report_progress(checked, total)
    return {"files_checked": checked, "files_total": total, "threshold_dbfs": SILENCE_DBFS,
            "cancelled": checked < total, "findings": findings}


def repairable_recording(snapshot, lecture, recording_id, release=None):
    """Only current reader-managed media with a saved rendering recipe.

    Imported recordings are not silently overwritten, even if they have a
    familiar profile label. A changed recording must be explicitly reselected.
    """
    row = snapshot["lectures"][lecture]
    recording = next((rec for rec in row["recordings"] if rec["id"] == recording_id
                      and (release is None or rec["_release"] == release)), None)
    if recording is None:
        raise ValueError("The recording changed; reopen the current recording")
    generator = recording.get("generator", {})
    pack = next((p for p in snapshot["packs"] if p["release"] == recording["_release"]), {})
    if not generator.get("profile_revision") or not generator.get("profile"):
        raise ValueError("No saved rendering recipe for this recording")
    if pack.get("kind") != "media" or pack.get("id") != "audio-" + digest(lecture)[:24]:
        raise ValueError("This recording is managed by an installed pack")
    return recording


def queue_repairs(manager, findings):
    """Queue only flagged blocks; never invalidate a whole profile cache."""
    snapshot = manager.library.snapshot(copy=False)
    queued, skipped = [], []
    groups = defaultdict(set)
    for item in findings:
        groups[item["lecture"], item["recording"], item["release"]].add(item["block"])
    for (lecture, recording_id, release), blocks in groups.items():
        report = {"lecture": lecture, "recording": recording_id, "release": release,
                  "blocks": sorted(blocks)}
        try:
            recording = repairable_recording(snapshot, lecture, recording_id, release)
            job_id = manager.queue_saved_repair(lecture, recording, blocks=sorted(blocks), snapshot=snapshot)
            queued.append({**report, "job": job_id})
        except (KeyError, ValueError) as exc:
            skipped.append({**report, "reason": str(exc)})
    return {"queued": queued, "skipped": skipped}
