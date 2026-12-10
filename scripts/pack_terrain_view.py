"""Build an offline, single-file copy of the TRACE terrain viewer."""

import argparse
import base64
import hashlib
import json
import re
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ASSETS = {
    "link": {"terrain.css"},
    "script": {"terrain-view.js", "terrain-data.js", "overlay-data.js", "city-data.js"},
    "img": {"meeting-map.png", "atbasar-summer.jpg"},
}


class ViewerAssets(HTMLParser):
    def __init__(self, page: str, directory: Path):
        super().__init__(convert_charrefs=False)
        self.root = directory.resolve()
        self.offsets = [0] + [match.end() for match in re.finditer("\n", page)]
        self.edits: list[tuple[int, int, str]] = []
        self.seen: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "link" and attributes.get("rel") != "stylesheet":
            return
        if tag not in ASSETS:
            return
        key = "href" if tag == "link" else "src"
        url = attributes.get(key)
        if url is None and tag == "script":
            return
        name = (url or "").removeprefix("./")
        if name not in ASSETS[tag]:
            raise ValueError(f"Unsupported {tag} resource: {url!r}")
        path = (self.root / name).resolve(strict=True)
        if path.parent != self.root or path.name != name:
            raise ValueError(f"Resource resolves outside the expected location: {name}")
        if tag == "img":
            data = path.read_bytes()
            mime, signature = (
                ("image/jpeg", b"\xff\xd8\xff")
                if path.suffix == ".jpg"
                else ("image/png", b"\x89PNG\r\n\x1a\n")
            )
            if not data.startswith(signature):
                raise ValueError(f"Unexpected image format in {name}")
            if mime == "image/jpeg":
                metadata = json.loads((self.root / "atbasar-summer.json").read_text("utf-8"))
                bounds = [int(v) for v in (attributes.get("data-bounds") or "").split(",")]
                if (
                    metadata["bounds"] != bounds
                    or metadata["crs"] != attributes.get("data-crs")
                    or str(metadata["width"]) != attributes.get("width")
                    or str(metadata["height"]) != attributes.get("height")
                    or metadata["jpegSha256"] != hashlib.sha256(data).hexdigest()
                ):
                    raise ValueError("Satellite image or map registration differs from metadata")
            uri = f"data:{mime};base64," + base64.b64encode(data).decode("ascii")
            img_attrs = [(k, uri if k == "src" else v) for k, v in attrs]
            replacement = (
                "<img"
                + "".join(
                    f' {k}="{escape(v, quote=True)}"' if v is not None else f" {k}"
                    for k, v in img_attrs
                )
                + ">"
            )
        elif tag == "script":
            script = path.read_text(encoding="utf-8")
            if "</script" in script.lower():
                raise ValueError(f"Inline script terminator in {name}")
            replacement = "<script>\n" + script + "\n"
        else:
            css = path.read_text(encoding="utf-8")
            if re.search(r"</style|@import|url\s*\(", css, re.IGNORECASE):
                raise ValueError(f"Stylesheet has unsupported nested resources or markup: {name}")
            replacement = "<style>\n" + css + "\n</style>"
        line, column = self.getpos()
        start = self.offsets[line - 1] + column
        original = self.get_starttag_text()
        if original is None:
            raise ValueError(f"Could not read source tag for {name}")
        self.edits.append((start, start + len(original), replacement))
        self.seen.add(name)


def pack(source: Path) -> str:
    page = source.read_text(encoding="utf-8")
    parser = ViewerAssets(page, source.parent)
    parser.feed(page)
    parser.close()
    missing = set.union(*ASSETS.values()) - parser.seen
    if missing:
        raise ValueError(f"Missing viewer resources: {', '.join(sorted(missing))}")
    for start, end, replacement in reversed(parser.edits):
        page = page[:start] + replacement + page[end:]
    return page


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("docs/index.html"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--zip", type=Path, help="Also package ATBASAR.html in a ZIP archive")
    args = parser.parse_args()
    if args.source.resolve() == args.output.resolve():
        parser.error("Choose an output path distinct from the source page")
    if args.output.suffix.lower() != ".html":
        parser.error("Expected an .html output file")
    if args.zip and args.zip.suffix.lower() != ".zip":
        parser.error("Expected a .zip archive path")
    try:
        result = pack(args.source).encode("utf-8")
        args.output.write_bytes(result)
        if args.zip:
            member = ZipInfo("ATBASAR.html", date_time=(1980, 1, 1, 0, 0, 0))
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            with ZipFile(args.zip, "w") as archive:
                archive.writestr(member, result, compress_type=ZIP_DEFLATED, compresslevel=9)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Terrain viewer packaging failed: {exc}\n")


if __name__ == "__main__":
    main()
