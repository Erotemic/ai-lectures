"""Decode real audio bytes and exercise regeneration through the durable queue."""

from array import array
import math
import shutil
import wave

import pytest

from ailectures.audio_audit import audit_audio, queue_repairs, signal_problem
from test_production_recovery import finished, manager_for, setup_library
from test_saved_voice_profiles import catalog_profile


pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="Audio audit needs FFmpeg")


def write_tone(path, amplitude):
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        samples = array("h", (round(amplitude * math.sin(i * math.tau * 440 / 8000)) for i in range(8000)))
        stream.writeframes(samples.tobytes())


def test_signal_check_distinguishes_audible_quiet_and_invalid_files(tmp_path):
    audible, quiet, corrupt = [tmp_path / f"{name}.wav" for name in ("audible", "quiet", "corrupt")]
    write_tone(audible, 5000)
    write_tone(quiet, 12)
    corrupt.write_bytes(b"RIFF" * 1024)

    assert signal_problem(audible) is None
    assert signal_problem(quiet)["issue"] == "near_silent"
    assert signal_problem(corrupt)["issue"] == "decode_error"


def test_repair_bypasses_silent_cache_and_publishes_only_audible_audio(tmp_path, monkeypatch):
    library, _, _, silent, config = setup_library(tmp_path, monkeypatch)
    audible = tmp_path / "audible.wav"
    write_tone(audible, 5000)
    source = silent

    def sender(text, settings, dest):
        shutil.copyfile(source, dest)

    manager = manager_for(library, config, sender)
    lecture = "music:001000"
    try:
        _, profile = catalog_profile(manager)
        original_job = manager.prepare_saved([lecture], profile["id"])[0]
        original = finished(manager, original_job["id"])["published"]
        scan = audit_audio(library, [lecture])
        assert scan["files_checked"] == 1
        finding, = scan["findings"]
        assert finding["issue"] == "silent" and finding["block"] == 0
        assert finding["release"] == original

        repair, = queue_repairs(manager, [finding])["queued"]
        assert repair["job"] != original_job["id"]
        assert queue_repairs(manager, [finding])["skipped"]
        assert finished(manager, repair["job"])["state"] == "failed"
        assert library.snapshot()["lectures"][lecture]["recordings"][0]["_release"] == original

        source = audible
        retry, = queue_repairs(manager, [finding])["queued"]
        replacement = finished(manager, retry["job"])["published"]
        assert replacement and replacement != original
        assert not audit_audio(library, [lecture])["findings"]
        original_file, _ = library.store.media_file(original, finding["recording"], 0)
        assert signal_problem(original_file)["issue"] == "silent"
    finally:
        manager.close()


