"""Code, source text and audio travel together with verifiable identities."""
import json
from copy import deepcopy
from zipfile import ZipFile, ZIP_DEFLATED

import pytest
from PIL import Image
from starlette.testclient import TestClient

from ailectures.core import file_digest, lecture_revision
from ailectures.library import Library
from ailectures.packs import export_release
from ailectures.storage import restore_library
from ailectures.web import create_app
from tools.deployments.docker.bootstrap import initialize_library
from tools.deployments import export_curated as exporter
from tools.deployments.verify_export import verify
from test_deployment_and_gc import install
from test_content_packs import media_for


def reader_repository(tmp_path):
    repository = tmp_path / 'repo'
    source = repository / 'ailectures'
    (source / 'static').mkdir(parents=True)
    for filename in ('__init__.py', '__main__.py', 'README.md', 'pyproject.toml', 'static/__init__.py', 'static/index.html'):
        (source / filename).write_text('fixture source')
    # Neither arbitrary local files nor private voice material are package inputs.
    (source / '.env').write_text('private settings')
    (source / 'reference.wav').write_bytes(b'private reference audio')
    (source / 'static/reference.txt').write_text('private reference transcript')
    return repository


def fake_build(source, stage):
    folder = stage / 'wheelhouse'
    folder.mkdir()
    with ZipFile(folder / 'ailectures_reader-0.1.0-py3-none-any.whl', 'w') as zipped:
        zipped.writestr('ailectures_reader-0.1.0.dist-info/METADATA',
                        'Metadata-Version: 2.1\nName: ailectures-reader\nVersion: 0.1.0\n')
    (stage / 'reader-source').mkdir()
    (stage / 'reader-source/fixture.tar.gz').write_bytes(b'fixture distribution')


def test_code_content_lock_and_restored_playback_are_independent_of_original(tmp_path, monkeypatch):
    repository = reader_repository(tmp_path)
    library = Library(tmp_path / 'original')
    install(library, tmp_path)
    install(library, tmp_path, 'omitted')
    monkeypatch.setattr(exporter, 'build_reader', fake_build)
    output = tmp_path / 'handoff.zip'
    result = exporter.build_handoff(library, repository, {'packs': ['music']}, output, export_id='fixture-v1')
    assert result['sha256'] == file_digest(output) and result['complete'] == 1
    assert json.loads(output.with_suffix('.receipt.json').read_text()) == result
    manifest = verify(output)
    assert manifest['status'] == 'audio-complete'
    assert {'.dockerignore', 'Dockerfile', 'compose.yaml', 'bootstrap.py'} <= manifest['files'].keys()
    assert 'reference.wav' not in manifest['reader_source']['files']
    with ZipFile(output) as zipped:
        lock = json.loads(zipped.read('selection.lock.json'))
        assert lock['selection'] == {'lectures': ['music:001000']}
        assert lock['lectures']['music:001000']['recordings'][0]['complete']
        content = tmp_path / 'content.zip'
        content.write_bytes(zipped.read('content.zip'))
    replay = tmp_path / 'replayed.zip'
    exporter.build_handoff(library, repository, {}, replay, export_id='fixture-replay-v1', locked_selection=lock)
    with ZipFile(replay) as zipped:
        assert json.loads(zipped.read('selection.lock.json'))['lectures'] == lock['lectures']
    changed = json.loads(json.dumps(lock))
    changed['lectures']['music:001000']['revision'] = 'different'
    with pytest.raises(ValueError, match='differ'):
        exporter.build_handoff(library, repository, {}, tmp_path / 'mismatched.zip',
                               export_id='fixture-mismatch', locked_selection=changed)
    assert not (tmp_path / 'mismatched.zip').exists()
    destination = restore_library(content, tmp_path / 'restored')
    library.store.root.rename(tmp_path / 'retired')
    repository.rename(tmp_path / 'retired-repository')
    with TestClient(create_app(destination, playback_only=True)) as client:
        catalog = client.get('/api/library/catalog').json()
        assert {r['id'] for r in catalog['lectures']} == {'music:001000'}
        row = client.get('/api/library/lectures/music:001000').json()
        assert row['source'] and row['transcript']
        assert client.get(row['recordings'][0]['segments'][0]['url']).content.startswith(b'RIFF')
    # Replacing a code artifact after export is detected independently of reader imports.
    with ZipFile(output) as zipped:
        files = {key: zipped.read(key) for key in zipped.namelist()}
    wheel = next(key for key in files if key.endswith('.whl'))
    files[wheel] += b'changed'
    corrupt = tmp_path / 'changed.zip'
    with ZipFile(corrupt, 'w', compression=ZIP_DEFLATED) as zipped:
        for key, data in files.items():
            zipped.writestr(key, data)
    with pytest.raises(ValueError, match='checksum'):
        verify(corrupt)
    with pytest.raises(FileExistsError):
        exporter.build_handoff(library, tmp_path / 'retired-repository', {'packs': ['music']}, output, export_id='fixture-v1')


