"""Frozen persisted identities: the compatibility baseline for refactors.

Existing libraries hold tens of thousands of cached and published audio files
addressed by these values, and durable jobs, releases, recordings and listener
state refer to them. They are compatibility contracts (see
docs/planning/reader-target-architecture.md, section 4). If one of these
assertions fails, the change has altered a persisted identity: restore the old
hash inputs and encoding instead of updating the literal, unless the change is
a deliberate, versioned migration with explicit reuse of older recordings.

No TTS, FFmpeg, network or real library is required.
"""
from copy import deepcopy
from types import SimpleNamespace

from ailectures.audio_status import render_target
from ailectures.core import canonical, digest, extract_text, lecture_revision, text_digest
from ailectures.jobs import JobStore
from ailectures.narration import TITLE_POLICY, speech_cache_key
from ailectures.packs import export_release, recording_id
from ailectures.production import GenerationManager
from ailectures.voice_profiles import profile_cache_key, revision_id
from dkvis.presentation import audio_library as reader
from dkvis.presentation.audio_metrics import AudioMetrics


MANUSCRIPT = """# Intervals and Échos

Reading notes stay outside the spoken region.

<!-- BEGIN SPOKEN LECTURE -->
# Intervals and Échos

Hear the interval. Then compare the **two** pitches, e.g. a fifth and a
fourth. Dr. Smith calls this *listening* — not merely counting.

A second paragraph asks: what changes? Nothing! The ratio 3:2 stays.
<!-- END SPOKEN LECTURE -->

Further reading follows.
"""

# Long enough to exercise multi-page and oversized-sentence pagination.
PAGINATION_TEXT = "\n\n".join([
    "Ordinary sentence. Dr. Smith explains it, e.g. with Fig. 3. " * 9,
    "A " + "very " * 160 + "long sentence without any terminal punctuation",
    "Short. Quoted “end.” Then (parenthetical.) more? Yes! " * 6,
    "Initials A. B. Smith and U.S. usage. vs. etc. finish here.",
])


def lecture_row():
    transcript = extract_text(MANUSCRIPT)
    row = dict(id="music:001000", namespace="music", title="Intervals and Échos",
               transcript=transcript, spoken_sha256=text_digest(transcript),
               source=MANUSCRIPT, metadata={"tags": ["music"]}, sources={},
               section="listening", kind="audio", recordings=[])
    row["revision"] = lecture_revision(row)
    return row


def legacy_spec(row):
    return {
        "row": deepcopy(row), "profile": "kokoro", "voice": "af_heart", "speed": 1.1,
        "configuration": {
            "settings": {"model": "kokoro", "voice": "af_heart", "endpoint": "http://tts.test/v1",
                         "reader_title_policy": TITLE_POLICY},
            "environment": {}, "reference": None,
        },
    }


def saved_profile():
    recipe = {"pipeline": "reader-render-profile-v1", "title_enabled": True,
              "reader": {"page_chars": 600},
              "config": {"model": "breeze-tts2", "voice": "narrator", "endpoint": "http://tts.test",
                         "display_name": "Narrator", "timeout_seconds": 30,
                         "observed_at": 12345}}
    return {"id": "narrator", "revision": revision_id(recipe), "recipe": recipe}


def saved_spec(row):
    profile = saved_profile()
    return {
        "row": deepcopy(row), "profile": profile["id"], "voice": "narrator", "speed": 1,
        "configuration": {"settings": deepcopy(profile["recipe"]["config"]), "environment": {},
                          "reference": None, "render_revision": profile["revision"]},
        "voice_profile": deepcopy(profile), "cache_epoch": "a" * 64,
    }


def page_engine(tmp_path, *, model, title_parts=None):
    """An engine carrying exactly the attributes the page cache key reads."""
    engine = object.__new__(reader.AudioLectureLibrary)
    engine.__dict__.update(
        cache=tmp_path, page_chars=600, profile="profile-a", cache_backend=None,
        endpoint="http://tts.test/v1", response_format="wav", request_settings={"seed": 1},
        language="en", pronunciation_replacements={"Échos": "echoes"}, output_format="ogg",
        render_revision=None, server_long_form=model == "breeze-tts2", speech_max_chars=140,
        speech_max_words=12, max_audio_seconds=12.0, max_speech_words_per_second=6.0,
        chunk_pause_seconds=0.1, title_handling=bool(title_parts), title_instruction_field="instruction",
        title_instruction=None, title_pause_before=0.25, title_pause_after=0.5,
        _page_delivery={}, _target_delivery={})
    settings = reader.SpeechSettings(model, "narrator", 1.0)
    if title_parts:
        engine._page_delivery[("000000", 0)] = ("Page text.", title_parts)
    return engine, settings