def test_single_clip_repair_preserves_other_clips_and_normal_cache(tmp_path, monkeypatch):
    from copy import deepcopy
    from ailectures.core import file_digest
    from ailectures.voice_profiles import profile_cache_key

    text = '\n\n'.join((f'Passage {index} gives an example. ' * 8).strip() for index in range(3))
    library, _, _, _, config = setup_library(tmp_path, monkeypatch, text=text)
    original_tone, new_tone = tmp_path / 'first.wav', tmp_path / 'new.wav'
    write_tone(original_tone, 5000)
    write_tone(new_tone, 9000)
    source = original_tone
    calls = []

    def sender(text, settings, dest):
        calls.append(text)
        shutil.copyfile(source, dest)

    manager = manager_for(library, config, sender)
    lecture = 'music:001000'
    try:
        _, profile = catalog_profile(manager)
        normal = manager.prepare_saved([lecture], profile['id'])[0]
        finished(manager, normal['id'])
        row = library.snapshot()['lectures'][lecture]
        base, = row['recordings']
        assert len(base['segments']) >= 2
        frozen = deepcopy(base)
        calls.clear()
        source = new_tone
        spec = manager.jobs.get(normal['id'])['specification']
        epoch = manager.jobs.cache_epoch(manager.jobs.cache_scope(spec))
        cache = manager._saved_cache_key(spec)
        assert cache == profile_cache_key(lecture, spec['voice_profile'], epoch)
        result = manager.repair_blocks(lecture, base['id'], [1], spoken_sha256=row['spoken_sha256'])
        assert result['requested_blocks'] == [1]
        assert result['repair']['seed'] is None  # Kokoro does not declare seed support.
        assert finished(manager, result['id'])['state'] == 'ready'
        repaired, = library.snapshot()['lectures'][lecture]['recordings']
        assert len(calls) == 1
        assert repaired['id'] != base['id'] and repaired['recipe'] == base['recipe']
        assert repaired['pages'] == base['pages'] and repaired['complete']
        assert repaired['segments'][1]['sha256'] == file_digest(new_tone)
        for segment in repaired['segments']:
            index = segment['index']
            if index != 1:
                assert segment == frozen['segments'][index]
                old_file, _ = library.store.media_file(base['_release'], base['id'], index)
                new_file, _ = library.store.media_file(repaired['_release'], repaired['id'], index)
                assert old_file.stat().st_ino == new_file.stat().st_ino
        old_clip, _ = library.store.media_file(base['_release'], base['id'], 1)
        assert file_digest(old_clip) == base['segments'][1]['sha256']
        assert manager.jobs.cache_epoch(manager.jobs.cache_scope(spec)) == epoch
        assert manager._saved_cache_key(spec) == cache
        assert manager._saved_cache_key(manager.jobs.get(result['id'])['specification']) != cache
        # A subsequent ordinary job may observe the old cache, but it cannot
        # overwrite the explicitly repaired clip.
        manager.jobs.enqueue([(normal['id'], spec)], requeue_ready=True)
        assert finished(manager, normal['id'])['state'] == 'ready'
        assert len(calls) == 1
        assert library.snapshot()['lectures'][lecture]['recordings'][0]['id'] == repaired['id']
        with pytest.raises(ValueError, match='recording changed'):
            manager.repair_blocks(lecture, base['id'], [1], spoken_sha256=row['spoken_sha256'])
        with pytest.raises(ValueError, match='published audio blocks'):
            manager.repair_blocks(lecture, repaired['id'], [10000], spoken_sha256=row['spoken_sha256'])
    finally:
        manager.close()


def test_repair_seed_and_frozen_recipe(tmp_path, monkeypatch):
    from dkvis.presentation.audio_library import AudioLectureLibrary
    from ailectures.production import GenerationManager

    library, _, _, _, config = setup_library(tmp_path, monkeypatch)
    # A backend with a configured seed, without relying on a live TTS service.
    config.write_text(config.read_text() + '\n[profiles.test.request]\nseed=123\n')
    tone = tmp_path / 'tone.wav'
    write_tone(tone, 5000)
    seeds = []

    def factory(**options):
        engine = None
        def sender(text, settings, dest):
            seeds.append(engine.request_settings.get('seed'))
            shutil.copyfile(tone, dest)
        engine = AudioLectureLibrary(**options, sender=sender)
        return engine

    manager = GenerationManager(library, config=config, engine_factory=factory, retry_delay=0)
    lecture = 'music:001000'
    try:
        _, profile = catalog_profile(manager)
        normal = manager.prepare_saved([lecture], profile['id'])[0]
        assert finished(manager, normal['id'])['state'] == 'ready'
        assert seeds == [123]
        row = library.snapshot()['lectures'][lecture]
        base = row['recordings'][0]
        first = manager.repair_blocks(lecture, base['id'], [0], spoken_sha256=row['spoken_sha256'])
        assert finished(manager, first['id'])['state'] == 'ready'
        assert seeds[-1] == first['repair']['seed'] != 123
        newer = library.snapshot()['lectures'][lecture]['recordings'][0]
        second = manager.repair_blocks(lecture, newer['id'], [0], spoken_sha256=row['spoken_sha256'])
        assert finished(manager, second['id'])['state'] == 'ready'
        assert seeds[-1] == second['repair']['seed'] != first['repair']['seed']
        assert manager.saved_profile_store().get(profile['id'])['recipe']['config']['request']['seed'] == 123
    finally:
        manager.close()