def test_missing_audio_stops_before_code_build(tmp_path, monkeypatch):
    library = Library(tmp_path / 'library')
    install(library, tmp_path, media=False)
    monkeypatch.setattr(exporter, 'build_reader', lambda *args: pytest.fail('Built before readiness check'))
    output = tmp_path / 'not-ready.zip'
    with pytest.raises(ValueError, match='audio'):
        exporter.build_handoff(library, tmp_path, {'packs': ['music']}, output, export_id='fixture-v1')
    assert not output.exists()


def test_docker_bootstrap_checks_seed_and_preserves_the_existing_library(tmp_path):
    from ailectures.deployment import export_deployment

    production = Library(tmp_path / 'original')
    install(production, tmp_path)
    archive = tmp_path / 'content.zip'
    export_deployment(production, {'packs': ['music']}, archive)
    volume = tmp_path / 'volume'
    volume.mkdir()
    expected = file_digest(archive)

    with pytest.raises(ValueError, match='Checksum mismatch'):
        initialize_library(volume, archive, '0' * 64)
    assert not (volume / 'library').exists()

    staging = volume / '.restore-staging'
    staging.mkdir()
    (staging / 'interrupted').touch()
    restored = initialize_library(volume, archive, expected)
    assert not staging.exists()
    assert 'music:001000' in Library(restored, discover=False).snapshot()['lectures']
    checkpoint = restored / 'state' / 'checkpoint'
    checkpoint.write_text('progress saved')
    archive.unlink()
    assert initialize_library(volume, archive, expected) == restored
    with pytest.raises(ValueError, match='different export'):
        initialize_library(volume, archive, '0' * 64)
    assert checkpoint.read_text() == 'progress saved'


def test_drafts_are_explicit_and_selected_membership_is_frozen(tmp_path, monkeypatch):
    repository = reader_repository(tmp_path)
    library = Library(tmp_path / 'library')
    install(library, tmp_path, media=False)
    monkeypatch.setattr(exporter, 'build_reader', fake_build)
    original = exporter.export_deployment
    calls = []
    def export(library, selection, output, **kwargs):
        calls.append(selection)
        return original(library, selection, output, **kwargs)
    monkeypatch.setattr(exporter, 'export_deployment', export)
    output = tmp_path / 'draft.zip'
    result = exporter.build_handoff(library, repository, {'packs': ['music']}, output,
                                   export_id='fixture-draft-v1', allow_incomplete=True)
    assert calls == [{'lectures': ['music:001000']}]
    assert result['status'] == verify(output)['status'] == 'draft'
    assert result['missing'] == 1


def test_source_copy_rejects_package_symlinks(tmp_path):
    repository = reader_repository(tmp_path)
    source = repository / 'ailectures'
    (source / 'alias.py').symlink_to(source / '__init__.py')
    with pytest.raises(ValueError):
        exporter.copy_reader(repository, tmp_path / 'copy')


