"""Pack the built page for Obsidian Publish, which serves notes and images but no other kind of file.

  python page/obsidian.py <built page directory, e.g. page/dist> <vault> [--publish-js]

Each file becomes a valid 1 x 1 PNG with the file's bytes after the IEND chunk: an image viewer shows one dark
pixel, fetch() gets every byte. Writes <vault>/assets/ocf-page.png (the page itself, index.html), ocf-det.png,
ocf-block.png, ocf-planes-1.png and ocf-planes-2.png (planes.bin in two halves, each under 10 MB), and checks that
unwrapping each one gives back the original bytes. With --publish-js it also replaces the block between the
LIGHT DEMO markers in <vault>/publish.js with page/obsidian_loader.js, which finds these files on the published
site and runs the page in a frame on any note that contains <div class="sr-ocf"></div>.
"""
import argparse
import hashlib
import os
import re
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
LOADER = os.path.join(HERE, "obsidian_loader.js")
BEGIN, END = "/* >>> LIGHT DEMO", "/* <<< LIGHT DEMO */"


def png_1x1(rgb=(0x26, 0x24, 0x1E)) -> bytes:
    """The smallest valid PNG: one pixel, 8-bit RGB."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"\x00" + bytes(rgb))) + chunk(b"IEND", b"")
    assert out.find(b"IEND") == len(out) - 8, "IEND must appear once, at the end"
    return out


def wrap(data: bytes) -> bytes:
    return png_1x1() + data


def unwrap(blob: bytes) -> bytes:
    """What the loader does: everything after the first IEND chunk (type and CRC) within the first 4 KB."""
    at = blob.find(b"IEND", 8, 4096)
    if at < 0:
        raise ValueError("not a wrapped file")
    return blob[at + 8:]


def pack(dist: str) -> dict:
    """{asset name: wrapped bytes} for the built page in dist."""
    read = lambda f: open(os.path.join(dist, f), "rb").read()
    planes = read("planes.bin")
    half = len(planes) // 2
    files = {"ocf-page.png": read("index.html"), "ocf-det.png": read("det.bin"), "ocf-block.png": read("block.bin"),
             "ocf-planes-1.png": planes[:half], "ocf-planes-2.png": planes[half:]}
    return {name: wrap(data) for name, data in files.items()}


def loader_names(js: str) -> set:
    """The asset file names the loader asks for."""
    return set(re.findall(r"assets/(ocf-[a-z0-9-]+\.png)", js))


def install_loader(publish_js: str, loader: str) -> str:
    """publish.js with the block from BEGIN to END (markers included) replaced by the loader, which carries both markers."""
    if BEGIN not in publish_js or END not in publish_js:
        raise SystemExit("publish.js has no LIGHT DEMO markers; add the two marker lines inside its main function first")
    if not (loader.strip().startswith(BEGIN) and loader.strip().endswith(END)):
        raise SystemExit("the loader must start and end with the LIGHT DEMO markers")
    head, rest = publish_js.split(BEGIN, 1)
    _, tail = rest.split(END, 1)
    return head + loader.strip() + tail


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dist")
    ap.add_argument("vault")
    ap.add_argument("--publish-js", action="store_true")
    a = ap.parse_args()
    loader = open(LOADER, encoding="utf-8").read()
    wrapped = pack(a.dist)
    if loader_names(loader) != set(wrapped):
        sys.exit("loader and packer disagree on the file names: %s vs %s" % (sorted(loader_names(loader)), sorted(wrapped)))
    assets = os.path.join(a.vault, "assets")
    os.makedirs(assets, exist_ok=True)
    total = 0
    for name, blob in sorted(wrapped.items()):
        path = os.path.join(assets, name)
        with open(path, "wb") as fh:
            fh.write(blob)
        back = unwrap(open(path, "rb").read())
        if back != unwrap(blob):
            sys.exit("%s did not read back" % path)
        total += len(blob)
        print("%-18s %10d bytes  sha256 of contents %s" % (name, len(blob), hashlib.sha256(back).hexdigest()[:16]))
    print("wrote %d files, %.1f MB, to %s" % (len(wrapped), total / 1e6, assets))
    if a.publish_js:
        path = os.path.join(a.vault, "publish.js")
        js = open(path, encoding="utf-8").read()
        new = install_loader(js, loader)
        if new != js:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(new)
            print("updated the LIGHT DEMO block in %s" % path)
        else:
            print("publish.js already has this loader")


if __name__ == "__main__":
    main()
