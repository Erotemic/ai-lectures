"""Produce narrated videos from external slides, without importing a lecture pack."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import posixpath
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import wave

RATE = 48000
WORDS = ('zero one two three four five six seven eight nine ten eleven twelve thirteen '
         'fourteen fifteen sixteen seventeen eighteen nineteen twenty').split()


def run(*args):
    subprocess.run([str(a) for a in args], check=True)


def ffmpeg(*args):
    run('ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', *args)


IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.webp'}
PML = '{http://schemas.openxmlformats.org/presentationml/2006/main}'
DML = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def natural_key(path):
    return tuple((1, int(part)) if part.isdecimal() else (0, part.casefold())
                 for part in re.split(r'(\d+)', path.name))


def ordered_files(directory, suffixes):
    paths = sorted((p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in suffixes),
                   key=lambda p: (natural_key(p), p.name))
    if not paths:
        raise ValueError(f'No supported files in {directory}')
    return paths


def spoken_heading(number, title, body, enabled):
    if not enabled:
        return body
    spoken_number = WORDS[number] if number < len(WORDS) else str(number)
    punct = '' if title.endswith(('?', '!')) else '.'
    return f'Slide {spoken_number}. {title}{punct}\n\n{body}'


def load_narration(path, count, *, speak_headings=False):
    """Require an unambiguous one-to-one mapping before doing any synthesis."""
    result = {}
    if path.is_dir():
        files = ordered_files(path, {'.txt', '.md'})
        for number, file in enumerate(files, 1):
            result[number] = (file.stem, file.read_text(encoding='utf-8').strip())
    else:
        raw = path.read_text(encoding='utf-8-sig')
        matches = list(re.finditer(r'^##[ \t]+Slide[ \t]+(\d+)(?:[.:][ \t]*(.*?))?[ \t]*$', raw, re.M | re.I))
        if not matches:
            if count != 1:
                raise ValueError('For multiple slides, supply ## Slide 1. Title headings or one text file per slide')
            result[1] = (path.stem, raw.strip())
        else:
            if raw[:matches[0].start()].strip():
                raise ValueError('Narration must begin with its first slide heading')
            for i, match in enumerate(matches):
                number = int(match[1])
                if number != i + 1:
                    raise ValueError('Slide headings must be consecutive and start at 1')
                title = (match[2] or f'Slide {number}').strip().rstrip('.')
                body = raw[match.end():matches[i+1].start() if i+1 < len(matches) else len(raw)].strip()
                result[number] = (title, body)
    if len(result) != count:
        raise ValueError(f'Expected {count} narration sections, found {len(result)}')
    if any(not body for _, body in result.values()):
        raise ValueError('Each slide must have nonempty narration')
    return {n: (title, spoken_heading(n, title, body, speak_headings))
            for n, (title, body) in result.items()}


def relationships(archive, part):
    path = posixpath.join(posixpath.dirname(part), '_rels', posixpath.basename(part) + '.rels')
    try:
        xml = ET.fromstring(archive.read(path))
    except KeyError:
        return {}
    return {row.attrib['Id']: (row.attrib['Type'], posixpath.normpath(
                row.attrib['Target'].lstrip('/') if row.attrib['Target'].startswith('/') else
                posixpath.join(posixpath.dirname(part), row.attrib['Target'])))
            for row in xml if row.get('TargetMode') != 'External'}


def pptx_slide_parts(archive):
    part = 'ppt/presentation.xml'
    root = ET.fromstring(archive.read(part))
    rels = relationships(archive, part)
    return [rels[row.attrib[REL+'id']][1] for row in root.findall(f'{PML}sldIdLst/{PML}sldId')]


def read_speaker_notes(path, *, speak_headings=False):
    """Read notes in presentation order; ignore note placeholders and Sources blocks."""
    if path.suffix.lower() != '.pptx':
        raise ValueError('--from-speaker-notes requires a PPTX input')
    result = {}
    with zipfile.ZipFile(path) as archive:
        for n, slide in enumerate(pptx_slide_parts(archive), 1):
            notes = next((target for kind, target in relationships(archive, slide).values()
                          if kind.endswith('/notesSlide')), None)
            title = f'Slide {n}'
            for shape in ET.fromstring(archive.read(slide)).iter(PML+'sp'):
                ph = shape.find(f'{PML}nvSpPr/{PML}nvPr/{PML}ph')
                if ph is not None and ph.get('type') in ('title', 'ctrTitle'):
                    title = ' '.join(t.text or '' for t in shape.iter(DML+'t')).strip() or title
                    break
            paragraphs = []
            if notes:
                for shape in ET.fromstring(archive.read(notes)).iter(PML+'sp'):
                    ph = shape.find(f'{PML}nvSpPr/{PML}nvPr/{PML}ph')
                    if ph is not None and ph.get('type') == 'body':
                        for para in shape.iter(DML+'p'):
                            paragraphs.append(''.join(t.text or '' for t in para.iter(DML+'t')))
            body = '\n'.join(paragraphs).split('[Sources]', 1)[0].strip()
            if not body:
                raise ValueError(f'Slide {n} has no speaker-note narration')
            result[n] = (title, spoken_heading(n, title, body, speak_headings))
    return result


def pdf_page_count(path):
    info = subprocess.check_output(['pdfinfo', str(path)], text=True, env={**os.environ, 'LC_ALL': 'C'})
    match = re.search(r'^Pages:\s+(\d+)', info, re.M)
    if not match:
        raise ValueError(f'Cannot determine page count: {path}')
    return int(match[1])


def slide_count(path):
    if path.is_dir():
        return len(ordered_files(path, IMAGE_SUFFIXES))
    if path.suffix.lower() == '.pdf':
        return pdf_page_count(path)
    if path.suffix.lower() == '.pptx':
        with zipfile.ZipFile(path) as archive:
            return len(pptx_slide_parts(archive))
    if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES:
        return 1
    raise ValueError('Slides must be a PPTX, PDF, image, or directory of images')


def rendered_images(source, count, work, quality, width, height):
    """Only render when needed; original files remain read-only."""
    if source.is_dir():
        return ordered_files(source, IMAGE_SUFFIXES)
    if source.suffix.lower() in IMAGE_SUFFIXES:
        return [source]
    tool = shutil.which('pdftoppm')
    if not tool:
        raise ValueError('Install Poppler (pdftoppm and pdfinfo) to render PDF/PPTX inputs')
    versions = [subprocess.check_output([tool, '-v'], stderr=subprocess.STDOUT).decode(errors='replace')]
    office = None
    if source.suffix.lower() == '.pptx':
        office = shutil.which('soffice') or shutil.which('libreoffice')
        if not office:
            raise ValueError('Install LibreOffice or supply pre-rendered slide images')
        versions.append(subprocess.check_output([office, '--version']).decode(errors='replace'))
    key = hashlib.sha256(json.dumps([quality.fingerprint(source), width, height, versions, 1]).encode()).hexdigest()[:24]
    target = work / 'slide-images' / key
    meta = target / 'manifest.json'
    if meta.is_file():
        try:
            paths = ordered_files(target, {'.png'})
            if len(paths) == count and json.loads(meta.read_text()) == [quality.fingerprint(p) for p in paths]:
                return paths
        except (OSError, ValueError):
            pass
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        root = Path(temp)
        pdf = source
        if office:
            run(office, f'-env:UserInstallation={(root / "office-profile").as_uri()}',
                '--headless', '--convert-to', 'pdf', '--outdir', root, source)
            pdf = root / (source.stem + '.pdf')
        if not pdf.is_file() or pdf_page_count(pdf) != count:
            raise ValueError('Rendered PDF page count does not match the presentation (check hidden slides)')
        images = root / 'images'
        images.mkdir()
        run(tool, '-png', '-scale-to', max(width, height), pdf, images / 'slide')
        paths = ordered_files(images, {'.png'})
        if len(paths) != count:
            raise ValueError('Slide renderer did not produce the expected number of images')
        (images / 'manifest.json').write_text(json.dumps([quality.fingerprint(p) for p in paths]))
        if target.exists():
            shutil.rmtree(target)
        images.replace(target)
    return ordered_files(target, {'.png'})


@contextmanager
def cache_lock(work):
    work.mkdir(parents=True, exist_ok=True)
    with (work / '.lock').open('a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError(f'Another render is using {work}; use a different --work or wait for it to finish') from exc
        yield


def parse_selection(spec, count):
    if not spec or spec == 'all':
        return list(range(1, count + 1))
    numbers = []
    for part in spec.split(','):
        match = re.fullmatch(r'(\d+)(?:-(\d+))?', part.strip())
        if not match:
            raise ValueError(f'Invalid slide range {part!r}; use 1-9 or 1,4,6-8')
        first = int(match[1]); last = int(match[2] or first)
        if not 1 <= first <= last <= count:
            raise ValueError(f'Slide range {part!r} is outside 1-{count}')
        numbers.extend(range(first, last + 1))
    if len(numbers) != len(set(numbers)) or numbers != sorted(numbers):
        raise ValueError('Choose each slide once, in increasing order')
    return numbers


def normalized_audio(source, output):
    temp = output.with_suffix('.part.wav')
    ffmpeg('-i', source, '-map', '0:a:0', '-ar', RATE, '-ac', 1, '-c:a', 'pcm_s16le', temp)
    with wave.open(str(temp), 'rb') as stream:
        n = stream.getnframes()
        if stream.getframerate() != RATE or stream.getnchannels() != 1 or n <= 0:
            raise ValueError(f'Unexpected normalized audio format: {source}')
    temp.replace(output)
    return n


def chapter_file(entries, path, title):
    def escape(value):
        return value.replace('\\', '\\\\').replace('=', '\\=').replace(';', '\\;').replace('#', '\\#').replace('\n', ' ')
    lines = [';FFMETADATA1', 'title=' + escape(title)]
    for e in entries:
        lines += ['[CHAPTER]', 'TIMEBASE=1/1000',
                  f"START={round(e['start']*1000)}", f"END={round(e['end']*1000)}",
                  f"title={escape(str(e['number']) + '. ' + e['title'])}"]
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def static_segment(image, frames, args, work, quality):
    inputs = dict(version=1, image=quality.fingerprint(image), frames=frames,
                  fps=args.fps, width=args.width, height=args.height,
                  crf=args.crf, preset=args.preset, ffmpeg=quality.ffmpeg_version())
    key = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:24]
    output = work / 'video-segments' / f'{key}.mp4'
    meta = output.with_suffix('.json')
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.is_file() and meta.is_file():
        try:
            if json.loads(meta.read_text())['sha256'] == quality.fingerprint(output):
                return output
        except (OSError, ValueError, KeyError):
            pass
    temp = output.with_suffix('.part.mp4')
    vf = (f'scale={args.width}:{args.height}:force_original_aspect_ratio=decrease:'
          f'force_divisible_by=2,pad={args.width}:{args.height}:(ow-iw)/2:(oh-ih)/2:color=white,setsar=1')
    ffmpeg('-loop', 1, '-framerate', args.fps, '-i', image, '-an', '-vf', vf,
           '-frames:v', frames, '-c:v', 'libx264', '-threads', 2,
           '-preset', args.preset, '-tune', 'stillimage', '-crf', args.crf,
           '-pix_fmt', 'yuv420p', '-video_track_timescale', RATE, temp)
    temp.replace(output)
    meta.write_text(json.dumps(dict(inputs=inputs, sha256=quality.fingerprint(output)), indent=2)+'\n')
    return output


def add_arguments(p):
    from dkvis.presentation.tts import add_tts_arguments

    p.add_argument('--slides', type=Path, required=True, help='PPTX, PDF, image, or image directory (natural filename order)')
    narration = p.add_mutually_exclusive_group(required=True)
    narration.add_argument('--narration', type=Path, help='Numbered Markdown sections, text directory, or text for a single slide')
    narration.add_argument('--from-speaker-notes', action='store_true', help='Use PPTX notes verbatim except [Sources] blocks')
    p.add_argument('--select', default='all', help='Slide subset: all, 1-9, 4, or 1,4,6-8')
    p.add_argument('--speak-headings', action='store_true', help='Speak numbered slide titles before their narration')
    p.add_argument('--work', type=Path, help='External cache directory (default: .narrated-slides-cache beside output)')
    p.add_argument('--output', type=Path, required=True, help='MP4 destination')
    p.add_argument('--workers', default='auto', help='Auto-discover ready Breeze gateway workers, or specify 1-64')
    p.add_argument('--fps', type=int, default=15)
    p.add_argument('--width', type=int, default=1600)
    p.add_argument('--height', type=int, default=900)
    p.add_argument('--pause', type=float, default=.6, help='Silence after each slide in seconds')
    p.add_argument('--crf', type=int, default=20)
    p.add_argument('--preset', default='veryfast', choices=['ultrafast','superfast','veryfast','faster','fast','medium','slow'])
    p.add_argument('--refresh-audio', action='store_true', help='Regenerate selected speech instead of using cache')
    p.add_argument('--dry-run', action='store_true', help='Validate mapping without rendering or contacting TTS')
    add_tts_arguments(p)


def worker_count(value, settings, jobs):
    from dkvis.presentation.speech_capacity import discover_speech_workers, explicit_limit

    if value == 'auto':
        workers = discover_speech_workers(settings['endpoint'], settings['model'])
    else:
        workers = int(value)
        if not 1 <= workers <= 64:
            raise ValueError('--workers must be auto or an integer from 1 to 64')
    limit = explicit_limit()
    return min(workers, jobs, limit if limit is not None else 64)


def run_command(args):
    from dkvis.presentation.tts import load_profiles, resolve_profile, tts_overrides, server_runtime

    source = args.slides.expanduser().resolve()
    output = args.output.expanduser().resolve()
    args.work = (args.work or output.parent / '.narrated-slides-cache').expanduser().resolve()
    if args.fps <= 0 or RATE % args.fps or min(args.width,args.height) <= 0 or args.width%2 or args.height%2:
        raise ValueError('Use positive even dimensions and an FPS that divides 48000 (e.g. 15, 24, 30)')
    if not math.isfinite(args.pause) or args.pause < 0.1 or not 0 <= args.crf <= 51:
        raise ValueError('Pause must be at least 0.1 seconds; CRF must be 0-51')
    if args.work == output or output.suffix.lower() != '.mp4':
        raise ValueError('Output must be an MP4 file, distinct from --work')
    if args.work == source or (source.is_dir() and args.work.is_relative_to(source)):
        raise ValueError('--work must be separate from the slide input directory')
    if args.work == args.narration or (args.narration and args.narration.is_dir() and args.work.is_relative_to(args.narration.resolve())):
        raise ValueError('--work must be separate from the narration input directory')
    count = slide_count(source)
    if count < 1:
        raise ValueError('No slides found')
    sections = (read_speaker_notes(source, speak_headings=args.speak_headings) if args.from_speaker_notes else
                load_narration(args.narration.expanduser().resolve(), count, speak_headings=args.speak_headings))
    selected = parse_selection(args.select, count)
    if args.workers != 'auto' and not 1 <= int(args.workers) <= 64:
        raise ValueError('--workers must be auto or an integer from 1 to 64')
    print(f'Slide mapping ({len(selected)} of {count} slides):', flush=True)
    total_words = 0
    for n in selected:
        words = len(sections[n][1].split())
        total_words += words
        print(f'  {n:02d}: {sections[n][0]} ({words} words)', flush=True)
    print(f'{total_words} words; rough speech duration at 150 wpm: {total_words/150:.1f} min', flush=True)
    print(f'Output: {output}\nWork: {args.work}', flush=True)
    if args.dry_run:
        return 0
    for tool in ('ffmpeg', 'ffprobe'):
        if shutil.which(tool) is None:
            raise ValueError(f'{tool} is required on PATH')
    with cache_lock(args.work):
        # This is a standalone CLI invocation, not a library/server job. Its
        # timing log is initialized before worker threads enter shared audio code.
        os.environ['DKVIS_RENDER_TIMING_LOG'] = str(args.work / 'timings.jsonl')
        from dkvis.presentation import audio_quality as quality
        from dkvis.presentation.timing import timing
        log = timing()
        settings = resolve_profile(load_profiles(args.tts_config), args.tts_profile, tts_overrides(args))
        settings['refresh_audio'] = args.refresh_audio
        if settings.get('record_server_runtime'):
            settings['server_runtime'] = server_runtime(settings['endpoint'])
        workers = worker_count(args.workers, settings, len(selected))
        print(f"TTS: profile={settings['profile']}, model={settings['model']}, voice={settings['voice']}; synthesis workers={workers}", flush=True)
        images = rendered_images(source, count, args.work, quality, args.width, args.height)
        paths = {n: images[n-1] for n in selected}
        narrations = synthesize_selected(sections, selected, args.work, settings, workers, quality)
        output.parent.mkdir(parents=True, exist_ok=True)
        assemble_video(args, sections, selected, paths, narrations, output, settings, quality)
        log.report()
    return 0


def synthesize_selected(sections, selected, work, settings, workers, quality):
    from dkvis.presentation.audio import synthesize_beat

    speech_dir = work / 'slide-speech'
    speech_dir.mkdir(exist_ok=True)

    def generate(n):
        title, text = sections[n]
        print(f'Synthesizing slide {n}: {title}', flush=True)
        raw = synthesize_beat(text, f'slide-{n:04d}', work, settings,
                              quality_cache=work / 'quality-cache')
        wav_key = quality.fingerprint(raw)[:20]
        wav = speech_dir / f'slide-{n:04d}-{wav_key}.wav'
        samples = normalized_audio(raw, wav)
        return wav, samples

    result = {}
    # Unique slide labels isolate the existing per-request caches. Parallelism
    # is across slides, not chunks within one slide; order is restored below.
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(generate, n): n for n in selected}
        try:
            for future in as_completed(futures):
                n = futures[future]
                result[n] = future.result()
                print(f'Slide {n}: {result[n][1]/RATE:.2f}s narration ready', flush=True)
        except BaseException:
            for future in futures:
                future.cancel()
            raise
    return result


def assemble_video(args, sections, selected, paths, narrations, output, settings, quality):
    from dkvis.presentation.media import assemble_narration, concat_list

    entries, clips = [], []
    frame_cursor = 0
    samples_per_frame = RATE // args.fps
    for n in selected:
        title, _ = sections[n]
        wav, sample_count = narrations[n]
        frames = (sample_count + round(args.pause*RATE) + samples_per_frame - 1)//samples_per_frame
        start = frame_cursor/args.fps
        end = (frame_cursor+frames)/args.fps
        entries.append(dict(number=n, title=title, start=start, end=end,
                            speech_end=start+sample_count/RATE, frames=frames, image=str(paths[n]),
                            builds=[dict(start=start, end=end, audio=str(wav))]))
        clips.append(static_segment(paths[n], frames, args, args.work, quality))
        frame_cursor += frames
    total = frame_cursor/args.fps
    timeline = output.with_suffix('.timeline.json')
    tag = hashlib.sha256(str(output).encode()).hexdigest()[:20]
    assembly = args.work / 'assembly' / tag
    assembly.mkdir(parents=True, exist_ok=True)
    audio = assemble_narration(entries, assembly/'narration.wav',
                               fade_ms=settings.get('postprocess',{}).get('edge_fade_ms',8.), total_seconds=total)
    concat = concat_list(clips, assembly/'video-concat.txt')
    chapters = assembly/'chapters.ffmeta'
    chapter_file(entries, chapters, output.stem)
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        temp = Path(temporary) / 'video.mp4'
        ffmpeg('-f','concat','-safe',0,'-i',concat,'-i',audio,'-f','ffmetadata','-i',chapters,
               '-map','0:v:0','-map','1:a:0','-map_metadata',2,'-map_chapters',2,
               '-c:v','copy','-c:a','aac','-b:a','128k','-movflags','+faststart',temp)
        info = json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_chapters','-of','json',str(temp)]))
        streams = {s['codec_type']:s for s in info['streams']}
        if not {'video','audio'} <= streams.keys() or len(info.get('chapters',[])) != len(entries):
            raise RuntimeError('Output missing expected streams or chapters')
        for kind in ('audio','video'):
            actual = float(streams[kind]['duration'])
            if abs(actual-total) > max(.15, 2/args.fps):
                raise RuntimeError(f'{kind} duration {actual}s differs from expected {total}s')
        temp_timeline = Path(temporary) / 'timeline.json'
        temp_timeline.write_text(json.dumps(dict(fps=args.fps, total_seconds=total, slides=entries), indent=2)+'\n')
        temp.replace(output)
        temp_timeline.replace(timeline)
    print(f'Finished: {output}\nDuration: {total/60:.2f} min; size: {output.stat().st_size/1e6:.1f} MB\nTimeline: {timeline}', flush=True)
