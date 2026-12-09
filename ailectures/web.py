"""One local server: live packs, playback, optional synthesis, and open profiles."""

from __future__ import annotations

import asyncio
import gzip
import json
import logging
import re
import sqlite3
import threading
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from copy import deepcopy
from pathlib import Path
from uuid import uuid4
from urllib.parse import quote

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from starlette.routing import Mount, Route

from .core import Conflict, checksum, finite, qualified, digest
from .library import Library
from .audio_status import has_complete_audio, matches_preparation, published_status, request_status
from .state import ListenerState, utcnow
from .organization import categories as category_labels, collection_metadata
from .companions import available_companions
from .assets import LibraryAssets, accepts_gzip
from .slide_companions import SlideCompanionsUnavailable
from .visuals import VisualStore, lecture_figures, section_figures
from .chronology import chronology_for, collection_chronology
from .discovery import discovery_fields
from .descriptions import description_fields

STATIC = Path(__file__).with_name("static")
logger = logging.getLogger(__name__)


def collection_members(snapshot, course_id):
    key = qualified(course_id)
    collection = snapshot["listening_courses"].get(key) or snapshot["courses"][key]
    return collection["lectures"]


class SameOriginActions:
    """Apply the local-action policy to every unsafe HTTP method, including mounts.

    Non-browser clients without Origin remain supported. This is not authentication.
    Compare the request origin, not its path or mount prefix.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] not in {"GET", "HEAD", "OPTIONS"}:
            request = Request(scope)
            origins = request.headers.getlist("origin")
            expected = f"{request.url.scheme}://{request.url.netloc}"
            if (len(origins) > 1 or (origins and origins[0].rstrip("/") != expected)
                    or request.headers.get("sec-fetch-site") == "cross-site"):
                await JSONResponse(
                    {"error": "Use this library's own page for this action"}, status_code=403
                )(scope, receive, send)
                return
        await self.app(scope, receive, send)


class LazyLegacy:
    """Load the presentation viewer when a compatibility URL is opened."""

    def __init__(self, factory, disabled=lambda: False):
        self.disabled = disabled
        self.factory = factory
        self.app = None
        self.context = None
        self.lock = asyncio.Lock()

    async def __call__(self, scope, receive, send):
        if scope.get("path", "").startswith("/api/audio-"):
            await JSONResponse({"error": "Use the library's Production tools"}, status_code=404)(
                scope, receive, send
            )
            return
        if self.disabled():
            await JSONResponse(
                {"error": "Compatibility production is disabled in playback-only mode"},
                status_code=403,
            )(scope, receive, send)
            return
        async with self.lock:
            if self.app is None:
                self.app = await run_in_threadpool(self.factory)
                self.context = self.app.router.lifespan_context(self.app)
                await self.context.__aenter__()
        if scope.get("path") == "/presentations":
            scope = dict(scope, path="/", raw_path=b"/")
        await self.app(scope, receive, send)

    async def close(self):
        if self.context:
            await self.context.__aexit__(None, None, None)


def create_app(
    root,
    *,
    repository=None,
    discovery_roots=(),
    interval=2,
    tts_config=None,
    tts_profile=None,
    tts_endpoint=None,
    legacy_factory=None,
    generation_manager=None,
    playback_only=False,
    slide_companion_service=None,
    visual_root=None,
    pins=None,
    excluded=(),
    custom_reader_root=None,
    _custom_workspace=False,
    _configuration_state=None,
    _assets=None,
    _timings=None,
):
    prefix = "/custom-reader" if _custom_workspace else ""
    from .request_timings import RequestTimings, TimingRecorder
    timings = _timings or TimingRecorder()  # One recorder per server; the custom mount shares it.
    from .workspaces import CUSTOM_READER, OFFICIAL, mark_workspace, workspace_kind
    if _custom_workspace:
        mark_workspace(root, CUSTOM_READER)
    elif workspace_kind(root) != OFFICIAL:
        raise ValueError(f"{root} is a custom reader workspace; serve the official library root instead")
    else:
        try:
            mark_workspace(root, OFFICIAL)
        except OSError:
            pass  # A read-only installed library stays unmarked (treated as official).
    fixed_catalog = playback_only and not (repository or discovery_roots or pins or excluded)
    fixed_visuals = fixed_catalog and visual_root is None
    library = Library(
        root,
        repository=None if _custom_workspace else repository,
        discovery_roots=() if _custom_workspace else discovery_roots,
        interval=interval,
        pins=pins,
        excluded=excluded,
        discover=not fixed_catalog and not _custom_workspace,
        source_interval=interval,
    )
    from .settings import ServerSettings, voice_identity

    preferences = ServerSettings(_configuration_state or library.store.state)

    def playback_disabled():
        return playback_only or preferences.read()["playback_only"]

    listeners = ListenerState(library.store.state)
    legacy = (
        LazyLegacy(legacy_factory, disabled=playback_disabled)
        if legacy_factory and not playback_only
        else None
    )
    producer = generation_manager
    producer_lock = threading.Lock()
    slide_service = slide_companion_service
    assets = _assets or LibraryAssets(directory=STATIC)
    visuals = VisualStore.for_library(library, visual_root)
    catalog_cache = {}
    catalog_scopes = OrderedDict()
    catalog_lock = threading.Lock()
    cloud_cache = {}
    cloud_lock = threading.Lock()
    cleanup_previews = {}
    cleanup_task = None
    audio_audit_run = None
    audio_audit_task = None
    audio_audit_stop = threading.Event()
    # The single record of background reconciliation, read by the catalog
    # (as an operational warning) and the health projection.
    reconciliation_state = dict(last_attempt=None, last_success=None, consecutive_failures=0, error=None)
    custom_status = None

    def production():
        if playback_disabled():
            raise HTTPException(
                403,
                "Audio generation and cache clearing are disabled on this playback-only server",
            )
        return configured_production()

    def configured_production():
        nonlocal producer
        with producer_lock:
            if producer is None:
                from .production import GenerationManager

                producer = GenerationManager(
                    library,
                    config=tts_config,
                    repository=repository,
                    profile=tts_profile,
                    endpoint=tts_endpoint,
                    configuration_state=_configuration_state,
                )
            return producer

    def stop_production():
        if producer is not None:
            producer.cancel_all()
        elif (library.store.state / "production.sqlite3").exists():
            from .jobs import JobStore
            JobStore(library.store.state).cancel_all()

    def slides():
        nonlocal slide_service
        if slide_service is None:
            from .slide_companions import SlideCompanions

            slide_service = SlideCompanions(library.repository)
        return slide_service

    async def document(request):
        if request.url.path == "/" and "deck" in request.query_params and legacy:
            return RedirectResponse("/presentations?" + request.url.query)
        return assets.document(workspace=prefix, custom_reader=custom_app is not None or _custom_workspace)

    async def favicon(request):
        return RedirectResponse("/library-assets/favicon.svg")

    def audio_bookmark(request):
        track = request.query_params.get("track")
        lecture_id = request.query_params.get("lecture")
        if not track and not lecture_id:
            return RedirectResponse("/")
        track = track or "g2"
        snapshot = library.snapshot(copy=False)
        course = f"{track}:main"
        if lecture_id and f"{track}:{lecture_id}" in snapshot["lectures"]:
            path = f"/lectures/{quote(track, safe='')}/{quote(lecture_id, safe='')}"
            return RedirectResponse(path)
        if course in snapshot["courses"]:
            return RedirectResponse("/collections/" + quote(course, safe=""))
        return RedirectResponse("/")

    word_counts = {}
    authored_fields = {}
    DISCOVERY_INPUTS = ("metadata", "places", "periods", "tags", "creators", "tag_paths", "chronology")
    DESCRIPTION_INPUTS = ("metadata", "outline", "source", "description", "description_basis", "title")

    def from_authored(function, row, inputs):
        """Memoize a pure function of a row's authored fields.

        Composition shares those field objects unchanged while their release
        or source is active, so a publication that changes only recordings
        reuses every result. The key pins the objects, so ids are not reused.
        Results are shared: callers must not mutate them.
        """
        values = tuple(row.get(field) for field in inputs)
        key = (function.__name__, tuple(map(id, values)))
        cached = authored_fields.get(key)
        if cached is not None and all(a is b for a, b in zip(cached[0], values)):
            return cached[1]
        if len(authored_fields) > 50000:
            authored_fields.clear()
        result = function(row)
        authored_fields[key] = (values, result)
        return result

    def word_count(text):
        """Words in an immutable transcript string, counted once while it is shared."""
        cached = word_counts.get(id(text))
        if cached is not None and cached[0] is text:
            return cached[1]
        if len(word_counts) > 50000:
            word_counts.clear()
        count = len(text.split())
        word_counts[id(text)] = (text, count)
        return count

    def annotate(row, *, summary=False):
        words = word_count(row["transcript"])
        recordings = row.get("recordings", [])
        chronology = chronology_for(row)
        discovery = {**from_authored(discovery_fields, row, DISCOVERY_INPUTS),
                     **from_authored(description_fields, row, DESCRIPTION_INPUTS)}
        # Catalog cards do not need a copy of every source record and claim.
        row = deepcopy(
            {
                k: v
                for k, v in row.items()
                if k not in {"source", "transcript", "metadata", "sources", "visuals", "recordings"}
            }
            if summary
            else row
        )
        origin = row["origin"]
        if not summary:
            from .narration import transcript_headings

            row["transcript_headings"] = (
                [] if row.get("source_format") == "plain-text" else
                transcript_headings(row.get("source"), row["transcript"])
            )
            if "visuals" in row:
                declared_cover, placements = lecture_figures(row)
                cover = visuals.describe(declared_cover)
                inline = []
                for placement in placements:
                    if figure := visuals.describe(placement["figure"]):
                        inline.append({"after_word": placement["after_word"], "figure": figure})
                row["visuals"] = {"cover": cover, "inline": inline}
        row.update(discovery)
        row.pop("chronology", None)
        if chronology:
            row["chronology"] = chronology
        if "companions" in row:
            row["companions"] = list(available_companions(row))
        for item in row.get("companions", []):
            release = (
                "source"
                if origin.get("source")
                else origin.get("pack_release", origin["release"])
            )
            item["url"] = (
                f"/api/library/companions/{release}/{quote(row['id'], safe='')}/"
                f"{quote(item['id'], safe='')}/{item['sha256']}"
            )
            item["stale"] = (
                item.get("input_spoken_sha256", row["spoken_sha256"])
                != row["spoken_sha256"]
            )
        if summary:
            row["recordings"] = [
                dict({k: v for k, v in recording.items() if k not in {"pages", "segments", "_release"}},
                     page_count=len(recording["pages"]))
                for recording in recordings
            ]
        else:
            for rec in row.get("recordings", []):
                release = rec.pop("_release", origin["release"])
                for segment in rec["segments"]:
                    segment["url"] = (
                        f"{prefix}/api/library/media/{segment.pop('_release')}/{segment.pop('_recording')}/{segment['index']}"
                        if segment.get("_release")
                        else (
                            f"{prefix}/api/library/production/jobs/{rec['_job']}/media/{segment['index']}/{segment['sha256']}"
                            if rec.get("_job")
                            else f"{prefix}/api/library/media/{release}/{rec['id']}/{segment['index']}"
                        )
                    )
        row["words"] = words
        row["estimated_minutes"] = round(row["words"] / 145, 1)
        return row

    def catalog_scope(request):
        view = request.query_params.get("view", "full")
        if view == "collection":
            selector = qualified(request.query_params.get("id"))
        elif view == "category":
            label = request.query_params.get("id", "")
            normalized = category_labels(label)
            if not normalized or len(label) > 200:
                raise ValueError("Expected a category label")
            selector = normalized[0]
        elif view == "search":
            selector = request.query_params.get("id", "").strip().lower()
            if not selector or len(selector) > 200:
                raise ValueError("Expected a search term of up to 200 characters")
        elif view in {"navigation", "full"}:
            selector = None
        else:
            raise ValueError("Unknown catalog view")
        return view, selector

    def catalog_entry(scope, *, refresh=False, if_none_match=None, gzip_body=False, snapshot=None):
        """The cached response for one catalog scope (None when not modified)."""
        if snapshot is None:
            snapshot = library.snapshot(refresh=refresh, copy=False)
        if reconciliation_state["error"]:
            snapshot = dict(snapshot, errors=[*snapshot["errors"], reconciliation_state["error"]])
        with catalog_lock:
            identity = (snapshot["generation"], tuple(snapshot["errors"]), assets.version)
            previous = catalog_cache.get("key")
            if fixed_visuals and not refresh and previous and previous[:-1] == identity:
                visual_generation = previous[-1]
            else:
                visual_generation = digest(visuals.refresh(snapshot))
            key = (*identity, visual_generation)
            if previous != key:
                catalog_cache["key"] = key
                catalog_cache.pop("search", None)
                catalog_scopes.clear()
            etag = 'W/"' + digest([key, scope]) + '"'
            headers = {"Cache-Control": "no-cache", "ETag": etag, "Vary": "Accept-Encoding"}
            if if_none_match == etag:
                return None, headers
            if scope not in catalog_scopes:
                # Retain the shared navigation and full views plus a few recently
                # visited collections. Arbitrary scope keys cannot grow the cache.
                if len(catalog_scopes) >= 8:
                    victim = next(key for key in catalog_scopes if key[0] not in {"navigation", "full"})
                    del catalog_scopes[victim]
                catalog_scopes[scope] = {"response": catalog_response(snapshot, headers, visual_generation, *scope)}
            entry = catalog_scopes[scope]
            catalog_scopes.move_to_end(scope)
            if gzip_body and "gzip" not in entry and len(entry["response"].body) >= 1024:
                entry["gzip"] = Response(
                    gzip.compress(entry["response"].body, compresslevel=3, mtime=0),
                    media_type="application/json",
                    headers={**headers, "Content-Encoding": "gzip"},
                )
            return entry, headers

    def warm_catalog(snapshot):
        """Build the navigation catalog in the background after a change."""
        catalog_entry(("navigation", None), gzip_body=True, snapshot=snapshot)

    def catalog(request):
        refresh = request.query_params.get("refresh") == "1" and not _custom_workspace
        scope = catalog_scope(request)
        wants_gzip = accepts_gzip(request.headers.get("accept-encoding", ""))
        entry, headers = catalog_entry(scope, refresh=refresh, if_none_match=request.headers.get("if-none-match"),
                                       gzip_body=wants_gzip)
        if entry is None:
            return Response(status_code=304, headers=headers)
        if wants_gzip and "gzip" in entry:
            return entry["gzip"]
        return entry["response"]

    async def word_cloud(request):
        from .word_cloud import cloud_data, render_svg

        params = request.query_params
        top = int(params.get("top", 60))
        if not 1 <= top <= 150:
            raise ValueError("top must be between 1 and 150")
        options = dict(
            n=int(params.get("n", 2)), rank=params.get("rank", "lectures"),
            min_lectures=int(params.get("min_lectures", 2)),
            stopwords=params.get("stopwords", "none" if params.get("include_common") == "1" else "basic"),
            pack=params.get("pack") or None,
        )
        snapshot = library.snapshot(copy=False)
        key = (snapshot["generation"], tuple(options.items()))
        with cloud_lock:
            cached = cloud_cache.get(key)
        if cached is None:
            # Cache the largest selection so switching top-k does not recount
            # an entire library. Rendering a shorter SVG is inexpensive.
            cached = await run_in_threadpool(
                cloud_data, snapshot["lectures"].values(), top=150, **options
            )
            with cloud_lock:
                if any(k[0] != snapshot["generation"] for k in cloud_cache):
                    cloud_cache.clear()
                if len(cloud_cache) >= 8:
                    cloud_cache.pop(next(iter(cloud_cache)))
                cloud_cache[key] = cached
        items = cached["items"][:top]
        svg, drawn = render_svg(items)
        return JSONResponse(dict(cached, top=top, items=items, svg=svg, drawn=drawn))

    async def word_cloud_find(request):
        from .word_cloud import phrase_data

        params = request.query_params
        snapshot = library.snapshot(copy=False)
        result = await run_in_threadpool(
            phrase_data, snapshot["lectures"].values(), params.get("phrase", ""),
            pack=params.get("pack") or None, limit=15,
        )
        return JSONResponse(result)

    def catalog_search(snapshot, term):
        if "search" not in catalog_cache:
            index = {}
            for key, row in snapshot["lectures"].items():
                discovery = from_authored(discovery_fields, row, DISCOVERY_INPUTS)
                tags = dict.fromkeys(discovery["tags"] + [tag for path in discovery["tag_paths"] for tag in path])
                description = from_authored(description_fields, row, DESCRIPTION_INPUTS).get("description") or ""
                outline = row.get("outline")
                index[key] = " ".join((
                    row["title"], key, key.rsplit(":", 1)[-1], " ".join(tags), description,
                    " ".join(str(line) for line in outline) if isinstance(outline, list) else "",
                    " ".join(credit["name"] for credit in discovery["creators"]),
                )).lower()
            catalog_cache["search"] = index
        return [key for key, text in catalog_cache["search"].items() if term in text]

    def catalog_response(snapshot, headers, visual_generation, view, selector):
        courses = snapshot["listening_courses"]
        lectures = snapshot["lectures"]
        grouping = snapshot["listening_organization"]
        if view == "collection":
            keys = [selector] if selector in courses else snapshot["collection_bookmarks"].get(selector, [])
            courses = {key: courses[key] for key in keys if key in courses}
            members = dict.fromkeys(key for course in courses.values() for key in course["lectures"])
            lectures = {key: lectures[key] for key in members if key in lectures}
        elif view == "category":
            courses = {key: course for key, course in courses.items() if selector in course.get("categories", [])}
            lectures = {key: row for key, row in lectures.items() if selector in grouping[key]["categories"]}
        elif view == "search":
            matches = catalog_search(snapshot, selector)
            courses = {}
            lectures = {key: lectures[key] for key in matches[:120]}
        collections = []
        for course in courses.values():
            organization = collection_metadata(course, course["id"].split(":")[0])
            if view == "navigation":
                fields = ("id", "title", "summary", "lectures", "parent_id", "role")
                collections.append({**{key: course[key] for key in fields if key in course}, **organization})
                continue
            collection = dict(course, **organization)
            if "section_visuals" in collection:
                collection["section_visuals"] = {
                    section: figure for section, declaration in section_figures(collection).items()
                    if (figure := visuals.describe(declaration))
                }
            for field in ("browse_sections", "guide_for"):
                if field not in organization:
                    collection.pop(field, None)
            chronology = collection_chronology(collection, snapshot["lectures"])
            collection.pop("chronology", None)
            if chronology:
                collection["chronology"] = chronology
            collections.append(collection)
        items = []
        for row in lectures.values():
            if view == "navigation":
                fields = ("id", "title", "kind", "deck", "spoken_sha256", "section")
                summary = {key: row[key] for key in fields if key in row}
                summary["estimated_minutes"] = round(word_count(row["transcript"]) / 145, 1)
            else:
                summary = annotate(row, summary=True)
                if reason := row.get("metadata", {}).get("short_format_reason"):
                    summary["short_format_reason"] = reason
            earlier = snapshot["earlier_audio"].get(row["id"])
            if earlier:
                summary["earlier_audio_release"] = earlier
            # Published audio facts have one server definition; clients must
            # not reclassify recordings themselves (docs/audio-status.md).
            summary["audio_status"] = published_status(row, earlier)
            summary.update(grouping[row["id"]])
            summary["collection_id"] = snapshot["lecture_homes"].get(row["id"])
            items.append(summary)
        document = {
            "generation": snapshot["generation"],
            # Unchanged when only published audio changed (see catalog-view.mjs).
            "content_generation": snapshot.get("content_generation", snapshot["generation"]),
            "visual_generation": visual_generation,
            "lectures": items,
            "courses": collections,
        }
        if view == "search":
            document["search_total"] = len(matches)
        if view in {"full", "navigation"}:
            document.update({
                "collection_bookmarks": snapshot["collection_bookmarks"],
                "packs": snapshot["packs"] if view == "full" else [
                    {key: pack[key] for key in ("id", "title", "source") if key in pack}
                    for pack in snapshot["packs"]
                ],
                "errors": snapshot["errors"],
                "legacy": bool(legacy),
                "capabilities": {"learning_map": True, "learning_plan": True, "pack_export": True,
                                 "playback_only": playback_only,
                                 "fixed_catalog": fixed_catalog,
                                 "slide_companions": library.repository is not None or slide_companion_service is not None},
            })
        return JSONResponse(document, headers=headers)

    def health(request):
        import sys
        from .health import workspace_health

        capacity = sys.modules.get("dkvis.presentation.speech_capacity")  # Loaded only if synthesis ran.
        snapshot = library.snapshot(copy=False)
        result = workspace_health(
            library.store,
            reconciliation=dict(reconciliation_state,
                                discovery=library.store.discover, fixed_catalog=fixed_catalog),
            catalog_errors=snapshot["errors"],
            custom=custom_status,
            speech=capacity.snapshot() if capacity else [],
        )
        result.update(workspace="custom" if _custom_workspace else "official", playback_only=playback_disabled(),
                      request_timings=timings.snapshot())
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    def storage(request):
        from .storage import storage_summary

        result = storage_summary(library.store)
        result["repository_root"] = str(library.repository.root) if library.repository else None
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    def learning_map(request):
        from .graph import learning_map as build_map

        return JSONResponse(build_map(library.snapshot(copy=False), listening=True), headers={"Cache-Control": "no-cache"})

    async def learning_plan(request):
        from .graph import build_learning_map
        from .learning_plan import build_learning_plan

        payload = await body(request)
        expected_generation = payload.pop("generation", None)
        if expected_generation is not None and not isinstance(expected_generation, str):
            raise ValueError("generation must identify a learning-map snapshot")
        def compute():
            graph = build_learning_map(library.snapshot(copy=False), listening=True)
            if expected_generation is not None and expected_generation != graph["generation"]:
                raise Conflict("The lecture library changed. Refresh the learning map and rebuild the plan.")
            return build_learning_plan(graph, payload)
        return JSONResponse(await run_in_threadpool(compute), headers={"Cache-Control": "no-store"})

    async def learning_state(request):
        selected = request.path_params["profile"]
        if request.method == "GET":
            return JSONResponse(listeners.learning(selected), headers={"Cache-Control": "no-store"})
        return JSONResponse(listeners.set_learning(selected, await body(request)), headers={"Cache-Control": "no-store"})

    def slide_decks(request):
        key = qualified(request.query_params["lecture_id"])
        if key not in library.snapshot(copy=False)["lectures"]:
            raise KeyError("This lecture is not installed")
        try:
            result = slides().list_for_lecture(key)
        except KeyError:
            result = {"available": False, "items": [], "reason": "No repository slide decks are linked to this installed lecture."}
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    def slide_status(request):
        return JSONResponse(slides().status(request.path_params["deck_id"]), headers={"Cache-Control": "no-store"})

    async def slide_build(request):
        await body(request)
        result = await run_in_threadpool(slides().build, request.path_params["deck_id"])
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    def slide_html(request):
        path = slides().html_file(request.path_params["deck_id"])
        return FileResponse(path, media_type="text/html",
                            filename=path.name if request.query_params.get("download") == "1" else None,
                            headers={"Cache-Control": "no-store"})

    async def deployment(request):
        from .deployment import deployment_plan, browser_deployment
        from .maintenance import media_lock
        payload = await body(request)
        def perform():
            with media_lock(library.store.root):
                if payload.get("preview", False):
                    return deployment_plan(library, payload["selection"])
                return browser_deployment(
                    library, payload["selection"], title=payload.get("title", "Selected lecture library"),
                    visual_root=visual_root,
                )
        result = await run_in_threadpool(perform)
        if result.get("id"): result["url"] = "/api/library/exports/"+result["id"]
        return JSONResponse(result,headers={"Cache-Control":"no-store"})

    async def garbage_preview(request):
        from .garbage import garbage_plan
        if request.method == "GET":
            return JSONResponse(
                await run_in_threadpool(garbage_plan, library),
                headers={"Cache-Control": "no-store"},
            )

        nonlocal cleanup_task
        if cleanup_task is None or cleanup_task.done():
            preview_id = uuid4().hex
            preview = {
                "id": preview_id,
                "state": "running",
                "progress": {"stage": "catalog", "checked": 0, "total": None},
            }
            cleanup_previews[preview_id] = preview
            if len(cleanup_previews) > 2:
                cleanup_previews.pop(next(iter(cleanup_previews)))
            loop = asyncio.get_running_loop()

            def report_progress(stage, checked, total):
                loop.call_soon_threadsafe(
                    preview.update,
                    {"progress": {"stage": stage, "checked": checked, "total": total}},
                )

            async def scan():
                try:
                    plan = await run_in_threadpool(garbage_plan, library, report_progress=report_progress)
                except (OSError, ValueError, sqlite3.Error) as exc:
                    preview.update(state="failed", error=str(exc))
                except Exception:
                    logger.exception("Stale audio preview failed")
                    preview.update(state="failed", error="The server could not finish the scan")
                else:
                    preview.update(state="complete", plan=plan)

            cleanup_task = asyncio.create_task(scan())
        else:
            preview = cleanup_previews[next(reversed(cleanup_previews))]
        return JSONResponse(preview, status_code=202, headers={"Cache-Control": "no-store"})

    async def audio_audit_start(request):
        from .audio_audit import audit_audio

        nonlocal audio_audit_run, audio_audit_task
        payload = await body(request)
        lecture_id = qualified(payload["lecture_id"]) if payload.get("lecture_id") else None
        recording_id = checksum(payload["recording_id"]) if payload.get("recording_id") else None
        if recording_id and not lecture_id:
            raise ValueError("Select a lecture for the recording audit")
        if lecture_id:
            require_active_custom_lecture(lecture_id)
        scope = dict(lecture_id=lecture_id, recording_id=recording_id)
        if audio_audit_task is not None and not audio_audit_task.done():
            if audio_audit_run["scope"] != scope:
                raise Conflict("An audio audit is already running in this workspace")
            return JSONResponse(audit_view(), status_code=202, headers={"Cache-Control": "no-store"})
        audio_audit_stop.clear()
        run = audio_audit_run = dict(id=uuid4().hex, state="running", scope=scope,
                                     progress=dict(checked=0, total=None))
        loop = asyncio.get_running_loop()

        def report_progress(checked, total):
            if checked in {0, total} or checked % 8 == 0:
                loop.call_soon_threadsafe(run.update, {"progress": dict(checked=checked, total=total)})

        async def scan():
            try:
                report = await run_in_threadpool(audit_audio, library, [lecture_id] if lecture_id else (),
                    recording_id=recording_id, report_progress=report_progress, cancelled=audio_audit_stop.is_set)
            except Exception as exc:
                logger.exception("Audio audit failed")
                run.update(state="failed", error=str(exc))
            else:
                run.update(state="cancelled" if report["cancelled"] else "complete", report=report)

        audio_audit_task = asyncio.create_task(scan())
        return JSONResponse(audit_view(), status_code=202, headers={"Cache-Control": "no-store"})

    def audit_view():
        if audio_audit_run is None:
            raise KeyError("No current audio audit")
        if _custom_workspace:
            scope = audio_audit_run["scope"]
            current = library.snapshot(copy=False)["lectures"]
            if scope["lecture_id"] and scope["lecture_id"] not in current:
                raise KeyError("This custom reading was discarded or does not exist")
            if report := audio_audit_run.get("report"):
                return {**audio_audit_run, "report": {**report, "findings": [
                    f for f in report["findings"] if f["lecture"] in current]}}
        return audio_audit_run

    async def audio_audit_status(request):
        if audio_audit_run is None or request.path_params["audit_id"] != audio_audit_run["id"]:
            raise KeyError("This audio audit has expired. Start another scan.")
        return JSONResponse(audit_view(), headers={"Cache-Control": "no-store"})

    async def repair_audio(request):
        payload = await body(request)
        key = qualified(payload["lecture_id"])
        require_active_custom_lecture(key)
        result = await run_in_threadpool(production().repair_blocks, key,
            checksum(payload["recording_id"]), payload["blocks"], spoken_sha256=payload.get("spoken_sha256"))
        return JSONResponse(with_request_status([result])[0], status_code=202)

    async def garbage_preview_status(request):
        preview = cleanup_previews.get(request.path_params["preview_id"])
        if preview is None:
            raise KeyError("This cleanup preview has expired. Start a new preview to scan again.")
        return JSONResponse(preview, headers={"Cache-Control": "no-store"})

    async def pack_export(request):
        from .exports import export_pack

        payload = await body(request)
        result = await run_in_threadpool(export_pack, library, payload["pack_id"], source_only=payload.get("source_only", False))
        return JSONResponse(dict(result, url=prefix + "/api/library/exports/" + result["id"]), status_code=201)

    def exported_pack(request):
        from .exports import export_file

        path, filename = export_file(library, request.path_params["export_id"])
        return FileResponse(path, media_type="application/zip", filename=filename)

    def references(request):
        from .references import reference_index

        lecture_id = request.query_params.get("lecture_id")
        release = request.query_params.get("release")
        snapshot = library.snapshot(copy=False)
        rows = snapshot["lectures"]
        if lecture_id:
            lecture_id = qualified(lecture_id)
            selected = [
                library.historical(release, lecture_id) if release else rows[lecture_id]
            ]
        elif request.query_params.get("course_id"):
            selected = [
                rows[key]
                for key in collection_members(snapshot, request.query_params["course_id"])
                if key in rows
            ]
        else:
            selected = list(rows.values())
        items = reference_index(selected)
        if request.url.path.endswith(".txt"):
            return PlainTextResponse(
                "References\n\n"
                + "\n\n".join(
                    json.dumps(item["source"], ensure_ascii=False, indent=2)
                    + "\nUsed by: "
                    + "; ".join(row["title"] for row in item["used_by"])
                    + ("\n" + "\n".join(item["reasons"]) if item["reasons"] else "")
                    for item in items
                )
            )
        return JSONResponse({"items": items}, headers={"Cache-Control": "no-store"})

    def lecture(request):
        key = qualified(request.path_params["lecture_id"])
        snapshot = library.snapshot(copy=False)
        if _custom_workspace and key not in snapshot["lectures"]:
            raise KeyError("This custom reading was discarded or does not exist")
        if key not in snapshot["lectures"]:
            key = snapshot.get("aliases", {}).get(key, key)
        release = request.query_params.get("release")
        if release:
            row = library.historical(release, key)
            row.setdefault("origin", {"release": release})
        else:
            row = snapshot["lectures"][key]
        summary = request.query_params.get("summary") == "1"
        payload = annotate(row, summary=summary)
        if playback_only and not summary:
            policy = preferences.read()
            payload["prepared_narrators"] = [prepared_preferences(rec, policy) for rec in row["recordings"]]
        payload["collection_id"] = snapshot["lecture_homes"].get(key)
        earlier = None if release else snapshot["earlier_audio"].get(key)
        if earlier:
            payload["earlier_audio_release"] = earlier
        payload["audio_status"] = published_status(row, earlier)
        headers = {"Cache-Control": "no-store", "Vary": "Accept-Encoding"}
        response = JSONResponse(payload, headers=headers)
        if len(response.body) >= 1024 and accepts_gzip(request.headers.get("accept-encoding", "")):
            return Response(gzip.compress(response.body, compresslevel=3, mtime=0),
                            media_type="application/json", headers={**headers, "Content-Encoding": "gzip"})
        return response

    def transcript(request):
        key = qualified(request.path_params["lecture_id"])
        require_active_custom_lecture(key)
        release = request.query_params.get("release")
        row = (
            library.historical(release, key)
            if release
            else library.snapshot(copy=False)["lectures"][key]
        )
        return PlainTextResponse(row["transcript"])

    def media(request):
        path, segment = library.store.media_file(
            request.path_params["release"],
            request.path_params["recording"],
            int(request.path_params["index"]),
            allow_changed=True,
            allowed_lectures=(library.snapshot(copy=False)["lectures"] if _custom_workspace else None),
        )
        return FileResponse(
            path,
            media_type=segment["media_type"],
            headers={
                "Cache-Control": "no-store" if _custom_workspace or segment.get("playback_warning") else "private, max-age=31536000, immutable",
                "ETag": '"' + segment["sha256"] + '"',
                "X-Content-Type-Options": "nosniff",
                **({"X-Playback-Warning": segment["playback_warning"]} if segment.get("playback_warning") else {}),
            },
        )

    def visual(request):
        identifier = checksum(request.path_params["digest"])
        size = request.path_params["size"]
        try:
            path, media_type = visuals.media(identifier, size)
        except KeyError:
            visuals.refresh(library.snapshot(copy=False))
            path, media_type = visuals.media(identifier, size)
        return FileResponse(path, media_type=media_type, headers={
            "Cache-Control": "private, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
        })

    def companion(request):
        from .companions import companion_file

        params = request.path_params
        key = qualified(params["lecture_id"])
        if params["release"] == "source" and library.repository:
            path, item = library.repository.companion_file(
                key, params["identifier"], params["sha256"]
            )
        else:
            row, directory = library.store.historical(params["release"], key)
            path, item = companion_file(
                directory,
                row.get("companions", []),
                params["identifier"],
                params["sha256"],
            )
        inline = request.query_params.get("view") == "1" and item["media_type"] == "text/html"
        headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
        if inline:
            headers["Content-Security-Policy"] = "sandbox allow-scripts allow-modals allow-popups"
        return FileResponse(
            path,
            media_type=item["media_type"],
            filename=None if inline else path.name,
            headers=headers,
        )

    async def profiles(request):
        if request.method == "GET":
            return JSONResponse(
                {"profiles": listeners.profiles(), "aliases": listeners.aliases()}
            )
        payload = await body(request)
        return JSONResponse(listeners.create_profile(payload["name"]), status_code=201)

    async def progress(request):
        profile = request.path_params["profile"]
        if request.method == "GET":
            return JSONResponse(
                listeners.progress(profile), headers={"Cache-Control": "no-store"}
            )
        payload = await body(request)
        qualified(payload["lecture_id"])
        if payload.get("revision") is None and isinstance(payload.get("legacy"), dict):
            # The old reader retained a page index, not a content revision.
            index = payload["legacy"].get("page_index")
            if isinstance(index, bool) or not isinstance(index, int) or index < 0:
                raise ValueError("Invalid legacy page selection")
        else:
            checksum(payload["revision"])
        if payload.get("recording_id") is not None:
            checksum(payload["recording_id"])
        result = listeners.save_progress(profile, payload)
        return JSONResponse(result, status_code=409 if result.get("conflict") else 200)

    async def reactions(request):
        profile = request.path_params["profile"]
        value = (listeners.reactions(profile) if request.method == "GET"
                 else listeners.save_reaction(profile, await body(request)))
        return JSONResponse(value, headers={"Cache-Control": "no-store"})

    async def reaction_summary(request):
        return JSONResponse(listeners.reaction_summary(), headers={"Cache-Control": "no-store"})

    async def listener_transfer(request):
        if request.method == "GET":
            return JSONResponse(
                listeners.export_listener(request.path_params["profile"])
            )
        return JSONResponse(listeners.import_listener(await body(request)))

    async def listening_queue(request):
        profile = request.path_params["profile"]
        entries = (
            listeners.queue(profile)
            if request.method == "GET"
            else listeners.edit_queue(profile, await body(request))
        )
        return JSONResponse({"entries": entries}, headers={"Cache-Control": "no-store"})

    async def feedback(request):
        if request.method == "GET":
            return JSONResponse(
                listeners.export_feedback(request.query_params.get("lecture_id"))
            )
        payload = await body(request)
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > 10000:
            raise ValueError("Enter feedback of 1–10,000 characters")
        key, release = qualified(payload["lecture_id"]), checksum(payload["release"])
        row = library.historical(release, key)
        if payload["revision"] != row["revision"]:
            raise Conflict(
                "Feedback does not match the selected historical revision; your draft is retained"
            )
        recording = None
        context = None
        if payload.get("recording_id"):
            rec = next(
                (r for r in row["recordings"] if r["id"] == payload["recording_id"]),
                None,
            )
            if rec is None:
                raise Conflict("Unknown recording for this historical revision")
            index = payload.get("segment", 0)
            segment = next((s for s in rec["segments"] if s["index"] == index), None)
            if segment is None:
                raise Conflict("Unknown recording segment")
            seconds = finite(payload.get("seconds", 0))
            if seconds > segment["duration"] + 1:
                raise ValueError("Feedback position exceeds recording duration")
            recording = {
                "id": rec["id"],
                "variant": rec["variant"],
                "segment": index,
                "seconds": seconds,
                "sha256": segment["sha256"],
            }
            context = rec["pages"][index]
        event = dict(
            id=payload.get("id", str(uuid4())),
            type="submission",
            lecture_id=key,
            release=release,
            pack_release=row.get("origin", {}).get("pack_release", release),
            revision=row["revision"],
            spoken_sha256=row["spoken_sha256"],
            recording=recording,
            text=text.strip(),
            context=context,
            transcript_snapshot=row["transcript"],
            created_at=payload.get("created_at", utcnow()),
        )
        result = listeners.add_feedback_event(event)
        return JSONResponse(result, status_code=201)

    async def feedback_status(request):
        payload = await body(request)
        event = dict(
            id=payload.get("id", str(uuid4())),
            type="status",
            lecture_id=qualified(payload["lecture_id"]),
            feedback_id=payload["feedback_id"],
            status=payload["status"],
            addressed_revision=payload.get("addressed_revision"),
            note=payload.get("note", ""),
            created_at=payload.get("created_at", utcnow()),
        )
        return JSONResponse(listeners.add_feedback_event(event), status_code=201)

    async def feedback_import(request):
        return JSONResponse({"added": listeners.import_feedback(await body(request))})

    async def pack_change(request):
        payload = await body(request)
        if payload.get("action") == "remove":
            await run_in_threadpool(library.store.remove, payload["pack_id"])
            return JSONResponse({"removed": payload["pack_id"]})
        # Paths are local operator selections; browsers cannot invoke shell commands.
        result = await run_in_threadpool(
            library.store.install, payload["path"], expected=payload.get("expected")
        )
        return JSONResponse(result, status_code=201)

    def metadata_audit(request):
        from .metadata_audit import AuditStore, structural_hints

        rows = library.snapshot(copy=False)["lectures"]
        report = AuditStore(library.store.state).report(rows)
        report["structural_hints"] = [
            dict(lecture=key, title=rows[key]["title"], hints=hints)
            for key, hints in structural_hints(rows).items()
            if hints
        ]
        if request.url.path.endswith("/export"):
            report["findings"] = [
                item
                for item in report["findings"]
                if item["decision"] == "approved" and not item["stale"]
            ]
            return JSONResponse(
                report,
                headers={
                    "Content-Disposition": 'attachment; filename="approved-metadata-proposals.json"',
                    "Cache-Control": "no-store",
                },
            )
        return JSONResponse(report, headers={"Cache-Control": "no-store"})

    async def metadata_audit_decision(request):
        from .metadata_audit import AuditStore

        payload = await body(request)
        return JSONResponse(
            await run_in_threadpool(
                AuditStore(library.store.state).decide,
                checksum(request.path_params["finding_id"]),
                payload["decision"],
                library.snapshot(copy=False)["lectures"],
            )
        )

    def production_profiles(request):
        if playback_disabled():
            return JSONResponse(
                {
                    "profiles": [],
                    "tools_available": False,
                    "playback_only": True,
                    "error": "Playback-only server: existing recordings are available; generation and cache clearing are disabled.",
                }
            )
        catalog = production().profile_catalog(probe=request.query_params.get("probe", "1") != "0")
        # Backend admission state is reported once, by /api/library/health.
        return JSONResponse(catalog)

    def production_narrators(request):
        key = qualified(request.query_params["lecture_id"])
        require_active_custom_lecture(key)
        release = request.query_params.get("release")
        row = (
            library.historical(checksum(release), key)
            if release
            else library.snapshot(copy=False)["lectures"][key]
        )
        if playback_disabled():
            policy = preferences.read()
            return JSONResponse(
                dict(
                    default_profile=policy["default_profile"],
                    profiles=[],
                    tools_available=False,
                    playback_only=True,
                    pages=next(
                        (r["pages"] for r in row["recordings"]), [row["transcript"]]
                    ),
                    choices=[
                        dict(
                            key="recording:" + r["variant"],
                            label=r.get("label") or r["variant"],
                            recording_id=r["id"],
                            recording_complete=r["complete"],
                            **prepared_preferences(r, policy),
                        )
                        for r in row["recordings"]
                    ],
                )
            )
        return JSONResponse(
            production().saved_narrators(row)
        )

    def require_active_custom_lecture(key):
        if _custom_workspace and key not in library.snapshot(copy=False)["lectures"]:
            raise KeyError("This custom reading was discarded or does not exist")

    def accessible_job_id(request):
        job_id = checksum(request.path_params["job_id"])
        if _custom_workspace:
            # Authorize from durable intent, not from a job's frozen transcript.
            # Do not initialize a TTS engine merely to check a discarded ID.
            from .jobs import JobStore

            require_active_custom_lecture(JobStore.lecture_id(library.store.state, job_id))
        return job_id

    async def production_playback(request):
        job_id = accessible_job_id(request)
        if request.method == "POST":
            payload = await body(request)
            return JSONResponse(
                await run_in_threadpool(
                    production().prioritize,
                    job_id,
                    payload["index"],
                ),
                status_code=202,
            )
        row = await run_in_threadpool(
            configured_production().playback, job_id
        )
        payload = annotate(library.remember_playback(row))
        payload["audio_status"] = published_status(row)
        return JSONResponse(
            payload,
            headers={"Cache-Control": "no-store"},
        )

    def production_media(request):
        job_id = accessible_job_id(request)
        path = configured_production().playback_file(
            job_id,
            request.path_params["index"],
            checksum(request.path_params["sha256"]),
        )
        return FileResponse(
            path, media_type="audio/ogg" if path.suffix == ".ogg" else "audio/mpeg", headers={"Cache-Control": "no-store"}
        )

    def production_voices(request):
        return JSONResponse(
            production().voices(
                request.query_params["profile"],
                probe=request.query_params.get("probe") == "1",
            ),
            headers={"Cache-Control": "no-store"},
        )

    async def register_voice(request):
        payload = await body(request)
        return JSONResponse(
            await run_in_threadpool(
                production().register_voice,
                payload["profile"],
                payload["voice"],
                payload.get("label"),
            ),
            status_code=201,
        )

    def prepared_preferences(recording, policy):
        profile, voice = voice_identity(recording)
        selected = policy["profiles"].get(profile, {})
        quick = selected.get("quick_voices")
        return dict(
            aliases=[f"tts:{profile}:{voice}"] if profile != "prepared" else [],
            quick_select=voice in quick if quick is not None else None,
            server_default=policy["default_profile"] == profile
            and selected.get("default_voice") == voice,
        )

    def settings_document(*, probe_profile=None):
        configuration = preferences.read()
        manager = configured_production()
        configured = manager.profiles(probe=False)
        profiles = {
            row["id"]: dict(row, configured=True) for row in configured["profiles"]
        }
        voices = {}
        for key, row in profiles.items():
            voices[key] = manager.voices(key, probe=key == probe_profile)
        for row in library.snapshot(copy=False)["lectures"].values():
            for recording in row["recordings"]:
                key, voice = voice_identity(recording)
                if key not in profiles:
                    profiles[key] = dict(
                        id=key,
                        label=key if key != "prepared" else "Prepared recordings",
                        configured=False,
                        voice=voice,
                        model=recording.get("generator", {}).get("model"),
                        output_format=recording.get("generator", {}).get(
                            "output_format"
                        ),
                    )
                    voices[key] = dict(voices=[], registered=[], default_voice=voice)
                if voice not in voices[key]["voices"]:
                    voices[key]["voices"].append(voice)
                if (
                    not profiles[key]["configured"]
                    and recording.get("label")
                    and not any(
                        item["voice"] == voice for item in voices[key]["registered"]
                    )
                ):
                    voices[key]["registered"].append(
                        dict(voice=voice, label=recording["label"])
                    )
        return dict(
            configuration=configuration,
            revision=digest(configuration),
            playback_only=playback_disabled(),
            playback_locked=bool(playback_only),
            profiles=list(profiles.values()),
            voices=voices,
            tools_available=configured["tools_available"],
        )

    async def server_settings(request):
        if request.method == "GET":
            return JSONResponse(await run_in_threadpool(settings_document))
        payload = await body(request)
        document = payload["configuration"]
        # Validate before applying any runtime effects.
        current = await run_in_threadpool(settings_document)
        ServerSettings.validate(document)
        if playback_only and not document.get("playback_only"):
            raise ValueError(
                "Playback-only mode was set at startup; restart without that flag to enable generation"
            )
        available = current["voices"]
        if (
            document.get("default_profile") is not None
            and document["default_profile"] not in available
        ):
            raise ValueError("Select an available profile")
        for profile, policy in document.get("profiles", {}).items():
            if profile not in available:
                if policy == current["configuration"]["profiles"].get(profile):
                    continue
                raise ValueError("Unknown voice profile")
            if not isinstance(policy, dict):
                raise ValueError("Invalid voice preferences")
            known = available[profile]["voices"]
            if (
                policy.get("default_voice") is not None
                and policy["default_voice"] not in known
            ):
                raise ValueError("Select an available default voice")
            if policy.get("quick_voices") is not None and (
                not isinstance(policy["quick_voices"], list)
                or any(v not in known for v in policy["quick_voices"])
            ):
                raise ValueError("Select available quick-select voices")
        await run_in_threadpool(
            preferences.save, document, expected=payload["revision"]
        )
        if playback_disabled() and not current["playback_only"]:
            await run_in_threadpool(stop_production)
            if custom_app is not None:
                await run_in_threadpool(custom_app.state.stop_production)
        elif not playback_disabled():
            # Resuming configured serving makes durable queued work eligible again.
            await run_in_threadpool(configured_production().tick)
        return JSONResponse(await run_in_threadpool(settings_document))

    async def settings_voices(request):
        payload = await body(request)
        profile = payload["profile"]
        manager = configured_production()
        if not any(row["id"] == profile for row in manager.profiles()["profiles"]):
            raise ValueError("Select a configured TTS profile")
        if "voice" in payload:
            await run_in_threadpool(
                manager.register_voice, profile, payload["voice"], payload.get("label")
            )
        return JSONResponse(
            await run_in_threadpool(
                settings_document,
                probe_profile=profile if payload.get("refresh") else None,
            )
        )

    def voice_profile_catalog(request):
        return JSONResponse(
            configured_production().profile_catalog(
                include_archived=request.query_params.get("archived") == "1"
            ),
            headers={"Cache-Control": "no-store"},
        )

    def voice_profile_editor(request):
        return JSONResponse(
            configured_production().profile_editor(request.path_params["profile_id"]),
            headers={"Cache-Control": "no-store"},
        )

    async def voice_profile_template(request):
        return JSONResponse(
            await run_in_threadpool(
                configured_production().save_profile,
                await body(request),
                template_only=True,
            )
        )

    async def voice_profile_preview(request):
        return JSONResponse(
            await run_in_threadpool(production().preview_profile, await body(request))
        )

    def voice_profile_preview_audio(request):
        token = request.path_params["token"]
        if not re.fullmatch(r"[a-f0-9]{32}", token):
            raise KeyError("Unknown preview")
        folder = library.store.root / "build-cache" / "profile-previews" / token
        path = next(
            (
                p
                for p in [folder / "preview.ogg", folder / "preview.mp3"]
                if p.is_file()
            ),
            None,
        )
        if path is None:
            raise KeyError("Unknown preview")
        return FileResponse(
            path, media_type="audio/ogg" if path.suffix == ".ogg" else "audio/mpeg"
        )

    async def voice_profile_save(request):
        payload = await body(request)
        return JSONResponse(
            await run_in_threadpool(configured_production().save_profile, payload),
            status_code=201,
        )

    async def voice_profile_action(request):
        payload = await body(request)
        manager = configured_production()
        manager.sync_saved_profiles()
        store = manager.saved_profile_store()
        key = request.path_params["profile_id"]
        if payload.get("action") == "default":
            store.set_default(key)
        elif payload.get("action") == "pin":
            store.set_presentation(key, quick=payload.get("quick"))
        elif payload.get("action") == "rename":
            store.set_presentation(key, label=payload.get("label"))
        elif payload.get("action") in {"archive", "restore"}:
            store.archive(key, payload["action"] == "archive")
        else:
            raise ValueError("Choose default, archive or restore")
        return JSONResponse(manager.profile_catalog())

    async def voice_profile_voices(request):
        manager = configured_production()
        key = request.path_params["backend_id"]
        if request.method == "POST":
            payload = await body(request)
            manager.sync_saved_profiles()
            backend = next(
                (
                    b
                    for b in manager.saved_profile_store().backends()
                    if b["id"] == key and b["available"]
                ),
                None,
            )
            if backend is None:
                raise ValueError("Backend unavailable")
            if payload.get("voice") is not None:
                manager.register_voice(
                    backend["anchor"], payload["voice"], payload.get("label")
                )
            return JSONResponse(
                await run_in_threadpool(
                    manager.profile_backend_voices,
                    key,
                    probe=bool(payload.get("refresh")),
                )
            )
        return JSONResponse(
            await run_in_threadpool(manager.profile_backend_voices, key)
        )

    async def voice_backend_health(request):
        return JSONResponse(await run_in_threadpool(configured_production().backend_health, request.path_params["backend_id"]),
                            headers={"Cache-Control": "no-store"})

    async def voice_reference_record(request):
        manager = production()
        # Bound the actual stream, including requests without Content-Length.
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 6 * 1024**2:
                raise HTTPException(413, "Recording upload too large")
            raw.extend(chunk)
        try:
            payload = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            raise ValueError("Expected a recording upload") from None
        if not isinstance(payload, dict):
            raise ValueError("Expected a recording upload")
        return JSONResponse(await run_in_threadpool(
            manager.save_voice_reference, request.path_params["backend_id"], payload,
        ), status_code=201, headers={"Cache-Control": "no-store"})

    async def clear_voice_cache(request):
        manager = production()
        payload = await body(request)
        if payload.get("profile_revision"):
            return JSONResponse(
                await run_in_threadpool(
                    manager.clear_saved_cache,
                    qualified(payload["lecture_id"]),
                    payload["profile"],
                    revision=payload["revision"], spoken_sha256=payload.get("spoken_sha256"),
                    profile_revision=payload["profile_revision"],
                )
            )
        return JSONResponse(
            await run_in_threadpool(
                manager.clear_voice_cache,
                qualified(payload["lecture_id"]),
                payload["profile"],
                payload.get("voice"),
                revision=payload["revision"], spoken_sha256=payload.get("spoken_sha256"),
            )
        )

    async def prepare(request):
        payload = await body(request)
        queue_options = {}
        if "coverage" in payload:
            coverage = payload["coverage"]
            ids = payload.get("lecture_ids")
            if (coverage not in ("any", "voice") or not isinstance(ids, list)
                    or any(field in payload for field in ("lecture_id", "course_id", "blocks", "base_recording_id"))):
                raise ValueError("Supply a lecture list and an audio coverage mode")
            manager = production()
            settings = dict(
                profile=payload["profile"], profile_revision=payload.get("profile_revision"),
                voice=payload.get("voice"), speed=payload.get("speed", 1),
            )

            if coverage == "any":
                settings = None

            def matches(item):
                return matches_preparation(item, settings)

            active = {
                (job["lecture_id"], job["spoken_sha256"])
                for job in await run_in_threadpool(manager.active_audio)
                if job["requested_blocks"] is None and matches(job)
            }
            snapshot = library.snapshot(copy=False)
            payload["lecture_ids"] = [
                key for key in dict.fromkeys(qualified(item) for item in ids)
                if (row := snapshot["lectures"].get(key)) and row.get("kind") == "audio"
                and (key, row["spoken_sha256"]) not in active
                and not has_complete_audio(row, settings)
            ]
            if not payload["lecture_ids"]:
                return JSONResponse({"jobs": []}, status_code=202)
            if coverage == "any":
                queue_options["skip_active_audio"] = True
        if isinstance(payload.get("profile"), str) and payload["profile"].startswith(
            "voice-"
        ):
            manager = production()
            manager.sync_saved_profiles()
            profile = manager.saved_profile_store().get(
                payload["profile"], payload.get("profile_revision")
            )
            if (
                payload.get("voice") not in (None, profile["recipe"]["config"]["voice"])
                or payload.get("speed", 1) != 1
            ):
                raise ValueError(
                    "A saved profile has a fixed voice, speaking rate and tempo; edit or duplicate the profile"
                )
            if payload.get("base_recording_id"):
                raise ValueError(
                    "Legacy recordings cannot be extended as a new recipe revision"
                )
            selection = payload.get("lecture_ids")
            if payload.get("course_id"):
                snapshot = library.snapshot(copy=False)
                selection = [
                    key
                    for key in collection_members(snapshot, payload["course_id"])
                    if key in snapshot["lectures"] and snapshot["lectures"][key].get("kind") == "audio"
                ]
            single = selection is None
            if single:
                selection = [qualified(payload["lecture_id"])]
            if not isinstance(selection, list):
                raise ValueError("Select a lecture list")
            if not single and payload.get("blocks") is not None:
                raise ValueError("Choose blocks within one lecture")
            jobs = await run_in_threadpool(
                manager.prepare_saved,
                [qualified(key) for key in selection],
                payload["profile"],
                profile_revision=profile["revision"],
                blocks=payload.get("blocks"),
                **({"revision": payload.get("revision"), "spoken_sha256": payload.get("spoken_sha256")} if single else {}),
                **queue_options,
            )
            jobs = with_request_status(jobs)
            return JSONResponse(jobs[0] if single else {"jobs": jobs}, status_code=202)
        if payload.get("course_id") or payload.get("lecture_ids"):
            if payload.get("blocks") is not None or payload.get("base_recording_id"):
                raise ValueError("Select blocks within one lecture")
            selection = payload.get("lecture_ids", [])
            if payload.get("course_id"):
                snapshot = library.snapshot(copy=False)
                selection = collection_members(snapshot, payload["course_id"])
                selection = [
                    key
                    for key in selection
                    if key in snapshot["lectures"]
                    and snapshot["lectures"][key].get("kind") == "audio"
                ]
            if not isinstance(selection, list):
                raise ValueError("Select a list of lectures or one course")
            result = await run_in_threadpool(
                production().prepare_many,
                [qualified(key) for key in selection],
                payload["profile"],
                voice=payload.get("voice"),
                speed=payload.get("speed", 1),
                **queue_options,
            )
            return JSONResponse({"jobs": with_request_status(result)}, status_code=202)
        result = await run_in_threadpool(
            production().prepare,
            qualified(payload["lecture_id"]),
            payload["profile"],
            voice=payload.get("voice"),
            speed=payload.get("speed", 1),
            revision=payload.get("revision"), spoken_sha256=payload.get("spoken_sha256"),
            **({"blocks": payload["blocks"]} if "blocks" in payload else {}),
            **(
                {"base_recording_id": payload["base_recording_id"]}
                if payload.get("base_recording_id")
                else {}
            ),
        )
        return JSONResponse(with_request_status([result])[0], status_code=202)

    def with_request_status(records):
        """Classify jobs once against the current library for every client."""
        lectures = library.snapshot(copy=False)["lectures"]
        return [dict(record, status=request_status(record, lectures.get(record["lecture_id"])))
                if "lecture_id" in record and "state" in record else record
                for record in records]

    async def job(request):
        job_id = accessible_job_id(request)
        if request.method == "DELETE":
            return JSONResponse(
                await run_in_threadpool(
                    production().cancel, job_id
                )
            )
        record = await run_in_threadpool(production().status, job_id)
        return JSONResponse(with_request_status([record])[0])

    def jobs(request):
        if playback_disabled():
            return JSONResponse({"jobs": []})
        if request.query_params.get("scope") == "current":
            # The Production poll: unfinished jobs in full, finished history
            # counted, and only the requested page of it decoded.
            limit = int(request.query_params.get("history", 0))
            if not 0 <= limit <= 500:
                raise ValueError("history must be between 0 and 500")
            if _custom_workspace:  # Small, and filtered to readings that still exist.
                current = library.snapshot(copy=False)["lectures"]
                records = [r for r in production().list() if r["lecture_id"] in current]
                finished = sorted((r for r in records if r["state"] in ("ready", "cancelled", "replaced")),
                                  key=lambda r: (-r["updated_at"], r["id"]))
                unfinished = [r for r in records if r["state"] not in ("ready", "cancelled", "replaced")]
                history, total = finished[:limit], len(finished)
            else:
                unfinished = production().current()
                history, total = production().finished(limit)
            return JSONResponse({"jobs": with_request_status(unfinished), "history": with_request_status(history),
                                 "history_total": total})
        lecture_id = request.query_params.get("lecture_id")
        records = (production().active_audio() if request.query_params.get("active") == "1"
                   else production().list(qualified(lecture_id) if lecture_id else None))
        if _custom_workspace:
            current = library.snapshot(copy=False)["lectures"]
            records = [record for record in records if record["lecture_id"] in current]
        return JSONResponse({"jobs": with_request_status(records)})

    def cancel_jobs(request):
        return JSONResponse(production().cancel_all())

    async def retry_job(request):
        job_id = accessible_job_id(request)
        return JSONResponse(
            await run_in_threadpool(production().retry, job_id),
            status_code=202,
        )

    async def reprepare_job(request):
        job_id = accessible_job_id(request)
        result = await run_in_threadpool(production().reprepare, job_id)
        return JSONResponse(with_request_status([result])[0], status_code=202)

    async def custom_readings(request):
        from .custom_reader import create_draft, history
        if request.method == "GET":
            return JSONResponse({"readings": await run_in_threadpool(history, library)},
                                headers={"Cache-Control": "no-store"})
        if playback_disabled():
            raise HTTPException(403, "Creating custom readings is disabled in playback-only mode")
        payload = await body(request)
        result = await run_in_threadpool(create_draft, library, payload.get("text"), payload.get("title"))
        return JSONResponse(result, status_code=201, headers={"Cache-Control": "no-store"})

    async def custom_discard(request):
        from .custom_reader import discard_draft
        key = qualified(request.path_params["lecture_id"])
        result = await run_in_threadpool(discard_draft, library, key)
        # The pack dependency prevents a late publish from restoring the draft.
        # Cancel its requests, without kicking unrelated work during discard.
        if producer is not None:
            for job in producer.active_audio():
                if job["lecture_id"] == key:
                    await run_in_threadpool(producer.cancel, job["id"])
        elif (library.store.state / "production.sqlite3").exists():
            from .jobs import JobStore
            queue = JobStore(library.store.state)
            for job in queue.active_audio():
                if job["lecture_id"] == key:
                    await run_in_threadpool(queue.cancel, job["id"])
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    async def body(request):
        raw = await request.body()
        if len(raw) > 8 * 1024**2:
            raise HTTPException(413, "Request too large")
        try:
            payload = await request.json()
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(400, "Expected JSON")
        if not isinstance(payload, dict):
            raise ValueError("Expected a JSON object")
        return payload

    async def error(request, exc):
        code = (
            503
            if isinstance(exc, SlideCompanionsUnavailable)
            else
            409
            if isinstance(exc, Conflict)
            else (
                404
                if isinstance(exc, (KeyError, FileNotFoundError, StopIteration))
                else 400
            )
        )
        return JSONResponse({"error": str(exc)}, status_code=code)

    async def reconcile():
        while True:
            reconciliation_state["last_attempt"] = time.time()
            try:
                # Discovery, source rescans and composition run here, never on
                # an interactive read (see lifespan).
                snapshot = await run_in_threadpool(library.refresh_in_background)
                await run_in_threadpool(warm_catalog, snapshot)
                # After the first cycle the loop owns discovery and source
                # rescans; until then reads still find what is on disk.
                library.store.reconcile_on_read = False
                library.refresh_sources_on_read = False
                if producer is None and not playback_disabled():
                    from .jobs import JobStore
                    if await run_in_threadpool(JobStore.has_pending, library.store.state):
                        production()
                if producer is not None and not playback_disabled():
                    await run_in_threadpool(producer.tick)
            except Exception as exc:
                # Keep reconciliation alive after an unexpected failure. The
                # next successful cycle clears only this operational warning.
                # asyncio.CancelledError is not an Exception and still exits.
                warning = f"Background reconciliation failed ({type(exc).__name__}): {exc}"
                if reconciliation_state["error"] != warning:
                    logger.exception("%s workspace reconciliation failed", prefix or "Official")
                reconciliation_state["error"] = warning
                reconciliation_state["consecutive_failures"] += 1
            else:
                if reconciliation_state["error"] is not None:
                    logger.info("%s workspace reconciliation recovered", prefix or "Official")
                reconciliation_state.update(error=None, last_success=time.time(), consecutive_failures=0)
            await asyncio.sleep(max(0.05, interval))

    custom_app = None
    if not _custom_workspace and not playback_only:
        from .custom_reader import workspace_root

        from .health import container_layer

        draft_root = workspace_root(root, custom_reader_root)
        if any(Path(p).resolve().is_relative_to(draft_root) for p in discovery_roots):
            raise ValueError("Official discovery roots must not include custom reader storage")
        custom_status = dict(enabled=True, root=str(draft_root), configured=custom_reader_root is not None,
                             ephemeral=container_layer(draft_root), warning=None)
        if custom_status["ephemeral"] and custom_reader_root is None:
            # Never silently keep custom readings on a container's image layer.
            custom_status.update(enabled=False, warning=(
                f"Custom reader disabled: its default root {draft_root} is on the container's "
                "ephemeral layer. Mount a persistent volume and set --custom-reader-root "
                "(or custom_reader_root in the server TOML)."))
            logger.warning(custom_status["warning"])
        else:
            if custom_status["ephemeral"]:
                custom_status["warning"] = (f"Custom reader root {draft_root} is on the container's "
                                            "ephemeral layer; readings are lost when the container is recreated")
                logger.warning(custom_status["warning"])
            custom_app = create_app(
                draft_root, repository=repository, interval=interval, tts_config=tts_config,
                tts_profile=tts_profile, tts_endpoint=tts_endpoint,
                _custom_workspace=True, _configuration_state=library.store.state, _assets=assets,
                _timings=timings,
            )

    @asynccontextmanager
    async def lifespan(app):
        from .maintenance import media_lock
        with media_lock(library.store.root):
            # Inspect durable intent without importing renderers for an ordinary reader.
            if (
                not playback_disabled()
                and (library.store.state / "production.sqlite3").exists()
            ):
                from .jobs import JobStore

                if JobStore.has_pending(library.store.state):
                    production()
            task = None if fixed_catalog else asyncio.create_task(reconcile())
            try:
                if custom_app is not None:
                    async with custom_app.router.lifespan_context(custom_app):
                        yield
                else:
                    yield
            finally:
                if task:
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
                if cleanup_task is not None:
                    await cleanup_task
                if audio_audit_task is not None:
                    audio_audit_stop.set()
                    await audio_audit_task
                if producer is not None:
                    await run_in_threadpool(producer.close)
                if legacy:
                    await legacy.close()

    routes = [
        Route(path, document)
        for path in [
            "/",
            "/courses",
            "/courses/{course_id}",
            "/collections",
            "/collections/{collection_id}",
            "/lectures",
            "/lectures/{namespace}/{local_id}",
            "/listening",
            "/packs",
            "/stats",
            "/word-cloud",
            "/feedback",
            "/references",
            "/learning-map",
            "/learning-plan",
            "/production",
            "/settings",
            "/topic-graph",
            "/metadata-audit",
        ]
    ]
    routes += [
        Route("/favicon.ico", favicon),
        Route("/audio", audio_bookmark),
        Route("/api/library/catalog", catalog),
        Route("/api/library/word-cloud", word_cloud),
        Route("/api/library/word-cloud/find", word_cloud_find),
        Route("/api/library/storage", storage),
        Route("/api/library/health", health),
        Route("/api/library/deployment", deployment, methods=["POST"]),
        Route("/api/library/storage/gc", garbage_preview, methods=["GET", "POST"]),
        Route("/api/library/storage/gc/{preview_id}", garbage_preview_status),
        Route("/api/library/learning-map", learning_map),
        Route("/api/library/learning-plan", learning_plan, methods=["POST"]),
        Route(
            "/api/listeners/{profile}/learning", learning_state, methods=["GET", "POST"]
        ),
        Route("/api/library/slide-decks", slide_decks),
        Route(
            "/api/library/slide-decks/{deck_id}/build", slide_build, methods=["POST"]
        ),
        Route("/api/library/slide-decks/{deck_id}/html", slide_html),
        Route("/api/library/slide-decks/{deck_id}", slide_status),
        Route("/api/library/exports", pack_export, methods=["POST"]),
        Route("/api/library/exports/{export_id}", exported_pack),
        Route("/api/library/references", references),
        Route("/api/library/references.txt", references),
        Route("/api/library/lectures/{lecture_id}/transcript.txt", transcript),
        Route("/api/library/lectures/{lecture_id}", lecture),
        Route("/api/library/media/{release}/{recording}/{index:int}", media),
        Route("/api/library/visuals/{digest}/{size}", visual),
        Route(
            "/api/library/companions/{release}/{lecture_id}/{identifier}/{sha256}",
            companion,
        ),
        Route("/api/listeners", profiles, methods=["GET", "POST"]),
        Route("/api/listeners/import", listener_transfer, methods=["POST"]),
        Route("/api/listeners/{profile}/export", listener_transfer),
        Route("/api/listeners/{profile}/progress", progress, methods=["GET", "POST"]),
        Route(
            "/api/listeners/{profile}/queue", listening_queue, methods=["GET", "POST"]
        ),
        Route("/api/listeners/{profile}/reactions", reactions, methods=["GET", "POST"]),
        Route("/api/library/reactions", reaction_summary),
        Route("/api/library/feedback", feedback, methods=["GET", "POST"]),
        Route("/api/library/feedback/status", feedback_status, methods=["POST"]),
        Route("/api/library/feedback/import", feedback_import, methods=["POST"]),
        Route("/api/library/packs", pack_change, methods=["POST"]),
        Route("/api/library/metadata-audit", metadata_audit),
        Route("/api/library/metadata-audit/export", metadata_audit),
        Route(
            "/api/library/metadata-audit/{finding_id}",
            metadata_audit_decision,
            methods=["POST"],
        ),
        Route("/api/library/voice-profiles",voice_profile_catalog),
        Route("/api/library/voice-profiles/template",voice_profile_template,methods=["POST"]),
        Route("/api/library/voice-profiles/preview",voice_profile_preview,methods=["POST"]),
        Route("/api/library/voice-profiles/preview/{token}",voice_profile_preview_audio),
        Route("/api/library/voice-profiles/save",voice_profile_save,methods=["POST"]),
        Route("/api/library/voice-profiles/backends/{backend_id}/voices",voice_profile_voices,methods=["GET","POST"]),
        Route("/api/library/voice-profiles/backends/{backend_id}/health",voice_backend_health),
        Route("/api/library/voice-profiles/backends/{backend_id}/references",voice_reference_record,methods=["POST"]),
        Route("/api/library/voice-profiles/{profile_id}/action",voice_profile_action,methods=["POST"]),
        Route("/api/library/voice-profiles/{profile_id}",voice_profile_editor),
        Route("/api/library/settings", server_settings, methods=["GET", "POST"]),
        Route("/api/library/settings/voices", settings_voices, methods=["POST"]),
        Route("/api/library/production", production_profiles),
        Route("/api/library/production/narrators", production_narrators),
        Route("/api/library/production/voices", production_voices),
        Route(
            "/api/library/production/voices/register", register_voice, methods=["POST"]
        ),
        Route(
            "/api/library/production/clear-cache", clear_voice_cache, methods=["POST"]
        ),
        Route("/api/library/audio-audit", audio_audit_start, methods=["POST"]),
        Route("/api/library/audio-audit/{audit_id}", audio_audit_status),
        Route("/api/library/production/repair", repair_audio, methods=["POST"]),
        Route("/api/library/production/prepare", prepare, methods=["POST"]),
        Route("/api/library/production/jobs", jobs),
        Route("/api/library/production/jobs", cancel_jobs, methods=["DELETE"]),
        Route(
            "/api/library/production/jobs/{job_id}/playback",
            production_playback,
            methods=["GET", "POST"],
        ),
        Route(
            "/api/library/production/jobs/{job_id}/media/{index:int}/{sha256}",
            production_media,
        ),
        Route(
            "/api/library/production/jobs/{job_id}/retry", retry_job, methods=["POST"]
        ),
        Route("/api/library/production/jobs/{job_id}/reprepare", reprepare_job, methods=["POST"]),
        Route("/api/library/production/jobs/{job_id}", job, methods=["GET", "DELETE"]),
        Mount("/library-assets", assets),
    ]
    if _custom_workspace:
        allowed_pages = {"/", "/lectures/{namespace}/{local_id}", "/lectures", "/listening", "/production"}
        allowed_api = {
            "/api/library/catalog", "/api/library/health", "/api/library/lectures/{lecture_id}",
            "/api/library/lectures/{lecture_id}/transcript.txt",
            "/api/library/media/{release}/{recording}/{index:int}",
            "/api/library/exports", "/api/library/exports/{export_id}",
            "/api/library/production", "/api/library/production/narrators",
            "/api/library/production/voices", "/api/library/production/prepare",
            "/api/library/audio-audit", "/api/library/audio-audit/{audit_id}",
            "/api/library/production/repair",
            "/api/library/production/clear-cache", "/api/library/production/jobs",
            "/api/library/production/jobs/{job_id}", "/api/library/production/jobs/{job_id}/retry",
            "/api/library/production/jobs/{job_id}/reprepare",
            "/api/library/production/jobs/{job_id}/playback",
            "/api/library/production/jobs/{job_id}/media/{index:int}/{sha256}",
            "/api/library/voice-profiles/backends/{backend_id}/health",
            "/api/listeners", "/api/listeners/{profile}/progress",
            "/api/listeners/{profile}/queue", "/api/listeners/{profile}/reactions",
            "/api/library/reactions",
        }
        routes = [route for route in routes if route.path in allowed_pages | allowed_api]
        routes += [
            Route("/api/library/custom-readings", custom_readings, methods=["GET", "POST"]),
            Route("/api/library/custom-readings/{lecture_id}", custom_discard, methods=["DELETE"]),
        ]
    elif custom_app is not None:
        routes.append(Mount("/custom-reader", app=custom_app))
    if legacy:
        routes.append(Mount("/", legacy))
    app = Starlette(
        routes=routes,
        lifespan=lifespan,
        # The official app measures every request, including the custom mount.
        middleware=[*([] if _custom_workspace else [Middleware(RequestTimings, recorder=timings)]),
                    Middleware(SameOriginActions)],
        exception_handlers={
            ValueError: error,
            KeyError: error,
            FileNotFoundError: error,
            StopIteration: error,
            SlideCompanionsUnavailable: error,
        },
    )
    app.state.library = library
    app.state.listeners = listeners
    app.state.custom_reader = custom_app
    app.state.stop_production = stop_production
    return app