def test_audit_and_repair_http_endpoints(tmp_path, monkeypatch):
    import time
    from starlette.testclient import TestClient
    from ailectures.web import create_app

    library, _, _, silent, config = setup_library(tmp_path, monkeypatch)
    audible = tmp_path / 'audible.wav'
    write_tone(audible, 5000)
    source = silent
    def sender(text, settings, dest):
        shutil.copyfile(source, dest)
    manager = manager_for(library, config, sender)
    lecture = 'music:001000'
    try:
        _, profile = catalog_profile(manager)
        job = manager.prepare_saved([lecture], profile['id'])[0]
        assert finished(manager, job['id'])['state'] == 'ready'
        row = library.snapshot()['lectures'][lecture]
        base = row['recordings'][0]
        with TestClient(create_app(library.store.root, tts_config=config, generation_manager=manager)) as client:
            started = client.post('/api/library/audio-audit', json={'lecture_id': lecture, 'recording_id': base['id']})
            assert started.status_code == 202, started.text
            run = started.json()
            deadline = time.monotonic() + 5
            while run['state'] == 'running' and time.monotonic() < deadline:
                run = client.get('/api/library/audio-audit/' + run['id']).json()
                time.sleep(.02)
            assert run['state'] == 'complete', run
            finding, = run['report']['findings']
            assert finding['recording'] == base['id'] and finding['issue'] == 'silent'
            assert finding['repairable']
            source = audible
            request = dict(lecture_id=lecture, recording_id=base['id'], spoken_sha256=row['spoken_sha256'], blocks=[0])
            assert client.post('/api/library/production/repair', json={**request, 'spoken_sha256': 'stale'}).status_code == 409
            response = client.post('/api/library/production/repair', json=request)
            assert response.status_code == 202, response.text
            assert finished(manager, response.json()['id'])['state'] == 'ready'
            assert client.post('/api/library/production/repair', json=request).status_code == 400
    finally:
        manager.close()


def test_custom_audit_is_scoped_and_discard_revokes_result(tmp_path, monkeypatch):
    import time
    from starlette.testclient import TestClient
    from ailectures.custom_reader import create_draft
    from ailectures.library import Library
    from ailectures.web import create_app

    official, _, _, tone, config = setup_library(tmp_path, monkeypatch)
    root = tmp_path / 'custom'
    workspace = Library(root, discover=False)
    key = create_draft(workspace, 'Temporary reading.')['id']
    manager = manager_for(workspace, config, lambda text, settings, dest: shutil.copyfile(tone, dest),
                          configuration_state=official.store.state)
    try:
        _, profile = catalog_profile(manager)
        job = manager.prepare_saved([key], profile['id'])[0]
        assert finished(manager, job['id'])['state'] == 'ready'
    finally:
        manager.close()
    with TestClient(create_app(official.store.root, tts_config=config, custom_reader_root=root)) as client:
        base = '/custom-reader/api/library'
        run = client.post(base + '/audio-audit', json={'lecture_id': key}).json()
        deadline = time.monotonic() + 5
        while run['state'] == 'running' and time.monotonic() < deadline:
            run = client.get(base + '/audio-audit/' + run['id']).json()
            time.sleep(.02)
        assert run['state'] == 'complete' and run['report']['findings'][0]['lecture'] == key
        assert client.get('/api/library/audio-audit/' + run['id']).status_code == 404
        assert client.delete(base + '/custom-readings/' + key).status_code == 200
        assert client.get(base + '/audio-audit/' + run['id']).status_code == 404
        assert client.post(base + '/audio-audit', json={'lecture_id': key}).status_code == 404
