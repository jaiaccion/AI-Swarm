#!/usr/bin/env python3
"""Build teams/dist/app.zip (Teams app package).

Usage: python teams/package.py [--app-id GUID] [--bot-app-id GUID] [--public-host HOST]
Falls back to env TEAMS_APP_ID, TEAMS_BOT_APP_ID, PUBLIC_HOST.
Icons are generated with the stdlib if color.png/outline.png are missing.
"""
import argparse, json, os, re, struct, sys, zipfile, zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
GUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def _png(w, h, pixel):
    raw = b"".join(b"\x00" + b"".join(bytes(pixel(x, y)) for x in range(w)) for y in range(h))
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def color_icon():  # 192x192 blue rounded square with white circle
    n = 192
    def px(x, y):
        dx, dy = x - n / 2, y - n / 2
        if dx * dx + dy * dy < 56 * 56:
            return (255, 255, 255, 255)
        return (31, 111, 235, 255)
    return _png(n, n, px)


def outline_icon():  # 32x32 white ring on transparent
    n = 32
    def px(x, y):
        d2 = (x - 15.5) ** 2 + (y - 15.5) ** 2
        return (255, 255, 255, 255) if 7 * 7 <= d2 <= 11 * 11 else (0, 0, 0, 0)
    return _png(n, n, px)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app-id", default=os.getenv("TEAMS_APP_ID"))
    ap.add_argument("--bot-app-id", default=os.getenv("TEAMS_BOT_APP_ID"))
    ap.add_argument("--public-host", default=os.getenv("PUBLIC_HOST"))
    ap.add_argument("--panel-only", action="store_true", help="side panel only, no bot (no Entra/admin consent needed)")
    a = ap.parse_args()
    if a.panel_only:
        a.bot_app_id = a.bot_app_id or "00000000-0000-0000-0000-000000000000"
    missing = [n for n, v in (("TEAMS_APP_ID", a.app_id), ("TEAMS_BOT_APP_ID", a.bot_app_id), ("PUBLIC_HOST", a.public_host)) if not v]
    if missing:
        sys.exit("Missing: " + ", ".join(missing))
    for n, v in (("app id", a.app_id), ("bot app id", a.bot_app_id)):
        if not GUID.match(v):
            sys.exit(f"{n} must be a GUID")
    host = re.sub(r"^https?://", "", a.public_host).rstrip("/")
    text = (HERE / "manifest.template.json").read_text(encoding="utf-8")
    text = text.replace("{{APP_ID}}", a.app_id).replace("{{BOT_APP_ID}}", a.bot_app_id).replace("{{PUBLIC_HOST}}", host)
    if "{{" in text:
        sys.exit("Unfilled placeholder in manifest")
    manifest = json.loads(text)
    if a.panel_only:
        manifest.pop("bots", None)
        text = json.dumps(manifest, indent=2)
    for name, fn in (("color.png", color_icon), ("outline.png", outline_icon)):
        if not (HERE / name).exists():
            (HERE / name).write_bytes(fn())
    out = HERE / "dist"
    out.mkdir(exist_ok=True)
    zp = out / "app.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", text)
        z.write(HERE / "color.png", "color.png")
        z.write(HERE / "outline.png", "outline.png")
    print("Wrote", zp)


if __name__ == "__main__":
    main()
