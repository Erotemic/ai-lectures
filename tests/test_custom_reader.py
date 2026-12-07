"""Pasted readings reuse packs and production, but never join the official library."""
from pathlib import Path
import json
import shutil

import pytest
from starlette.testclient import TestClient

from ailectures.core import Conflict
from ailectures.custom_reader import create_draft, discard_draft, history, media_dependencies, workspace_root
from ailectures.exports import export_pack, export_file
from ailectures.library import Library
from ailectures.packs import export_release
from ailectures.web import create_app
from test_content_packs import source_pack, media_for
from test_production_recovery import setup_library, manager_for, finished


def test_http_workspace_isolation_and_history(tmp_path):
    root = tmp_path / 'official'
    drafts = tmp_path / 'drafts'
    app = create_app(root, custom_reader_root=drafts)
    official = app.state.library
    workspace = app.state.custom_reader.state.library
    assert official.store.root == root
    assert workspace.store.root == drafts
    pack = source_pack()
    export_release(pack, tmp_path / 'release', media=[media_for(pack, tmp_path)])
    official.store.install(tmp_path / 'release')
    text = '# Literal heading\n\n<!-- BEGIN SPOKEN LECTURE -->\nOrdinary pasted text.\n<!-- END SPOKEN LECTURE -->'
    with TestClient(app) as client:
        base = '/custom-reader/api/library'
        assert 'Custom reader' in client.get('/').text
        assert client.get('/custom-reader/').status_code == 200
        before = client.get('/api/library/catalog').json()
        response = client.post(base + '/custom-readings', json={'text': text}, headers={'Origin': 'http://testserver'})
        assert response.status_code == 201, response.text
        key, pack_id = (response.json()[field] for field in ('id', 'pack_id'))
        assert client.get('/api/library/lectures/' + key).status_code == 404
        assert client.get(base + '/lectures/music:001000').status_code == 404
        assert client.get('/api/library/catalog').json() == before
        assert client.get(base + '/lectures/' + key + '/transcript.txt').text == text
        details = client.get(base + '/lectures/' + key).json()
        assert details['transcript_headings'] == []
        release = details['origin']['release']
        assert client.get('/custom-reader/lectures/' + key.replace(':', '/')).status_code == 200
        assert client.post('/api/library/exports', json={'pack_id': pack_id}).status_code == 404
        assert client.post(base + '/packs', json={'path': str(tmp_path / 'release')}).status_code == 404
        assert client.post(base + '/custom-readings', json={'text': ' '}).status_code == 400
        assert client.post(base + '/custom-readings', json={'text': 'x'}, headers={'Origin': 'https://other.test'}).status_code == 403
        report = client.post(base + '/exports', json={'pack_id': pack_id}).json()
        assert report['url'].startswith(base + '/exports/')
        assert client.get(report['url']).status_code == 200
        assert client.get('/api/library/exports/' + report['id']).status_code == 404
        assert client.get(base + '/custom-readings').json()['readings'][0]['id'] == key
        assert client.delete(base + '/custom-readings/' + key).status_code == 200
        assert client.get(base + '/custom-readings').json() == {'readings': []}
        assert client.get(base + '/lectures/' + key).status_code == 404
        assert client.get(base + '/lectures/' + key, params={'release': release}).status_code == 404
    restarted = create_app(root, custom_reader_root=drafts)
    assert not history(restarted.state.custom_reader.state.library)
    assert list(restarted.state.library.snapshot()['lectures']) == ['music:001000']


@pytest.mark.parametrize("saved_profile", [False, True])
def test_published_audio_isolation_and_portable_export(tmp_path, monkeypatch, saved_profile):
    official, pack, _, audio, config = setup_library(tmp_path, monkeypatch)
    workspace = Library(workspace_root(official.store.root), discover=False)
    text = '# Heading\n\nLiteral **markup** and [links](https://example.test).\n\n' + 'Here is some more plain text. ' * 15
    result = create_draft(workspace, text, 'Pasted document')
    key = result['id']
    calls = []
    def sender(text, settings, dest):
        calls.append(text)
        shutil.copyfile(audio, dest)
    manager = manager_for(workspace, config, sender, configuration_state=official.store.state)
    try:
        if saved_profile:
            # The browser's normal voice picker uses saved rendering profiles.
            profile = manager.profile_catalog()['profiles'][0]
            job = manager.prepare_saved([key], profile['id'])[0]
        else:
            job = manager.prepare(key, 'test')
        completed = finished(manager, job['id'])
        assert completed['state'] == 'ready', completed
        row = workspace.snapshot()['lectures'][key]
        assert row['recordings'][0]['complete']
        assert ' '.join(' '.join(calls).split()) == ' '.join(text.split())
        assert history(workspace)[0]['complete']
        assert key not in official.snapshot()['lectures']
        assert not (official.store.state / 'production.sqlite3').exists()
        assert not (official.store.root / 'build-cache').exists()
        assert (workspace.store.root / 'build-cache' / 'speech').is_dir()
        report = export_pack(workspace, result['pack_id'])
        moved = Library(tmp_path / 'exported', discover=False)
        moved.store.install(export_file(workspace, report['id'])[0])
        assert moved.snapshot()['lectures'][key]['recordings'][0]['complete']
        assert moved.snapshot()['lectures'][key]['transcript'] == text.strip()
    finally:
        manager.close()
    app = create_app(official.store.root, tts_config=config)
    with TestClient(app) as client:
        base = '/custom-reader/api/library'
        detail = client.get(base + '/lectures/' + key).json()
        url = detail['recordings'][0]['segments'][0]['url']
        assert url.startswith(base + '/media/')
        playable = client.get(url)
        assert playable.status_code == 200
        assert playable.headers['cache-control'] == 'no-store'
        assert client.get(url.removeprefix('/custom-reader')).status_code == 404
        job_url = base + '/production/jobs/' + job['id']
        playback = client.get(job_url + '/playback')
        assert playback.status_code == 200, playback.text
        job_media = playback.json()['recordings'][0]['segments'][0]['url']
        assert client.get(job_media).status_code == 200
        profiles = client.get(base + '/production?probe=0').json()
        assert profiles['profiles'] == client.get('/api/library/production?probe=0').json()['profiles']
        # Both the already-published bytes and the durable job's private
        # playback endpoints must stop serving a discarded reading.
        media = next(item for item in workspace.store.active() if item['pack_id'].startswith('audio-'))
        assert json.loads(media['manifest'])['dependencies'] == media_dependencies(row)
        assert client.delete(base + '/custom-readings/' + key).status_code == 200
        for path in (url, job_media, job_url, job_url + '/playback'):
            assert client.get(path).status_code == 404, path
        assert client.post(job_url + '/retry').status_code == 404
        assert client.post(job_url + '/playback', json={'index': 0}).status_code == 404
        assert client.delete(job_url).status_code == 404
        # Explicitly exported packs are independent retained artifacts.
        assert client.get(base + '/exports/' + report['id']).status_code == 200
    # The media directory is retained, but a late activation cannot resurrect it.
    assert workspace.snapshot()['lectures'] == {}
    with pytest.raises(Conflict):
        workspace.store.install(Path(media['directory']))
    assert workspace.snapshot()['lectures'] == {}


def test_workspace_root_cannot_overlap_official(tmp_path):
    official = tmp_path / 'official'
    for candidate in (official, official / 'packs', tmp_path):
        with pytest.raises(ValueError, match='separate'):
            workspace_root(official, candidate)
    assert workspace_root(official) == tmp_path / 'official-custom-reader'
