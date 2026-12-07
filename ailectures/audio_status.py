"""Shared audio semantics over current library and production snapshots.

Published recordings, cached blocks, and durable requests are distinct facts.
A document revision is provenance, not spoken-transcript freshness.
"""
from .core import Conflict, digest, extract_text



def same_transcript(row, item):
    return bool(row and item and row.get('spoken_sha256')
                and row['spoken_sha256'] == item.get('spoken_sha256'))


def matches_preparation(item, settings=None):
    if settings is None:
        return True
    if item.get('profile') != settings.get('profile'):
        return False
    if settings.get('profile_revision'):
        return item.get('profile_revision') == settings['profile_revision']
    return (item.get('voice') == settings.get('voice')
            and item.get('speed', item.get('speech_speed', 1)) == settings.get('speed', 1))


def current_recordings(row, settings=None):
    return [r for r in row.get('recordings', []) if same_transcript(row, r)
            and matches_preparation(r.get('generator') or {}, settings)]


def has_complete_audio(row, settings=None):
    return any(r['complete'] for r in current_recordings(row, settings))


def has_published_blocks(row, variant, blocks=None):
    return any(r['variant'] == variant and (r['complete'] if blocks is None else
               set(blocks).issubset(segment['index'] for segment in r['segments']))
               for r in current_recordings(row))


def require_audio_input(row, *, revision=None, spoken_sha256=None):
    """New callers send a speech hash; retain the old revision-only guard."""
    if spoken_sha256 is not None:
        matches = same_transcript(row, {'spoken_sha256': spoken_sha256})
    else:
        matches = revision is None or row['revision'] == revision
    if not matches:
        raise Conflict('The transcript changed; reopen the current lecture before changing audio.')


def render_target(spec):
    """Identity of a frozen speech request, excluding non-rendering provenance.

    Title roles affect synthesis even if the words do not change. Keep those
    roles, the frozen recipe/configuration, base recording and cache epoch.
    Non-audio JobStore clients continue to use strict specification equality.
    """
    row = spec.get('row', {})
    if not row.get('spoken_sha256') or 'transcript' not in row or 'settings' not in spec.get('configuration', {}):
        return None
    from .narration import TITLE_POLICY, title_spans

    saved = spec.get('voice_profile')
    if saved and 'recipe' not in saved:
        return None
    title_enabled = (saved['recipe'].get('title_enabled', False) if saved else
                     spec['configuration']['settings'].get('reader_title_policy') == TITLE_POLICY)
    spans = []
    if title_enabled and row.get('source_format') != 'plain-text' and isinstance(source := row.get('source'), str):
        try:
            if extract_text(source).strip() == row['transcript'].strip():
                spans = title_spans(source, row['transcript'])
        except ValueError:
            pass
    frozen = {key: value for key, value in spec.items() if key != 'row'}
    config = spec['configuration']
    frozen['voice'] = (spec.get('voice') or config.get('environment', {}).get('DKVIS_AUDIO_TTS_VOICE')
                       or config['settings'].get('voice'))
    frozen['speed'] = float(spec.get('speed', 1))
    return digest({**frozen,
                   'row': {'id': row['id'], 'spoken_sha256': row['spoken_sha256'],
                           'title_spans': spans}})