def observed(tmp_path):
    row = lecture_row()
    legacy, saved = legacy_spec(row), saved_spec(row)
    pages = reader.split_pages(PAGINATION_TEXT, max_chars=600)
    small_pages = reader.split_pages(PAGINATION_TEXT, max_chars=250)
    values = {
        "canonical": digest(canonical({"b": [1, 2.5, None], "a": "Échos — \U0001d11e"})),
        "transcript": digest(row["transcript"].encode()),
        "spoken_sha256": row["spoken_sha256"],
        "lecture_revision": row["revision"],
        "pagination_version": reader.PAGINATION_VERSION,
        "pages_600": digest(pages),
        "page_count_600": len(pages),
        "pages_250": digest(small_pages),
        "page_count_250": len(small_pages),
        "profile_revision": saved_profile()["revision"],
        "profile_cache_key": profile_cache_key(row["id"], saved_profile(), "e" * 64),
        "profile_cache_key_no_epoch": profile_cache_key(row["id"], saved_profile()),
        "speech_cache_key": speech_cache_key(row["id"], legacy["configuration"]),
        "legacy_cache_scope": JobStore.cache_scope(legacy),
        "saved_cache_scope": JobStore.cache_scope(saved),
        "legacy_job_id": render_target(legacy),
        "saved_job_id": render_target(saved),
        "legacy_variant": GenerationManager.variant(legacy),
        "legacy_variant_epoch": GenerationManager.variant({**legacy, "cache_epoch": "c" * 64}),
        "saved_variant": GenerationManager.variant(saved),
        "legacy_config_key": AudioMetrics.key(dict(
            profile="kokoro", endpoint="http://tts.test/v1", model="kokoro", voice="af_heart",
            speed=1.1, policy="legacy", request={})),
        "recording_id": recording_id({
            "variant": "narrator-a", "label": "Narrator", "spoken_sha256": row["spoken_sha256"],
            "recipe": "r" * 64, "pages": ["Hear the interval."], "complete": True,
            "segments": [{"index": 0, "path": "artifacts/narrator-a/music-001000/0000-x.ogg",
                          "sha256": "s" * 64, "duration": 1.5, "media_type": "audio/ogg"}],
            "generator": {"profile": "kokoro"}}),
    }
    for name, model, parts in [("page_key_kokoro", "kokoro", None),
                               ("page_key_breeze", "breeze-tts2", None),
                               ("page_key_breeze_title", "breeze-tts2",
                                ({"role": "title", "text": "Page"}, {"role": "body", "text": "text."}))]:
        engine, settings = page_engine(tmp_path, model=model, title_parts=parts)
        target, _, key = engine._target_from_text("000000", 0, settings, "Page text.")
        values[name] = key
        assert target == tmp_path / "000000" / f"000-{key}.ogg"
    pack = dict(id="music", title="Music", lectures={row["id"]: row},
                courses={"music:main": dict(id="music:main", title="Music", summary="Listen",
                                            lectures=[row["id"]])},
                relationships=[])
    values["source_release"] = export_release(pack, tmp_path / "release")["release"]
    return values


EXPECTED = {
    'canonical': '37e10c0f891310d65f3584ece71076757ab8b3e3c579e9dcb60745eb76a567f8',
    'transcript': '73fa09b9f47434475a369e78ad2cd487d550830c028b3a14b7ba1dec21070cb6',
    'spoken_sha256': '73fa09b9f47434475a369e78ad2cd487d550830c028b3a14b7ba1dec21070cb6',
    'lecture_revision': 'c94ac4a5ba68542c8f5ecbda195342c421c95ef5aecde5558ed55ceaacb89778',
    'pagination_version': 'sentence-aware-v2',
    'pages_600': 'f3b7297fd45afe6edab4ad25cdcd5dc5f0a47a2473666eb8dfe7da7d373065bb',
    'page_count_600': 4,
    'pages_250': '4d2a9e9438fe908f6c19f1b984ab9b7d4ccc9887f4d9a52985c7960b1ff9b5e2',
    'page_count_250': 9,
    'profile_revision': 'e359c87483ff434df865de081648d778d70eb09d318f862284cf42b1dbdeaa24',
    'profile_cache_key': '1e1470253725f753144997a4ab82af720384f3a378b03d0d245d79d3b4db9970',
    'profile_cache_key_no_epoch': '8a5087686fc9e329c4189270ebf3d539c4a0022c663c76888b13905c6c108588',
    'speech_cache_key': '794fea2f47f0566658d9e7e4843a444ea8add73fa54a0155de077c9df3c8053b',
    'legacy_cache_scope': '0c66ddf01bb41d7e690349fcc8b0890a1e9120927a0c5d6fdca25ba51cc3851d',
    'saved_cache_scope': '673bb5e8af8838d4230a6d296b6f7f24f8e111e22192b21d16ca32d214ea2628',
    'legacy_job_id': '58aeffd7c4d2e3a1bb648232c913ceb320b9c7e104ada2c6baf11fad60e28f3c',
    'saved_job_id': 'c04ade54705e316a503e248274185fa786d43a53933f66ef427eb618a25e6a57',
    'legacy_variant': 'narrator-a0b33101479ef37a',
    'legacy_variant_epoch': 'narrator-fb198fc9e47071e2',
    'saved_variant': 'profile-2c0bd2df6d900bc74983',
    'legacy_config_key': '5f8d62cb035bf7b35c344bd0acfaf33d53a7718da28e90c03c7a3ce34c400636',
    'recording_id': 'f6fec341f802ec50cf08c52dfeac7cbd858c8181660a9cd092569952cb6eb20a',
    'page_key_kokoro': '070364f3176bf54f440abda2142bfc0cb34353cf1e831a72aeafb8a7e9ac8bc8',
    'page_key_breeze': '5ae9b835957cc4c8a015041c72b25bf57cfa0ca036d91e5c729c79019d878be6',
    'page_key_breeze_title': '67c04bd32b83d854422ea151e997af2782f0ebe15395ad32ee77487aa4c85827',
    'source_release': 'c865661e0b4bfc17b119442e5ee5845dfc1c96e8c94ec18fab0de7bef08c7260',
}