def test_mixed_pack_and_item_declarations_export_only_the_declared_union(tmp_path, monkeypatch):
    repository = reader_repository(tmp_path)
    library = Library(tmp_path / 'library')
    install(library, tmp_path)
    previous, pack = install(library, tmp_path, 'stories')
    omitted = deepcopy(pack['lectures']['stories:001000'])
    omitted['id'] = 'stories:002000'
    omitted['revision'] = lecture_revision(omitted)
    pack['lectures'][omitted['id']] = omitted
    pack['courses']['stories:main']['lectures'].append(omitted['id'])
    export_release(pack, tmp_path / 'two-stories', media=[media_for(pack, tmp_path)])
    library.store.install(tmp_path / 'two-stories', expected=previous['release'])
    monkeypatch.setattr(exporter, 'build_reader', fake_build)
    declaration = {'packs': ['music'], 'lectures': ['music:001000', 'stories:001000']}
    output = tmp_path / 'declared.zip'
    result = exporter.build_handoff(library, repository, declaration, output, export_id='declared-v1')
    assert result['lectures'] == result['complete'] == 2
    with ZipFile(output) as zipped:
        assert json.loads(zipped.read('selection.json')) == declaration
        lock = json.loads(zipped.read('selection.lock.json'))
        assert set(lock['lectures']) == {'music:001000', 'stories:001000'}
    # The undeclared second story has no audio: it must not enter through pack
    # membership or prevent this complete mixed selection from being exported.
    assert 'stories:002000' not in lock['lectures']


def test_handoff_bundles_only_selected_illustrations_and_locks_their_bytes(tmp_path, monkeypatch):
    repository = reader_repository(tmp_path)
    library = Library(tmp_path / 'original')
    previous, pack = install(library, tmp_path, 'stories')
    cover = {'path': 'season/Cover.png', 'alt': 'A tree'}
    inline = {'path': 'scene.png', 'alt': 'A bird'}
    missing = {'path': 'missing.png', 'alt': 'A nest'}
    omitted = {'path': 'omitted.png', 'alt': 'A river'}
    first = pack['lectures']['stories:001000']
    second = deepcopy(first)
    second.update(id='stories:002000', section='river')
    first.update(section='tree', visuals={'cover': cover, 'inline': [
        {'after_word': 2, 'figure': inline}, {'after_word': 3, 'figure': missing},
    ]})
    for row in (first, second):
        row['revision'] = lecture_revision(row)
    pack['lectures'][second['id']] = second
    course = pack['courses']['stories:main']
    course['lectures'].append(second['id'])
    course['section_visuals'] = {'tree': cover, 'river': omitted}
    release = tmp_path / 'illustrated'
    export_release(pack, release, media=[media_for(pack, tmp_path)])
    library.store.install(release, expected=previous['release'])

    originals = tmp_path / 'original-art'
    (originals / 'season').mkdir(parents=True)
    for figure in (cover, inline, omitted):
        Image.new('RGB', (20, 10)).save(originals / figure['path'])
    monkeypatch.setattr(exporter, 'build_reader', fake_build)
    output = tmp_path / 'handoff.zip'
    receipt = exporter.build_handoff(library, repository, {'lectures': [first['id']]}, output,
                                     export_id='stories', visual_root=originals)
    assert receipt['illustrations'] == 2
    assert receipt['missing_illustrations'] == [missing['path']]
    images = {figure['path']: (originals / figure['path']).read_bytes() for figure in (cover, inline)}
    with ZipFile(output) as zipped:
        lock = json.loads(zipped.read('selection.lock.json'))
        assert lock['illustrations'] == {path: file_digest(originals / path) for path in images}
        content = tmp_path / 'content.zip'
        content.write_bytes(zipped.read('content.zip'))

    Image.new('RGB', (20, 10), 'red').save(originals / cover['path'])
    with pytest.raises(ValueError, match='illustrations differ'):
        exporter.build_handoff(library, repository, {}, tmp_path / 'replay.zip', export_id='replay',
                               locked_selection=lock, visual_root=originals)
    originals.rename(tmp_path / 'retired-art')
    destination = restore_library(content, tmp_path / 'restored')
    assert {p.relative_to(destination / 'visuals').as_posix() for p in (destination / 'visuals').rglob('*.png')} == set(images)
    monkeypatch.setattr('ailectures.visuals.image_libraries', lambda: None)
    with TestClient(create_app(destination, playback_only=True)) as client:
        catalog = client.get('/api/library/catalog').json()
        course, = catalog['courses']
        season, = course['section_visuals'].values()
        row = client.get('/api/library/lectures/' + first['id']).json()
        assert row['visuals']['cover'] == season
        placement, = row['visuals']['inline']
        assert placement['after_word'] == 2
        for figure, source in [(season, cover), (placement['figure'], inline)]:
            response = client.get(figure['src'])
            assert response.headers['content-type'] == 'image/webp'
            assert response.content.startswith(b'RIFF')
            response = client.get(figure['original'])
            assert response.headers['content-type'] == 'image/png'
            assert response.content == images[source['path']]
