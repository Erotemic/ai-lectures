# Narrate external slides

`python -m ailectures narrate-slides` is a standalone media-production command. It does not register, publish, or import a lecture pack and does not use a library workspace. Keep private input and generated media outside the checkout. It shares the ordinary TTS profiles, pronunciation handling, request caches, cutoff retries, audio processing, gateway worker discovery, and media assembly code.

From the AI Lectures checkout:

```bash
uv run python -m ailectures narrate-slides \
    --slides ~/project/slides.pptx \
    --narration ~/project/narration.md \
    --tts-profile crall-math-dk-v2-breeze-tts2 \
    --voice crall-jon-v4 \
    --workers auto \
    --output ~/project/talk.mp4
```

## Input and synchronization

- `--slides`: a PowerPoint `.pptx`, a PDF, a single PNG/JPEG/WebP, or a directory of images. Directory inputs use natural filename order (`slide-2.png` before `slide-10.png`). Supply pre-rendered images for exact fidelity to a particular PowerPoint renderer. PPTX rendering uses an isolated LibreOffice profile followed by Poppler; PDF rendering uses Poppler. The page count must agree with the input; hidden slides may require rendering to images first.
- `--narration`: one Markdown/text file with consecutive `## Slide 1. Title`, `## Slide 2. Title`, etc. headings, or a directory of plain-text/Markdown files in the same natural order as the slides. An unsectioned text file is supported for a single slide. Narration is spoken as supplied, with headings excluded unless `--speak-headings` is set. Markdown bodies should contain only text intended to be spoken.
- Alternatively use `--from-speaker-notes` for PPTX input. Note body text is used in slide order and stops at `[Sources]` if present. Notes must already be appropriate for speech; the command does not write a script from slide content.
- The number of narration sections must equal the number of slides, even when selecting a subset. `--select 4` or `--select 1-9` chooses a preview or main presentation without changing the mapping. `--dry-run` verifies the mapping without TTS or rendering (PDF input needs `pdfinfo` even for a dry run).
- Speech duration is measured after synthesis and normalization, then rounded up to a frame boundary with `--pause` seconds of silence. Static slide segments and lossless narration are assembled in selection order. The result is an H.264/AAC MP4 with slide chapters and a sibling `.timeline.json` containing measured timing and source paths. Slides do not animate within a section.

## Parallel production and reruns

`--workers auto` uses the same `/v1/runtime` ready-worker discovery as lecture production for a Breeze TTS2 gateway, falling back to one worker on unavailable or unsupported endpoints. `--workers 2` explicitly requests two parallel slide jobs. `DKVIS_SPEECH_BACKEND_CONCURRENCY`, if set, caps this CLI's requested concurrency. Jobs are parallel across **slides**: multiple slides can keep multiple GPUs busy through the gateway, while a one-slide preview uses one worker. It does not balance across separate server URLs or coordinate global limits with another process. Synthesis still uses the existing per-chunk retry and cache logic within each slide.

The default cache is `.narrated-slides-cache` next to the output. Use `--work` for an explicit location; share the same cache between preview and full presentation. The cache holds speech chunks, audio measurements, rendered slides, video segments and timing logs. Only one render may own a cache at a time. Unchanged speech requests and verified static clips can be reused; output and timeline are published only after FFprobe checks. `--refresh-audio` regenerates selected slides. Keep the cache private, since it contains the narration and speech. The output timeline contains local paths; share the MP4 alone if the other files should remain private.

Requires existing core Python dependencies and FFmpeg/FFprobe with libx264; LibreOffice and Poppler are only needed for PPTX/PDF inputs. No Manim, VTK, library server, or new Python dependencies are required. This first version does not provide word-level animation, a web UI, or pre-recorded audio import.
