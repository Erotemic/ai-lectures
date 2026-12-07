"""Compatibility and boundary regressions; no real audio or TTS required."""
import random
import re
import threading
import time

import pytest
from starlette.testclient import TestClient

from ailectures.core import Conflict, lecture_revision
from ailectures.packs import PackStore, export_release
from ailectures.web import create_app
from dkvis.presentation import audio_library as reader
from test_content_packs import source_pack


def old_sentences(paragraph):
    pieces = []
    start = 0
    for match in reader.SENTENCE_BOUNDARY.finditer(paragraph):
        end = match.start() + len(match.group().rstrip())
        prefix = paragraph[:match.start() + 1]
        word = re.search(r'([A-Za-z]+(?:\.[A-Za-z]+)*\.)$', prefix)
        if word and (word.group(1).lower() in reader.NON_TERMINAL_ABBREVIATIONS
                     or len(word.group(1)) == 2 and word.group(1)[0].isupper()):
            continue
        sentence = paragraph[start:end].strip()
        if sentence:
            pieces.append(sentence)
        start = match.end()
    remainder = paragraph[start:].strip()
    if remainder:
        pieces.append(remainder)
    return pieces


def test_sentence_optimization_preserves_v2_outputs(monkeypatch):
    rng = random.Random(279)
    alphabet = 'abcXYZ.?! \t\n\r123_\u00e9\u03b1\u201d\u2019)]"'
    samples = ['Dr. A. B. Smith, e.g. in Fig. 3. End! next?',
               'A..Dr. and \u00e9Dr. a.Dr. "A." b. A.\nNext.',
               ('Ordinary sentence. Dr. Smith explains it. ' * 100),
               'a.' * 200 + ' Next.', 'a' * 200 + '. Next.']
    samples += [''.join(rng.choices(alphabet, k=rng.randrange(500))) for _ in range(1500)]
    for sample in samples:
        assert reader._sentences(sample) == old_sentences(sample), repr(sample)
    def outcome(text, size):
        try:
            return reader.split_pages(text, max_chars=size)
        except ValueError as exc:
            return type(exc), str(exc)
    for sample in samples[:200]:
        for size in (100, 250, 600, 1000):
            current = outcome(sample, size)
            with monkeypatch.context() as patch:
                patch.setattr(reader, '_sentences', old_sentences)
                assert outcome(sample, size) == current
    assert reader.PAGINATION_VERSION == 'sentence-aware-v2'


def test_origin_policy_at_api_boundary_including_custom_mount(tmp_path):
    app = create_app(tmp_path / 'library')
    with TestClient(app) as client:
        base = '/api/library'
        foreign = {'Origin': 'https://foreign.test'}
        # Previously unprotected mutations, including a text/plain browser POST.
        response = client.post(base + '/packs', content='{"action":"remove","pack_id":"music"}',
                               headers={**foreign, 'Content-Type': 'text/plain'})
        assert response.status_code == 403
        for method, path in [('POST', base + '/production/jobs/' + 'a' * 64 + '/retry'),
                             ('POST', base + '/production/jobs/' + 'a' * 64 + '/playback'),
                             ('DELETE', base + '/production/jobs/' + 'a' * 64),
                             ('POST', '/custom-reader' + base + '/custom-readings')]:
            assert client.request(method, path, headers=foreign).status_code == 403
        assert client.post('/custom-reader' + base + '/custom-readings', json={'text': 'Read this.'},
                           headers={'Origin': 'http://testserver'}).status_code == 201
        assert client.post('/custom-reader' + base + '/custom-readings', json={'text': 'Local client.'}).status_code == 201
        assert client.post('/custom-reader' + base + '/custom-readings', json={'text': 'Blocked.'},
                           headers={'Sec-Fetch-Site': 'cross-site'}).status_code == 403
        assert client.get(base + '/catalog', headers=foreign).status_code == 200


def test_readonly_job_owner_lookup_does_not_create_queue(tmp_path):
    from ailectures.jobs import JobStore
    from ailectures.core import digest

    with pytest.raises(KeyError):
        JobStore.lecture_id(tmp_path, digest("unknown"))
    assert not (tmp_path / "production.sqlite3").exists()


def test_rejected_new_packs_never_enter_discoverable_tree(tmp_path):
    store = PackStore(tmp_path / 'library')
    first = export_release(source_pack(), tmp_path / 'first')
    store.install(tmp_path / 'first')
    malformed = source_pack(text='Changed text.')
    row = malformed['lectures']['music:001000']
    row['metadata'] = ['not', 'an', 'object']
    row['revision'] = lecture_revision(row)
    bad = export_release(malformed, tmp_path / 'malformed', parent=first['release'])
    with pytest.raises(ValueError, match='metadata must be an object'):
        store.install(tmp_path / 'malformed')
    assert not (store.packs / 'music' / bad['release']).exists()
    stale = export_release(source_pack(text='Stale parent.'), tmp_path / 'stale')
    with pytest.raises(Conflict):
        store.install(tmp_path / 'stale')
    assert not (store.packs / 'music' / stale['release']).exists()
    colliding = source_pack(text='Other owner.')
    colliding['id'] = 'collision'
    other = export_release(colliding, tmp_path / 'collision')
    with pytest.raises(Conflict):
        store.install(tmp_path / 'collision')
    assert not (store.packs / 'collision' / other['release']).exists()
    assert store.snapshot()['packs'][0]['release'] == first['release']


def test_background_reconciliation_reports_failure_and_recovers(tmp_path, monkeypatch):
    app = create_app(tmp_path / 'library', interval=.05)
    # Fail only the background thread's explicitly scheduled reconciliation;
    # catalog reads also reconcile, so use a controlled producer.tick instead.
    from ailectures.jobs import JobStore
    import ailectures.production as production_module
    failure = threading.Event()
    failure.set()
    ticks = []
    class Producer:
        def __init__(self, *args, **kwargs):
            pass
        def tick(self):
            ticks.append(1)
            if failure.is_set():
                raise RuntimeError('simulated reconciliation failure')
        def close(self):
            pass
    monkeypatch.setattr(JobStore, 'has_pending', staticmethod(lambda state: state == app.state.library.store.state))
    monkeypatch.setattr(production_module, 'GenerationManager', Producer)
    with TestClient(app) as client:
        endpoint = '/api/library/catalog'
        def wait_for(predicate):
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                response = client.get(endpoint)
                assert response.status_code == 200
                if predicate(response.json().get('errors', [])):
                    return response
                time.sleep(.05)
            pytest.fail('background reconciliation did not reach expected state')
        bad = wait_for(lambda errors: any('simulated reconciliation failure' in error for error in errors))
        failure.clear()
        good = wait_for(lambda errors: not any('simulated reconciliation failure' in error for error in errors))
        assert bad.headers['etag'] != good.headers['etag']
        assert len(ticks) >= 2
