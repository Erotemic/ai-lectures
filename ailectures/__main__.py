"""Serve and transfer independent lecture packs without a shared registry."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
import tomllib

from .core import read_json, write_json
from .packs import PackStore, archive_release, export_release, load_release


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--library",
        type=Path,
        default=Path("library-data"),
        help="durable local packs and listener state",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument(
        "--repository", type=Path, help="also discover existing authored tracks"
    )
    serve.add_argument(
        "--config",
        type=Path,
        help="library.toml with pack_roots and optional tts_config",
    )
    serve.add_argument("--custom-reader-root", type=Path, help="Separate durable root for pasted readings (default: sibling of the official library)")
    serve.add_argument("--pack-root", action="append", type=Path, default=[])
    serve.add_argument("--visual-root", type=Path, help="Directory containing separately stored illustrations")
    serve.add_argument("--poll-interval", type=float, default=2)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=18701, help="HTTP listener port (default: %(default)s)")
    serve.add_argument("--https-port", type=int, help="Add HTTPS on this port alongside HTTP; create a local self-signed certificate unless a pair is supplied")
    serve.add_argument("--ssl-certfile", type=Path)
    serve.add_argument("--ssl-keyfile", type=Path)
    serve.add_argument("--https-name", action="append", default=[], help="Hostname or IP to include in the local self-signed certificate; repeat as needed")
    serve.add_argument("--installed-only", action="store_true", help="Use installed packs without discovering a checkout")
    serve.add_argument(
        "--playback-only",
        action="store_true",
        help="Serve existing recordings; hide and disable TTS generation and cache clearing",
    )
    serve.add_argument("--tts-config", type=Path)
    serve.add_argument("--audio-tts-profile")
    serve.add_argument("--audio-tts-endpoint")
    export = commands.add_parser("export")
    export.add_argument("--repository", type=Path)
    export.add_argument("--pack", required=True)
    export.add_argument("--output", type=Path, required=True)
    export.add_argument("--parent")
    export.add_argument("--zip", type=Path)
    export.add_argument(
        "--audio-profile", help="explicitly import matching existing legacy cache pages"
    )
    export.add_argument("--voice")
    export.add_argument("--variant", default="narrator-a-v1")
    export.add_argument("--tts-config", type=Path)
    export.add_argument("--allow-partial", action="store_true")
    export.add_argument(
        "--source-only",
        action="store_true",
        help="omit installed media from this export",
    )
    prepare = commands.add_parser("prepare")
    prepare.add_argument("--repository", type=Path)
    prepare.add_argument("--lecture", action="append", default=[])
    prepare.add_argument("--course")
    prepare.add_argument("--selection", type=Path, help="Use the same JSON selection as bundle")
    prepare.add_argument("--skip-complete", action="store_true", help="Keep any existing complete recording and prepare only the rest")
    generation_profile = prepare.add_mutually_exclusive_group(required=True)
    generation_profile.add_argument("--profile", help="Legacy TTS profile name")
    generation_profile.add_argument("--saved-profile", help="Saved rendering recipe ID from Settings")
    prepare.add_argument("--voice")
    prepare.add_argument("--speed", type=float, default=1)
    prepare.add_argument("--tts-config", type=Path)
    voices = commands.add_parser("voices", help="List saved rendering profile IDs and labels without probing the TTS service")
    voices.add_argument("--repository", type=Path)
    voices.add_argument("--tts-config", type=Path)
    voices.add_argument("--json", action="store_true")
    queue = commands.add_parser("queue", help="Persist audio jobs for declared content and selected saved voice profiles, then exit")
    queue.add_argument("--repository", type=Path)
    queue.add_argument("--selection", type=Path, help="The same JSON declaration used by curated exports")
    queue.add_argument("--pack", action="append", default=[])
    queue.add_argument("--collection", action="append", default=[])
    queue.add_argument("--lecture", action="append", default=[])
    queue.add_argument("--all", action="store_true", help="Explicitly select every audio item in the library")
    queue.add_argument("--saved-profile", action="append", required=True, metavar="PROFILE_OR_VOICE", help="Saved profile ID, exact label, or unique voice ID; repeat for multiple voices")
    queue.add_argument("--tts-config", type=Path)
    queue.add_argument("--dry-run", action="store_true")
    queue.add_argument("--json", action="store_true")
    install = commands.add_parser("install")
    install.add_argument("path", type=Path)
    install.add_argument(
        "--expected", help="active release that this update is based on"
    )
    remove = commands.add_parser("remove")
    remove.add_argument("pack_id")
    validate = commands.add_parser("validate")
    validate.add_argument("path", type=Path)
    commands.add_parser("list")
    commands.add_parser("storage")
    bundle = commands.add_parser("bundle", help="Export selected content, illustrations and published audio for a new server")
    bundle.add_argument("--installed-only", action="store_true")
    bundle.add_argument("--repository", type=Path)
    bundle.add_argument("--visual-root", type=Path, help="Directory containing separately stored illustrations")
    bundle.add_argument("--pack", action="append", default=[])
    bundle.add_argument("--collection", action="append", default=[])
    bundle.add_argument("--category", action="append", default=[])
    bundle.add_argument("--tag", action="append", default=[])
    bundle.add_argument("--lecture", action="append", default=[])
    bundle.add_argument("--selection", type=Path, help="JSON selection with packs/collections/categories/tags/lectures lists")
    bundle.add_argument("--output", type=Path)
    bundle.add_argument("--preview", action="store_true")
    bundle.add_argument("--require-complete", action="store_true", help="Refuse an export if any selected lecture lacks complete published audio")
    reclaim = commands.add_parser(
        "reclaim", help="Preview verified hard-linking of duplicate published media and removal of "
                        "leftover publication staging in this library root; explicit plan ID required to apply")
    reclaim.add_argument("--apply", metavar="PLAN_ID")
    reclaim.add_argument("--recover", action="store_true", help="Finish an interrupted reclaim run")
    reclaim.add_argument("--workers", type=int, default=4, help="Parallel checksum readers (1-16)")
    reclaim.add_argument("--details", action="store_true", help="Print every planned operation, not only the summary")
    audit = commands.add_parser(
        "integrity-audit", help="Read-only: verify every registered release, identities, reclaim receipts "
                                "and physical usage of this library root; writes only --output")
    audit.add_argument("--output", type=Path, required=True, help="Machine-readable JSON evidence file")
    audit.add_argument("--baseline", type=Path, help="An earlier audit output to compare identities with")
    audit.add_argument("--fdupes", type=Path, help="fdupes -r output, as evidence for removed staging")
    audit.add_argument("--pre-apply-listing", type=Path, help="A file listing taken before a reclaim apply")
    audit.add_argument("--workers", type=int, default=8, help="Parallel checksum readers (1-16)")
    commands.add_parser("gc-recover", help="Recover an interrupted offline audio cleanup")
    gc = commands.add_parser("gc", help="Preview stale audio; explicit plan ID required to delete")
    gc.add_argument("--installed-only", action="store_true")
    gc.add_argument("--repository", type=Path)
    gc.add_argument("--keep-days", type=float, default=30)
    gc.add_argument("--keep-text-versions", type=int, default=2)
    gc.add_argument("--apply", metavar="PLAN_ID")
    audio_audit = commands.add_parser("audio-audit", help="Find silent or unusable published audio blocks")
    audio_audit.add_argument("--installed-only", action="store_true")
    audio_audit.add_argument("--repository", type=Path)
    audio_audit.add_argument("--lecture", action="append", default=[], help="Qualified lecture ID, repeat to scan several")
    audio_audit.add_argument("--workers", type=int, default=4, help="Parallel FFmpeg decoders (default: %(default)s)")
    audio_audit.add_argument("--json", action="store_true")
    audio_audit.add_argument("--queue-repairs", action="store_true", help="Queue fresh audio only for flagged blocks in saved-profile recordings")
    audio_audit.add_argument("--tts-config", type=Path)
    backup = commands.add_parser("backup")
    backup.add_argument("output", type=Path)
    restore = commands.add_parser("restore")
    restore.add_argument("path", type=Path)
    feedback_export = commands.add_parser("feedback-export")
    feedback_export.add_argument("output", type=Path)
    feedback_export.add_argument("--lecture")
    feedback_import = commands.add_parser("feedback-import")
    feedback_import.add_argument("path", type=Path)
    cloud = commands.add_parser(
        "word-cloud", help="Inspect repeated words and n-grams in spoken lectures"
    )
    from .word_cloud import STOPWORD_MODES

    cloud.add_argument("--repository", type=Path, help="authored repository (defaults to current checkout)")
    cloud.add_argument("--pack", help="restrict to one content pack ID")
    cloud.add_argument("--lecture", help="restrict to one qualified lecture ID")
    cloud.add_argument("--n", type=int, choices=(1, 2, 3, 4), default=2, help="consecutive words per phrase")
    cloud.add_argument("--top", type=int, default=40, help="number of phrases (1-150)")
    cloud.add_argument("--rank", choices=("count", "lectures"), default="lectures")
    cloud.add_argument("--min-lectures", type=int, default=2)
    cloud.add_argument("--stopwords", choices=STOPWORD_MODES, help="stopword list (default: basic)")
    cloud.add_argument("--include-common", action="store_true", help="legacy shorthand for --stopwords none")
    cloud.add_argument("--find", help="show exact matches and example lectures for a phrase")
    cloud.add_argument("--find-only", action="store_true", help="skip cloud generation; quickly search exact phrase uses")
    cloud.add_argument("--svg", type=Path, help="save the cloud as a standalone SVG image")
    cloud.add_argument("--json", action="store_true", help="write the full result as JSON")
    from .audit_cli import add_commands

    add_commands(commands)
    from dkvis.presentation.narrated_slides import add_arguments as add_narrated_slides

    add_narrated_slides(commands.add_parser(
        "narrate-slides", help="Render external slides with independently supplied narration (no library import)"
    ))
    args = parser.parse_args(argv)
    if args.command == "narrate-slides":
        from dkvis.presentation.narrated_slides import run_command

        try:
            return run_command(args)
        except (ValueError, RuntimeError, OSError) as exc:
            parser.exit(1, f"ERROR: {exc}\n")
    repository = getattr(args, "repository", None)
    # Workspace scope, applied once for every command: a custom reader root
    # never composes repository or discovered sources (as its server does).
    from .workspaces import CUSTOM_READER, workspace_kind
    custom_root = workspace_kind(args.library) == CUSTOM_READER
    if custom_root and repository is not None:
        parser.exit(1, "--repository does not apply to a custom reader workspace\n")
    if repository is None and not custom_root and not getattr(args,"installed_only",False) and any((Path.cwd() / name).is_dir() for name in ("content", "draft-stages")):
        repository = Path.cwd()

    def open_library():
        from .library import Library
        return Library(args.library, repository=repository, discover=not custom_root)

    def open_store():
        return PackStore(args.library, discover=not custom_root)
    from contextlib import ExitStack
    from .maintenance import media_lock
    leases = ExitStack()
    try:
        if args.command == "word-cloud":
            from .word_cloud import cloud_data, phrase_data
            if repository:
                from .catalog import RepositoryCatalog

                packs = RepositoryCatalog(repository).snapshot(copy=False)
                rows = [
                    dict(row, origin={"pack": namespace})
                    for namespace, pack in packs.items()
                    for row in pack["lectures"].values()
                ]
            else:
                from .library import Library

                rows = list(open_library().snapshot(copy=False)["lectures"].values())
            if args.find_only and not args.find:
                raise ValueError("--find-only requires --find")
            if args.find_only and args.svg:
                raise ValueError("--find-only cannot produce --svg")
            data = None if args.find_only else cloud_data(
                rows, n=args.n, top=args.top, pack=args.pack, lecture=args.lecture,
                rank=args.rank, min_lectures=args.min_lectures,
                include_common=args.include_common, stopwords=args.stopwords,
            )
            found = phrase_data(rows, args.find, pack=args.pack, lecture=args.lecture) if args.find else None
            if args.svg:
                output = args.svg.expanduser()
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_text(data["svg"] + "\n", encoding="utf-8")
            if args.json:
                print(json.dumps(dict(data or {}, lookup=found), indent=2, ensure_ascii=False))
            else:
                if data:
                    print(f"{data['lectures']:,} lectures, {data['words']:,} spoken words; "
                      f"{data['distinct_phrases']:,} distinct {args.n}-grams")
                if data:
                    print(f"{'Occurrences':>11} {'Lectures':>9} {'Per 10k':>9}  Phrase")
                for item in data["items"] if data else []:
                    print(f"{item['count']:>11,} {item['lectures']:>9,} "
                          f"{item['per_10k']:>9.2f}  {item['phrase']}")
                if found:
                    print(f"\n{found['phrase']}: {found['count']:,} occurrences "
                          f"in {found['lectures']:,} lectures ({found['per_10k']:.2f} per 10k words)")
                    for hit in found["examples"]:
                        print(f"  {hit['count']:>3}  {hit['id']}: {hit['title']}")
                        print(f"       {hit['excerpt']}")
                if args.svg:
                    print(f"SVG: {output}")
            return 0
        if args.command == "metadata-audit":
            from .audit_cli import run

            return run(args, repository)
        if args.command in {"bundle","export","backup","prepare","queue","install","remove"}:
            leases.enter_context(media_lock(args.library))
        if args.command == "serve":
            import uvicorn
            from .serving import quiet_catalog_polls, run_http_https
            from .web import create_app

            config = {}
            if args.config:
                config = tomllib.loads(args.config.read_text())
            config_base = args.config.resolve().parent if args.config else Path.cwd()
            https = config.get("https", {})
            if not isinstance(https, dict):
                raise ValueError("The https configuration must be a TOML table")
            https_port = args.https_port if args.https_port is not None else https.get("port")
            certfile = args.ssl_certfile or (config_base / https["certfile"] if https.get("certfile") else None)
            keyfile = args.ssl_keyfile or (config_base / https["keyfile"] if https.get("keyfile") else None)
            configured_names = https.get("names", [])
            if not isinstance(configured_names, list) or not all(isinstance(value, str) for value in configured_names):
                raise ValueError("https.names must be a list of hostnames or IP addresses")
            https_names = [*configured_names, *args.https_name]
            if https_port is None and (certfile or keyfile or https_names):
                raise ValueError("Specify --https-port to enable the additional HTTPS listener")
            if https_port is not None:
                if type(https_port) is not int or not 0 <= https_port <= 65535 or not 0 <= args.port <= 65535:
                    raise ValueError("Listener ports must be between 0 and 65535")
                if args.port == https_port and args.port != 0:
                    raise ValueError("HTTP and HTTPS need different ports")
                from .serving import certificate_files
                certfile, keyfile = certificate_files(args.library, args.host, certfile=certfile, keyfile=keyfile, names=https_names)
            roots = [
                config_base / p for p in config.get("pack_roots", [])
            ] + args.pack_root
            tts_config = args.tts_config or (
                config_base / config["tts_config"] if config.get("tts_config") else None
            )
            legacy_factory = None
            if repository and (repository / "dkvis").is_dir():

                def legacy_factory():
                    from dkvis.presentation.serve import create_app as legacy_app

                    return legacy_app(
                        repository / "renders",
                        audio_reader=False,
                    )

            app = create_app(
                args.library,
                repository=repository,
                discovery_roots=roots,
                interval=args.poll_interval,
                playback_only=args.playback_only or config.get("playback_only", False),
                tts_config=tts_config,
                tts_profile=args.audio_tts_profile,
                tts_endpoint=args.audio_tts_endpoint,
                pins=config.get("pins"),
                excluded=config.get("excluded", []),
                visual_root=args.visual_root or (
                    config_base / config["visual_root"] if config.get("visual_root") else None
                ),
                legacy_factory=legacy_factory,
                custom_reader_root=args.custom_reader_root or (
                    config_base / config["custom_reader_root"] if config.get("custom_reader_root") else None
                ),
            )
            print(f"AI Lectures: http://{args.host}:{args.port}/", flush=True)
            with quiet_catalog_polls():
                if https_port is None:
                    uvicorn.run(app, host=args.host, port=args.port)
                else:
                    print(f"AI Lectures: https://{args.host}:{https_port}/", flush=True)
                    if not args.ssl_certfile and not https.get("certfile"):
                        print("Local self-signed HTTPS: accept the browser certificate warning, then allow microphone access.", flush=True)
                    run_http_https(app, host=args.host, port=args.port, https_port=https_port, certfile=certfile, keyfile=keyfile)
        elif args.command in {"voices", "queue"}:
            from .library import Library
            from .production import GenerationManager
            manager = GenerationManager(open_library(), config=args.tts_config, repository=repository)
            try:
                if args.command == "voices":
                    profiles = manager.profile_catalog()["profiles"]
                    if args.json:
                        print(json.dumps(profiles, indent=2))
                    else:
                        print("ID\tLabel\tVoice\tAvailable")
                        for profile in profiles:
                            print(f"{profile['id']}\t{profile['label']}\t{profile['voice']}\t{profile['available']}")
                else:
                    from .generation_queue import queue_audio
                    selection = read_json(args.selection) if args.selection else {}
                    if not isinstance(selection, dict):
                        raise ValueError("The content declaration must be a JSON object")
                    for field, values in (("packs", args.pack), ("collections", args.collection), ("lectures", args.lecture)):
                        if values:
                            if not isinstance(selection.get(field, []), list):
                                raise ValueError(f"{field} must be a list")
                            selection[field] = [*selection.get(field, []), *values]
                    report = queue_audio(manager, selection, args.saved_profile, all_audio=args.all, dry_run=args.dry_run)
                    if args.json:
                        print(json.dumps(report, indent=2))
                    else:
                        print(f"{report['lectures']} items × {report['voices']} voices; {report['complete']} item/voice pairs already complete.")
                        for profile in report['profiles']:
                            print(f"{profile['label']}: {profile['complete']} complete; {profile['requested']} jobs requested")
                        print(f"{'Would enqueue' if args.dry_run else 'Enqueued'} {report['requested']} jobs: {report['new']} new, {report['reused']} already queued/running, {report['retried']} retries.")
                        if not args.dry_run:
                            print("A running generation-enabled reader using this library and TTS configuration will consume the durable queue. View /production for progress; otherwise start make serve.")
            finally:
                manager.close()
        elif args.command == "prepare":
            from .library import Library
            from .production import GenerationManager

            library = open_library()
            snapshot = library.snapshot(copy=False)
            selection = list(args.lecture)
            if args.course:
                selection.extend(snapshot["courses"][args.course]["lectures"])
            if args.selection:
                from .deployment import select_content
                selection.extend(select_content(snapshot, read_json(args.selection)))
            selection = list(dict.fromkeys(selection))
            if not selection:
                raise ValueError("Select --lecture, --course, or --selection")
            if args.saved_profile and (args.voice is not None or args.speed != 1):
                raise ValueError("Saved profiles already fix the voice and generation speed; edit the recipe in Settings")
            if args.skip_complete:
                from .audio_status import has_complete_audio
                selection = [key for key in selection if not has_complete_audio(snapshot["lectures"][key])]
                if not selection:
                    print("All selected lectures already have complete published audio.")
                    return 0
            manager = GenerationManager(
                library, config=args.tts_config, repository=repository
            )
            try:
                requested = (manager.prepare_saved(selection, args.saved_profile)
                             if args.saved_profile else manager.prepare_many(
                                 selection, args.profile, voice=args.voice, speed=args.speed))
                for job in requested:
                    lecture_id = job["lecture_id"]
                    previous = None
                    while not job["published"]:
                        inventory = job["inventory"]
                        state = (inventory["ready"], inventory["total"], job["state"])
                        if state != previous:
                            print(
                                f"{lecture_id}: {state[0]}/{state[1]} passages ready · {job['state']}",
                                flush=True,
                            )
                            previous = state
                        if job["state"] in {"failed", "cancelled", "settings_changed", "superseded", "replaced"}:
                            raise ValueError(
                                f'{lecture_id}: preparation {job["state"]}: {job.get("error") or ""}; rerun to reuse completed pages'
                            )
                        time.sleep(0.5)
                        job = manager.status(job["id"])
                    print(f'{lecture_id}: published {job["published"]}', flush=True)
            finally:
                manager.close()
        elif args.command == "bundle":
            from .deployment import deployment_plan, export_deployment
            from .library import Library
            from .maintenance import media_lock
            selection = read_json(args.selection) if args.selection else dict(packs=args.pack,collections=args.collection,categories=args.category,tags=args.tag,lectures=args.lecture)
            library = open_library()
            with media_lock(args.library):
                if args.preview:
                    result = deployment_plan(library,selection)
                else:
                    if not args.output: raise ValueError("Specify --output BUNDLE.zip, or use --preview")
                    result = export_deployment(library,selection,args.output,require_complete=args.require_complete,visual_root=args.visual_root)
            print(json.dumps(result,indent=2))
        elif args.command == "integrity-audit":
            from .integrity_audit import audit_library, summary

            if not 1 <= args.workers <= 16:
                raise ValueError("Set --workers between 1 and 16")
            if args.output.resolve().is_relative_to(Path(args.library).resolve()):
                raise ValueError("Write the audit output outside the library root")
            report = audit_library(
                args.library, baseline=json.loads(args.baseline.read_text()) if args.baseline else None,
                fdupes=args.fdupes, listing=args.pre_apply_listing, workers=args.workers,
                report_progress=lambda stage, done, total: print(f"Audit {stage}: {done}/{total}", file=sys.stderr, flush=True))
            args.output.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
            print(json.dumps(summary(report), indent=2))
        elif args.command == "reclaim":
            from .reclaim import apply_reclaim, plan_reclaim, recover_reclaim

            if not 1 <= args.workers <= 16:
                raise ValueError("Set --workers between 1 and 16")
            store = PackStore(args.library, discover=False)

            def progress(stage, done, total):
                print(f"Reclaim {stage}: {done}/{total}", file=sys.stderr, flush=True)
            if args.recover:
                with media_lock(args.library, exclusive=True):
                    result = recover_reclaim(store)
            elif args.apply:
                result = apply_reclaim(store, args.apply, report_progress=progress)
            else:
                with media_lock(args.library):
                    result = plan_reclaim(store, workers=args.workers, report_progress=progress)
                if not args.details:
                    result = {key: value for key, value in result.items() if key != "operations"}
                    result["findings"] = result["findings"][:50]
                    result["retained"] = result["retained"][:50]
                    result["plan_file"] = str(store.state / "reclaim-plans" / f"{result['plan_id']}.json")
            print(json.dumps(result, indent=2))
        elif args.command == "gc-recover":
            from .garbage import recover_garbage
            from .library import Library
            with media_lock(args.library,exclusive=True):
                print(json.dumps(recover_garbage(open_library()),indent=2))
        elif args.command == "gc":
            from .garbage import garbage_plan, collect_garbage
            from .library import Library
            library = open_library()
            policy = dict(keep_days=args.keep_days,keep_text_versions=args.keep_text_versions)
            result = collect_garbage(library,args.apply,**policy) if args.apply else garbage_plan(library,**policy)
            print(json.dumps(result,indent=2))
        elif args.command == "audio-audit":
            from .audio_audit import audit_audio, queue_repairs
            from .library import Library

            last_update = 0.0

            def progress(checked, total):
                nonlocal last_update
                now = time.monotonic()
                if checked in {0, total} or now - last_update >= 5:
                    print(f"Audio audit: {checked}/{total} files checked", file=sys.stderr, flush=True)
                    last_update = now

            with media_lock(args.library):
                print("Audio audit: reading the current catalog", file=sys.stderr, flush=True)
                library = open_library()
                report = audit_audio(library, args.lecture, workers=args.workers, report_progress=progress)
                if args.queue_repairs:
                    report["repairs"] = {"queued": [], "skipped": []}
                    if report["findings"]:
                        from .production import GenerationManager

                        manager = GenerationManager(library, config=args.tts_config, repository=repository)
                        try:
                            report["repairs"] = queue_repairs(manager, report["findings"])
                        finally:
                            manager.close()
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                print(f"{report['files_checked']} files checked, {len(report['findings'])} flagged blocks")
                for item in report["findings"]:
                    level = f" ({item['rms_dbfs']:.1f} dBFS)" if item.get("rms_dbfs") is not None else ""
                    print(f"{item['lecture']} · {item['label']} · block {item['block'] + 1}: {item['issue'].replace('_', ' ')}{level}")
                    print(f"  {item['path']}")
                if repairs := report.get("repairs"):
                    for repair in repairs["queued"]:
                        print(f"Queued {repair['lecture']} as job {repair['job']}")
                    for repair in repairs["skipped"]:
                        print(f"Could not queue {repair['lecture']}: {repair['reason']}")
        elif args.command == "backup":
            from .storage import backup_library

            print(
                json.dumps(
                    backup_library(open_store(), args.output), indent=2
                )
            )
        elif args.command == "restore":
            from .storage import restore_library

            print(restore_library(args.path, args.library))
        elif args.command == "storage":
            from .storage import storage_summary

            print(json.dumps(storage_summary(open_store()), indent=2))
        elif args.command == "validate":
            print(json.dumps(load_release(args.path)["manifest"], indent=2))
        elif args.command == "install":
            print(
                json.dumps(
                    open_store().install(args.path, expected=args.expected),
                    indent=2,
                )
            )
        elif args.command == "remove":
            open_store().remove(args.pack_id)
        elif args.command == "list":
            snapshot = open_store().snapshot()
            print(
                json.dumps(
                    {"packs": snapshot["packs"], "lectures": len(snapshot["lectures"])},
                    indent=2,
                )
            )
        elif args.command == "export":
            media = []
            pack = None
            export_options = {"parent": args.parent}
            if repository:
                from .catalog import RepositoryCatalog

                pack = RepositoryCatalog(repository).snapshot().get(args.pack)
                if pack and not args.source_only and not args.audio_profile:
                    from .library import Library

                    library = open_library()
                    snapshot = library.snapshot()
                    for key in pack["lectures"]:
                        for recording in snapshot["lectures"][key]["recordings"]:
                            public_record = {
                                k: v for k, v in recording.items() if k != "_release"
                            }
                            files = {
                                s["path"]: library.store.media_file(
                                    recording["_release"], recording["id"], s["index"]
                                )[0]
                                for s in recording["segments"]
                            }
                            media.append((key, public_record, files))
            if pack is None:
                store = open_store()
                selected = next(r for r in store.active() if r["pack_id"] == args.pack)
                catalog = json.loads(selected["catalog"])
                original = load_release(selected["directory"])
                original_manifest = original["manifest"]
                pack = dict(id=args.pack, title=original_manifest["title"], **catalog)
                export_options = {
                    "parent": (
                        args.parent
                        if args.parent is not None
                        else original_manifest.get("parent")
                    ),
                    "kind": original_manifest.get("kind", "source"),
                    "dependencies": original_manifest.get("dependencies", {}),
                }
                media_paths = {
                    s["path"]
                    for row in catalog["lectures"].values()
                    for rec in row["recordings"]
                    for s in rec["segments"]
                }
                pack["extra_files"] = {
                    path: (Path(selected["directory"]) / path).read_bytes()
                    for path in original["checksums"]
                    if path != "catalog.json" and path not in media_paths
                }
                for key, row in (
                    pack["lectures"].items() if not args.source_only else []
                ):
                    for recording in row["recordings"]:
                        media.append(
                            (
                                key,
                                recording,
                                {
                                    s["path"]: Path(selected["directory"]) / s["path"]
                                    for s in recording["segments"]
                                },
                            )
                        )
            if args.audio_profile:
                if args.source_only:
                    raise ValueError(
                        "--source-only and --audio-profile cannot be combined"
                    )
                if not repository:
                    raise ValueError("Legacy audio import requires --repository")
                from dkvis.presentation.audio_library import AudioLectureLibrary
                from .production import recording_from_engine

                from .source_paths import pack_directory

                directory = pack_directory(repository, args.pack)
                cache = repository / "audio-cache"
                engine = AudioLectureLibrary(
                    sources=directory,
                    cache=cache if args.pack == "g2" else cache / args.pack,
                    profile=args.audio_profile,
                    config=args.tts_config,
                )
                try:
                    for key, row in pack["lectures"].items():
                        rec, files = recording_from_engine(
                            engine,
                            key.split(":")[1],
                            row,
                            variant=args.variant,
                            voice=args.voice,
                        )
                        if rec["segments"] and (rec["complete"] or args.allow_partial):
                            media.append((key, rec, files))
                finally:
                    engine.close()
            manifest = export_release(pack, args.output, media=media, **export_options)
            if args.zip:
                archive_release(args.output, args.zip)
            print(json.dumps(manifest, indent=2))
        else:
            from .state import ListenerState

            state = ListenerState(args.library / "state")
            if args.command == "feedback-export":
                write_json(args.output, state.export_feedback(args.lecture))
            elif args.command == "feedback-import":
                print(state.import_feedback(read_json(args.path)))
    except (ValueError, OSError, KeyError, StopIteration) as exc:
        parser.exit(1, f"{exc}\n")
    finally:
        leases.close()


if __name__ == "__main__":
    sys.exit(main())
