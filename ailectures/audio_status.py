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
    # Job playback rows carry unpublished ``_job`` pseudo-recordings.
    return [r for r in row.get('recordings', []) if not r.get('_job') and same_transcript(row, r)
            and matches_preparation(r.get('generator') or {}, settings)]


def has_complete_audio(row, settings=None):
    return availability(published_status(row), settings) == 'complete'


def narration(recording):
    """Compact, matchable description of one current published recording."""
    generator = recording.get('generator') or {}
    return {
        'variant': recording['variant'], 'recording_id': recording['id'],
        'complete': bool(recording['complete']),
        'blocks': len(recording['segments']), 'total': len(recording['pages']),
        'profile': generator.get('profile'), 'profile_revision': generator.get('profile_revision'),
        'voice': generator.get('voice'),
        'speed': generator.get('speed', generator.get('speech_speed', 1)),
    }


def availability(status, settings=None):
    """Classify a published-status projection, optionally for one recipe.

    ``not-applicable`` is a presentation without narration, ``complete`` and
    ``partial`` describe current published recordings, and ``stale`` means
    only recordings of an earlier transcript exist. Jobs never contribute.
    """
    if status['availability'] == 'not-applicable':
        return 'not-applicable'
    narrations = [item for item in status['narrations'] if matches_preparation(item, settings)]
    if any(item['complete'] for item in narrations):
        return 'complete'
    if narrations:
        return 'partial'
    return 'stale' if status.get('earlier_release') else 'missing'


def published_status(row, earlier_release=None):
    """Canonical published-audio projection served with catalog and detail rows.

    Derived from the composed library only, so it shares the catalog
    generation. Production intent and cache observations are separate.
    """
    if row.get('kind') == 'presentation':
        return {'availability': 'not-applicable', 'narrations': []}
    status = {'narrations': [narration(r) for r in current_recordings(row)]}
    if earlier_release:
        status['earlier_release'] = earlier_release
    status['availability'] = availability({**status, 'availability': None})
    return status


def has_published_blocks(row, variant, blocks=None):
    return any(r['variant'] == variant and (r['complete'] if blocks is None else
               set(blocks).issubset(segment['index'] for segment in r['segments']))
               for r in current_recordings(row))


ACTIVE_REQUEST_STATES = frozenset({'queued', 'running'})


def request_phase(job):
    """Production phase of one durable request; never a publication receipt.

    ``publishing`` means every requested block was observed rendered while the
    request is still running; ``request-complete`` may describe a partial
    lecture. Running requests without an observed inventory are ``rendering``.
    """
    state = job['state']
    if state == 'ready':
        return 'request-complete'
    if state != 'running':
        return state
    inventory = job.get('inventory') or {}
    states, requested = inventory.get('states') or [], job.get('requested_blocks')
    if inventory.get('total') and (
            inventory.get('ready') == inventory['total'] if requested is None
            else all(0 <= index < len(states) and states[index] == 'ready' for index in requested)):
        return 'publishing'
    return 'rendering'


def request_status(job, row):
    """Classify a request against the current library row (or ``None``)."""
    transcript = ('unknown' if not row or not row.get('spoken_sha256') or not job.get('spoken_sha256')
                  else 'current' if same_transcript(row, job) else 'earlier')
    return {'phase': request_phase(job), 'transcript': transcript,
            'active': job['state'] in ACTIVE_REQUEST_STATES}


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