def test_persisted_identities_are_unchanged(tmp_path):
    assert observed(tmp_path) == EXPECTED


def test_existing_job_ids_are_reused_for_the_same_render_target(tmp_path):
    """Jobs created before render-target IDs keep their durable identity."""
    row = lecture_row()
    store = JobStore(tmp_path)
    old_id = digest({"lecture": row["id"], "revision": row["revision"], "format": "older"})
    assert store.enqueue([(old_id, legacy_spec(row))]) == [old_id]
    edited = {**deepcopy(row), "title": "Renamed"}
    edited["revision"] = lecture_revision(edited)
    spec = legacy_spec(edited)
    assert store.enqueue([(render_target(spec), spec)]) == [old_id]
    assert [job["id"] for job in store.list()] == [old_id]


def test_metadata_only_edit_keeps_spoken_and_job_identity():
    row = lecture_row()
    edited = {**deepcopy(row), "title": "Renamed", "metadata": {"tags": ["other"]}}
    edited["revision"] = lecture_revision(edited)
    assert edited["revision"] != row["revision"]
    assert edited["spoken_sha256"] == row["spoken_sha256"]
    # The frozen row carries the new revision, but the render target ignores it.
    assert render_target(legacy_spec(edited)) == render_target(legacy_spec(row))
    assert render_target(saved_spec(edited)) == render_target(saved_spec(row))


def test_spoken_edit_changes_job_identity():
    row = lecture_row()
    transcript = row["transcript"].replace("fifth", "sixth")
    edited = {**deepcopy(row), "transcript": transcript, "spoken_sha256": text_digest(transcript)}
    assert render_target(legacy_spec(edited)) != render_target(legacy_spec(row))
    assert render_target(saved_spec(edited)) != render_target(saved_spec(row))


def test_operational_profile_fields_do_not_change_revision():
    profile = saved_profile()
    moved = deepcopy(profile["recipe"])
    moved["config"].update(endpoint="http://elsewhere.test", display_name="Renamed",
                           timeout_seconds=99, observed_at=999)
    assert revision_id(moved) == profile["revision"]
    moved["config"]["voice"] = "other"
    assert revision_id(moved) != profile["revision"]


def test_render_speed_is_part_of_legacy_identity():
    row = lecture_row()
    assert render_target({**legacy_spec(row), "speed": 1.0}) != render_target(legacy_spec(row))


def test_page_key_ignores_nothing_that_is_spoken(tmp_path):
    engine, settings = page_engine(tmp_path, model="kokoro")
    _, _, key = engine._target_from_text("000000", 0, settings, "Page text.")
    assert engine._target_from_text("000000", 1, settings, "Page text.")[2] != key
    assert engine._target_from_text("000000", 0, settings, "Page text!")[2] != key
    engine.page_chars = 700
    assert engine._target_from_text("000000", 0, settings, "Page text.")[2] != key


def generate_expected(directory):  # pragma: no cover - maintenance helper
    """Print the current values; use only when deliberately adding a field."""
    import pprint
    from pathlib import Path
    pprint.pprint(observed(Path(directory)), sort_dicts=False, width=110)


if __name__ == "__main__":  # pragma: no cover
    import tempfile
    with tempfile.TemporaryDirectory() as directory:
        generate_expected(directory)
