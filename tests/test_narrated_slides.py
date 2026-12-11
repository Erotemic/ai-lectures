"""External narration mapping and real media production with a mock TTS gateway."""
import io
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from dkvis.presentation.narrated_slides import load_narration, parse_selection
from dkvis.presentation.speech_capacity import discover_speech_workers

ROOT = Path(__file__).resolve().parents[1]


def test_mapping(tmp_path):
    text = tmp_path / 'narration.md'
    text.write_text('## Slide 1. First\n\nOne.\n\n## Slide 2: Second\n\nTwo.\n')
    assert load_narration(text, 2) == {1: ('First', 'One.'), 2: ('Second', 'Two.')}
    assert load_narration(text, 2, speak_headings=True)[2][1] == 'Slide two. Second.\n\nTwo.'
    with pytest.raises(ValueError, match='Expected 3'):
        load_narration(text, 3)
    text.write_text('## Slide 2. Bad\n\nTwo.')
    with pytest.raises(ValueError, match='consecutive'):
        load_narration(text, 1)
    text.write_text('Plain text.')
    assert load_narration(text, 1)[1][1] == 'Plain text.'
    assert parse_selection('1,3-5', 8) == [1, 3, 4, 5]
    with pytest.raises(ValueError):
        parse_selection('3,2', 8)
    with pytest.raises(ValueError):
        parse_selection('1-4,3', 8)


@pytest.fixture
def breeze():
    requests = []
    state = {'active': 0, 'peak': 0, 'get': 0}
    lock = threading.Lock()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            with lock:
                state['get'] += 1
            data = json.dumps({'gateway': {'workers': [{'ready': True}, {'ready': True}, {'ready': False}]}}).encode()
            self.send_response(200)
            self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            with lock:
                requests.append(payload)
                state['active'] += 1
                state['peak'] = max(state['peak'], state['active'])
            try:
                time.sleep(.4)
                count = 24000 + 3000 * len(payload['input'].split())
                out = io.BytesIO()
                with wave.open(out,'wb') as stream:
                    stream.setparams((1,2,24000,0,'NONE','not compressed'))
                    stream.writeframes(b''.join(struct.pack('<h', int(2200*math.sin(2*math.pi*190*i/24000))) for i in range(count)))
                data = out.getvalue()
                self.send_response(200)
                self.send_header('Content-Type','audio/wav')
                self.send_header('Content-Length',str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            finally:
                with lock:
                    state['active'] -= 1
    server = ThreadingHTTPServer(('127.0.0.1',0), Handler)
    thread = threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}/v1/audio/speech', requests, state
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_discovery(breeze):
    endpoint, requests, state = breeze
    assert discover_speech_workers(endpoint,'breeze-tts2') == 2
    before = state['get']
    assert discover_speech_workers(endpoint,'other-model') == 1
    assert state['get'] == before
    assert not requests


@pytest.mark.skipif(not shutil.which('ffmpeg') or not shutil.which('ffprobe'), reason='FFmpeg required')
def test_cli_parallel_cache_and_video_order(tmp_path, breeze):
    endpoint, requests, state = breeze
    images = tmp_path / 'slides'
    images.mkdir()
    for n, color in [(2,b'\xff\x00\x00'), (10,b'\x00\x00\xff')]:
        ppm = tmp_path / f'{n}.ppm'
        ppm.write_bytes(b'P6\n16 16\n255\n' + color * 256)
        subprocess.run(['ffmpeg','-v','error','-y','-i',str(ppm),'-threads','1',str(images/f'slide-{n}.png')],check=True)
    narration = tmp_path / 'narration.md'
    narration.write_text('## Slide 1. First\n\nFirst speech.\n\n## Slide 2. Second\n\nSecond speech has more words.\n')
    output = tmp_path / 'test.mp4'
    work = tmp_path / 'cache'
    command = [sys.executable,'-m','ailectures','narrate-slides','--slides',str(images),
               '--narration',str(narration),'--output',str(output),'--work',str(work),
               '--tts-profile','crall-math-dk-v2-breeze-tts2','--voice','crall-jon-v4',
               '--endpoint',endpoint,'--workers','auto','--width','320','--height','180',
               '--fps','15','--preset','ultrafast']
    env = dict(os.environ)
    env.pop('DKVIS_SPEECH_BACKEND_CONCURRENCY', None)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    subprocess.run(command + ['--dry-run'], cwd=ROOT, env=env, check=True)
    assert not requests and not state['get'] and not work.exists()
    subprocess.run(command, cwd=ROOT, env=env, check=True)
    assert state['peak'] == 2
    assert len(requests) == 2
    assert {req['voice'] for req in requests} == {'crall-jon-v4'}
    timeline = json.loads(output.with_suffix('.timeline.json').read_text())
    assert [Path(e['image']).name for e in timeline['slides']] == ['slide-2.png','slide-10.png']
    assert timeline['slides'][0]['end'] == timeline['slides'][1]['start']
    assert timeline['slides'][1]['speech_end'] <= timeline['slides'][1]['end']
    probe = json.loads(subprocess.check_output(['ffprobe','-v','error','-show_chapters','-show_streams','-of','json',str(output)]))
    assert len(probe['chapters']) == 2
    assert {'video','audio'} <= {s['codec_type'] for s in probe['streams']}
    subprocess.run(command,cwd=ROOT,env=env,check=True)
    assert len(requests) == 2
