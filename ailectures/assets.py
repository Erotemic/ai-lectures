"""Serve a consistent browser build, including its relative module imports."""

from gzip import compress
from hashlib import sha256
from pathlib import Path

from starlette.datastructures import Headers
from starlette.responses import HTMLResponse, Response
from starlette.staticfiles import StaticFiles

from .core import digest


def accepts_gzip(header):
    encodings = {}
    for entry in header.lower().split(","):
        name, *parameters = entry.split(";")
        quality = 1.0
        for parameter in parameters:
            key, _, value = parameter.strip().partition("=")
            if key == "q":
                try:
                    quality = float(value)
                except ValueError:
                    quality = 0
        encodings[name.strip()] = 0 < quality <= 1
    return encodings.get("gzip", encodings.get("*", False))


class LibraryAssets(StaticFiles):
    def __init__(self, directory):
        super().__init__(directory=directory)
        self.files = {
            path.name: path.read_bytes()
            for path in Path(directory).iterdir()
            if path.suffix in {".mjs", ".css", ".html", ".svg"}
        }
        self.hashes = {
            name: sha256(data).hexdigest() for name, data in self.files.items()
        }
        self.version = digest(self.hashes)[:16]
        self.compressed = {
            name: compress(data, compresslevel=3, mtime=0)
            for name, data in self.files.items() if len(data) >= 1024
        }

    def document(self, *, workspace="", custom_reader=True):
        html = (
            self.files["index.html"]
            .decode("utf-8")
            .replace("/library-assets/", f"/library-assets/{self.version}/")
        )
        if workspace:
            html = html.replace('href="/api/library/catalog?', f'href="{workspace}/api/library/catalog?')
        if not custom_reader:
            html = html.replace('<a href="/custom-reader/" id="custom-reader-tab">Custom reader</a>', "")
        return HTMLResponse(html, headers={"Cache-Control": "no-cache"})

    async def get_response(self, path, scope):
        if scope["method"] not in {"GET", "HEAD"}:
            return Response(status_code=405)
        prefix, separator, filename = path.partition("/")
        versioned = bool(separator)
        name = filename if versioned else path
        if (versioned and prefix != self.version) or name not in self.files:
            return Response(status_code=404)
        headers = {
            "Cache-Control": "public, max-age=31536000, immutable"
            if versioned
            else "no-cache",
            "ETag": 'W/"' + self.hashes[name] + '"',
        }
        request = Headers(scope=scope)
        content = self.files[name]
        if name in self.compressed:
            headers["Vary"] = "Accept-Encoding"
            if accepts_gzip(request.get("accept-encoding", "")):
                content = self.compressed[name]
                headers["Content-Encoding"] = "gzip"
        if request.get("if-none-match") == headers["ETag"]:
            return Response(status_code=304, headers=headers)
        headers["Content-Length"] = str(len(content))
        media_type = (
            "text/css"
            if name.endswith(".css")
            else "text/html"
            if name.endswith(".html")
            else "image/svg+xml"
            if name.endswith(".svg")
            else "text/javascript"
        )
        return Response(
            content if scope["method"] == "GET" else b"",
            media_type=media_type,
            headers=headers,
        )
