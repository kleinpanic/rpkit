#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
rpkit.py — Minecraft Resource Pack toolkit
(analyze, edit, merge, upload to GitHub Releases, and print server.properties)

Highlights
- Analyze packs: SHA-1, size, pack.mcmeta (pack_format, description, supported_formats),
  namespaces, file count, and common extra metadata (author/credits/homepage/license/contact).
- Edit pack.mcmeta (description, pack_format, and arbitrary dotted keys via --set key=value).
- Merge multiple packs with conflict logs; choose precedence (first-wins / last-wins).
- Upload to **GitHub Releases** as an asset (public URL) and print server.properties lines:
    resource-pack=
    resource-pack-id=
    resource-pack-sha1=
    (optional) require-resource-pack= / resource-pack-prompt=
- Clean ASCII output; optional JSON logs.

Optional dependency:
  - requests  (for GitHub upload)
    python -m pip install requests
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import uuid
import zipfile
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

# Optional (for GitHub upload)
try:
    import requests  # type: ignore
except Exception:
    requests = None

VERSION = "2.1.0"

ASCII_BANNER = r"""
╔══════════════════════════════════════════════════════════╗
║                  rpkit — Resource Pack CLI               ║
╚══════════════════════════════════════════════════════════╝
"""

# --- Helper UI ---------------------------------------------------------------

def hr(ch: str = "─", n: int = 58) -> str:
    return ch * n

def kv(rows: List[Tuple[str, str]], pad: int = 24) -> str:
    return "\n".join([f"  {k:<{pad}} {v}" for k, v in rows])

def die(msg: str, code: int = 2) -> None:
    print(ASCII_BANNER)
    print("✗ Error")
    print(hr())
    print(msg)
    print(hr())
    sys.exit(code)

# --- File / hashing ----------------------------------------------------------

def ensure_zip(path: str) -> None:
    if not os.path.isfile(path):
        die(f"File not found: {path}")
    try:
        with zipfile.ZipFile(path, "r"):
            pass
    except Exception:
        die(f"Not a valid ZIP: {path}")

def sha1_file(path: str, bufsize: int = 1024 * 1024) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(bufsize)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()

def sizeof_fmt(num: int) -> str:
    size = float(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{size:.1f}{unit}"
        size /= 1024.0
    return f"{size:.1f}TB"

def validate_sha1(s: str) -> str:
    s = s.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{40}", s):
        die(f"Invalid SHA-1: '{s}' (expect 40 hex chars)")
    return s

# --- pack.mcmeta I/O ---------------------------------------------------------

def read_pack_mcmeta(zf: zipfile.ZipFile) -> Tuple[Optional[dict], Optional[str]]:
    try:
        with zf.open("pack.mcmeta") as f:
            raw = f.read().decode("utf-8", errors="replace")
            return json.loads(raw), raw
    except KeyError:
        return None, None
    except Exception:
        return None, None

def write_pack_mcmeta_in_zip(src_zip_path: str, dest_zip_path: str, new_mcmeta: dict) -> None:
    """Copy src to dest with pack.mcmeta replaced.

    Writes to a temp file next to dest and renames it into place, so dest may be
    the same path as src (in-place edit) without truncating the input first.
    """
    ensure_zip(src_zip_path)
    mcmeta_bytes = (json.dumps(new_mcmeta, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    dest_dir = os.path.dirname(os.path.abspath(dest_zip_path))
    fd, tmp = tempfile.mkstemp(suffix=".zip", dir=dest_dir)
    os.close(fd)
    try:
        with zipfile.ZipFile(src_zip_path, "r") as zin, \
             zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            written = set()
            for info in zin.infolist():
                if info.is_dir() or info.filename in written:
                    continue
                if info.filename == "pack.mcmeta":
                    data = mcmeta_bytes
                else:
                    data = zin.read(info.filename)
                zout.writestr(info.filename, data)
                written.add(info.filename)
            if "pack.mcmeta" not in written:
                zout.writestr("pack.mcmeta", mcmeta_bytes)
        os.replace(tmp, dest_zip_path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise

# --- Analyze / metadata ------------------------------------------------------

# "Community-known" mapping for resource-pack pack_format → MC version (approximate).
# This changes over time; treat as a best guess, not gospel.
PACK_FORMAT_TO_MC = {
     1: "1.6 – 1.8.x",
     2: "1.9 – 1.10.x",
     3: "1.11 – 1.12.x",
     4: "1.13 – 1.14.x",
     5: "1.15 – 1.16.1",
     6: "1.16.2 – 1.16.5",
     7: "1.17 – 1.17.1",
     8: "1.18 – 1.18.2",
     9: "1.19 – 1.19.2",
    12: "1.19.3",
    13: "1.19.4",
    15: "1.20 – 1.20.1",
    18: "1.20.2",
    22: "1.20.3 – 1.20.4",
    32: "1.20.5 – 1.20.6",
    34: "1.21 – 1.21.1",
    42: "1.21.2 – 1.21.3",
    46: "1.21.4",
    55: "1.21.5",
    63: "1.21.6",
    64: "1.21.7 – 1.21.8",
    # Note: newer versions may use higher numbers; unknowns will show as "unknown".
}

def guess_mc_version_from_pack_format(pf: Optional[int], supported_formats) -> str:
    """Return a friendly best-guess version string."""
    # Prefer supported_formats if it’s a dict with min/max
    if isinstance(supported_formats, dict):
        rmin = supported_formats.get("min")
        rmax = supported_formats.get("max")
        if isinstance(rmin, int) and isinstance(rmax, int):
            a = PACK_FORMAT_TO_MC.get(rmin, f"pf={rmin}?")
            b = PACK_FORMAT_TO_MC.get(rmax, f"pf={rmax}?")
            return f"{a} … {b}"
    if isinstance(supported_formats, int):
        return PACK_FORMAT_TO_MC.get(supported_formats, f"pf={supported_formats}?")
    if isinstance(pf, int):
        return PACK_FORMAT_TO_MC.get(pf, f"pf={pf}?")
    return "unknown"

@dataclass
class PackInfo:
    path: str
    size: int
    sha1: str
    has_mcmeta: bool
    pack_format: Optional[int] = None
    description: Optional[str] = None
    file_count: int = 0
    assets_dirs: List[str] = field(default_factory=list)
    raw_mcmeta: Optional[dict] = None
    supported_formats: Optional[object] = None
    extras: Dict[str, object] = field(default_factory=dict)

def analyze_pack(path: str) -> PackInfo:
    ensure_zip(path)
    size = os.path.getsize(path)
    digest = sha1_file(path)
    with zipfile.ZipFile(path, "r") as z:
        mc, _ = read_pack_mcmeta(z)
        pf = None
        desc = None
        supported = None
        extras: Dict[str, object] = {}
        if mc and isinstance(mc, dict):
            pack = mc.get("pack") or {}
            if isinstance(pack, dict):
                pf = pack.get("pack_format")
                desc = pack.get("description")
                supported = pack.get("supported_formats")
            # Collect common extra metadata if present
            for k in ("author", "authors", "credits", "homepage", "url", "license", "contact", "source"):
                if k in mc:
                    extras[k] = mc[k]
        file_count = 0
        assets = set()
        for i in z.infolist():
            if i.is_dir():
                continue
            file_count += 1
            if i.filename.startswith("assets/"):
                parts = i.filename.split("/")
                if len(parts) >= 2:
                    assets.add(parts[1])
    return PackInfo(
        path=path,
        size=size,
        sha1=digest,
        has_mcmeta=mc is not None,
        pack_format=pf if isinstance(pf, int) else None,
        description=desc if isinstance(desc, str) else None,
        file_count=file_count,
        assets_dirs=sorted(assets),
        raw_mcmeta=mc,
        supported_formats=supported,
        extras=extras,
    )

def print_analysis(info: PackInfo, show_mcmeta: bool = True) -> None:
    print(ASCII_BANNER)
    print("✔ Analysis")
    print(hr())
    rows = [
        ("file", os.path.abspath(info.path)),
        ("size", sizeof_fmt(info.size)),
        ("sha1", info.sha1),
        ("pack.mcmeta", "yes" if info.has_mcmeta else "no"),
        ("pack_format", str(info.pack_format) if info.pack_format is not None else "n/a"),
        ("supported_formats", json.dumps(info.supported_formats) if info.supported_formats is not None else "n/a"),
        ("version (best-guess)", guess_mc_version_from_pack_format(info.pack_format, info.supported_formats)),
        ("description", info.description or "n/a"),
        ("files", str(info.file_count)),
        ("namespaces", ", ".join(info.assets_dirs) if info.assets_dirs else "n/a"),
    ]
    print(kv(rows))

    if info.extras:
        print(hr())
        print("Extra metadata (pack.mcmeta)")
        ext_rows = []
        for k, v in info.extras.items():
            vv = v
            if isinstance(v, (dict, list)):
                vv = json.dumps(v, ensure_ascii=False)
            ext_rows.append((k, str(vv)))
        print(kv(ext_rows))

    if show_mcmeta and info.raw_mcmeta:
        print(hr())
        print("pack.mcmeta (pretty)")
        pretty = json.dumps(info.raw_mcmeta, ensure_ascii=False, indent=2)
        for line in pretty.splitlines():
            print("  " + line)
    print(hr())

# --- Edit / Merge ------------------------------------------------------------

def edit_mcmeta(src: str, out: str, set_desc: Optional[str], set_fmt: Optional[int], sets: Optional[List[str]]) -> None:
    ensure_zip(src)
    with zipfile.ZipFile(src, "r") as z:
        mc, _ = read_pack_mcmeta(z)
    if not mc or not isinstance(mc, dict):
        mc = {"pack": {}}
    pack = mc.get("pack")
    if not isinstance(pack, dict):
        pack = {}
    if set_desc is not None:
        pack["description"] = set_desc
    if set_fmt is not None:
        pack["pack_format"] = set_fmt
    mc["pack"] = pack

    # Arbitrary dotted keys: --set pack.contact.discord="mytag"  --set foo.bar=123
    if sets:
        for pair in sets:
            if "=" not in pair:
                die(f"--set expects key=value, got '{pair}'")
            key, val = pair.split("=", 1)
            cursor = mc
            parts = key.split(".")
            for p in parts[:-1]:
                if p not in cursor or not isinstance(cursor[p], dict):
                    cursor[p] = {}
                cursor = cursor[p]
            try:
                cursor[parts[-1]] = json.loads(val)
            except Exception:
                cursor[parts[-1]] = val

    dest = out or src
    if dest == "-" or dest.lower() == "stdout":
        fd, tmp = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        write_pack_mcmeta_in_zip(src, tmp, mc)
        with open(tmp, "rb") as f:
            sys.stdout.buffer.write(f.read())
        os.remove(tmp)
        return

    write_pack_mcmeta_in_zip(src, dest, mc)
    print(ASCII_BANNER)
    print("✔ pack.mcmeta updated")
    print(hr())
    print(kv([("source", os.path.abspath(src)), ("output", os.path.abspath(dest))]))
    print(hr())

def merge_packs(paths: List[str], out: str, priority: str, log_path: Optional[str],
                name: Optional[str], fmt: Optional[int], desc: Optional[str]) -> None:
    if len(paths) < 2:
        die("merge requires at least two input packs")
    for p in paths:
        ensure_zip(p)
    out_abs = os.path.abspath(out)
    if any(os.path.abspath(p) == out_abs for p in paths):
        die(f"Output {out} is also an input pack; choose a different --output.")

    first_wins = (priority == "first-wins")
    seen: Dict[str, str] = {}
    conflicts: List[Tuple[str, str, str]] = []

    # Determine merged mcmeta
    highest_fmt = -1
    for p in paths:
        with zipfile.ZipFile(p, "r") as z:
            mc, _ = read_pack_mcmeta(z)
            if mc and isinstance(mc, dict):
                pk = mc.get("pack") or {}
                if isinstance(pk, dict):
                    pf = pk.get("pack_format")
                    if isinstance(pf, int):
                        highest_fmt = max(highest_fmt, pf)

    merged_mc = {
        "pack": {
            "pack_format": fmt if isinstance(fmt, int) else (highest_fmt if highest_fmt != -1 else 22),
            "description": desc if isinstance(desc, str) else (name if name else "Merged resource pack"),
        }
    }

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        zout.writestr("pack.mcmeta", (json.dumps(merged_mc, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        # Visit packs in precedence order so the first copy of a path written is
        # the winner; later copies are logged as conflicts and skipped (no
        # duplicate entries in the output zip).
        ordered = paths if first_wins else list(reversed(paths))
        for src in ordered:
            with zipfile.ZipFile(src, "r") as zin:
                for item in zin.infolist():
                    if item.is_dir() or item.filename == "pack.mcmeta":
                        continue
                    if item.filename in seen:
                        if seen[item.filename] != src:
                            conflicts.append((item.filename, seen[item.filename], src))
                        continue
                    data = zin.read(item.filename)
                    zout.writestr(item.filename, data)
                    seen[item.filename] = src

    info = analyze_pack(out)

    print(ASCII_BANNER)
    print("✔ Merge complete")
    print(hr())
    print(kv([
        ("output", os.path.abspath(out)),
        ("size", sizeof_fmt(info.size)),
        ("sha1", info.sha1),
        ("pack_format", str(info.pack_format) if info.pack_format is not None else "n/a"),
        ("version (best-guess)", guess_mc_version_from_pack_format(info.pack_format, info.supported_formats)),
        ("files", str(info.file_count)),
    ]))
    print(hr())
    print("Protocol")
    print(kv([
        ("namespaces_count", str(len(info.assets_dirs))),
        ("conflicts", str(len(conflicts))),
        ("precedence", "first-wins" if first_wins else "last-wins"),
    ]))
    if conflicts:
        print(hr())
        print("Conflicts (winner shown by precedence):")
        for fname, winner, loser in conflicts:
            print(f"  • {fname} ← {os.path.basename(winner)} over {os.path.basename(loser)}")
    print(hr())

    if log_path:
        log = {
            "output": os.path.abspath(out),
            "sha1": info.sha1,
            "pack_format": info.pack_format,
            "version_guess": guess_mc_version_from_pack_format(info.pack_format, info.supported_formats),
            "files": info.file_count,
            "namespaces": info.assets_dirs,
            "conflicts": [
                {"file": f, "winner": winner, "loser": loser}
                for (f, winner, loser) in conflicts
            ],
        }
        with open(log_path, "w", encoding="utf-8") as f:
            json.dump(log, f, indent=2, ensure_ascii=False)

# --- server.properties -------------------------------------------------------

def compute_resource_pack_id(url: str) -> str:
    # Stable URL-based UUIDv5 mirrors the game's URL-based behavior.
    try:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, url))
    except Exception:
        h = hashlib.sha1(url.encode("utf-8")).hexdigest()
        return f"{h[0:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}{h[32:]}"

def print_server_properties(url: str, sha1_hex: str, require: Optional[bool],
                            prompt: Optional[str], pack_id: Optional[str]) -> None:
    pid = pack_id or compute_resource_pack_id(url)
    # Escape ':' for vanilla-style examples; compute outside the f-string (no backslashes in expr).
    escaped_url = url.replace(":", r"\:")
    lines = [
        ("resource-pack", escaped_url),
        ("resource-pack-id", pid),
        ("resource-pack-sha1", sha1_hex.lower()),
    ]
    if prompt is not None:
        lines.append(("resource-pack-prompt", prompt))
    if require is not None:
        lines.append(("require-resource-pack", "true" if require else "false"))

    print(ASCII_BANNER)
    print("✔ server.properties snippet")
    print(hr())
    for k, v in lines:
        print(f"{k}={v}")
    print(hr())

# --- GitHub upload -----------------------------------------------------------

def gh_upload_release_asset(zip_path: str, owner: str, repo: str, tag: str, asset_name: Optional[str]) -> str:
    """Upload to GitHub release assets; return browser_download_url."""
    if requests is None:
        die("GitHub upload requires 'requests' (pip install requests).")
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        die("Set GITHUB_TOKEN (or GH_TOKEN) with 'repo' scope to use GitHub uploads.")
    headers = {"Authorization": f"token {token}", "Accept": "application/vnd.github+json"}
    base = f"https://api.github.com/repos/{owner}/{repo}"

    # 1) get or create release
    r = requests.get(f"{base}/releases/tags/{tag}", headers=headers, timeout=60)
    if r.status_code == 404:
        r = requests.post(f"{base}/releases", headers=headers, json={"tag_name": tag, "name": tag, "prerelease": False},
                          timeout=60)
    if r.status_code >= 300:
        die(f"GitHub: create/get release failed: HTTP {r.status_code}\n{r.text}")
    rel = r.json()
    rel_id = rel["id"]

    # 2) upload asset (replace if exists)
    name = asset_name or os.path.basename(zip_path)
    # delete if already exists
    assets_resp = requests.get(f"{base}/releases/{rel_id}/assets", headers=headers, timeout=60)
    if assets_resp.status_code == 200:
        for a in assets_resp.json():
            if a.get("name") == name:
                requests.delete(f"{base}/releases/assets/{a['id']}", headers=headers, timeout=60)
                break

    upload_url = f"https://uploads.github.com/repos/{owner}/{repo}/releases/{rel_id}/assets"
    params = {"name": name}
    with open(zip_path, "rb") as fp:
        up = requests.post(upload_url, headers={**headers, "Content-Type": "application/zip"},
                           params=params, data=fp.read(), timeout=600)
    if up.status_code >= 300:
        die(f"GitHub: upload asset failed: HTTP {up.status_code}\n{up.text}")
    asset = up.json()
    url = asset.get("browser_download_url")
    if not url:
        die("GitHub did not return a browser_download_url.")
    return url

# --- CLI commands ------------------------------------------------------------

def cmd_analyze(args: argparse.Namespace) -> None:
    info = analyze_pack(args.pack)
    print_analysis(info, show_mcmeta=not args.no_mcmeta)
    if args.log:
        out = {
            "file": os.path.abspath(info.path),
            "size_bytes": info.size,
            "sha1": info.sha1,
            "pack_format": info.pack_format,
            "supported_formats": info.supported_formats,
            "version_guess": guess_mc_version_from_pack_format(info.pack_format, info.supported_formats),
            "description": info.description,
            "files": info.file_count,
            "namespaces": info.assets_dirs,
            "extras": info.extras,
            "raw_mcmeta": info.raw_mcmeta if args.dump_mcmeta_in_log else None,
        }
        with open(args.log, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=2, ensure_ascii=False)

def cmd_edit(args: argparse.Namespace) -> None:
    out = args.output or args.pack
    edit_mcmeta(args.pack, out, args.description, args.pack_format, args.set)

def cmd_merge(args: argparse.Namespace) -> None:
    merge_packs(args.packs, args.output, args.priority, args.log, args.name, args.pack_format, args.description)

def cmd_sha1(args: argparse.Namespace) -> None:
    ensure_zip(args.pack)
    print(sha1_file(args.pack).lower())

def cmd_id(args: argparse.Namespace) -> None:
    print(compute_resource_pack_id(args.url))

def cmd_serverprops(args: argparse.Namespace) -> None:
    url = args.url
    sha1_hex = args.sha1 or (sha1_file(args.pack).lower() if args.pack else None)
    if not url or not sha1_hex:
        die("serverprops requires --url and --sha1 (or --pack to compute).")
    sha1_hex = validate_sha1(sha1_hex)
    pid = args.id or compute_resource_pack_id(url)
    print_server_properties(url, sha1_hex, args.require, args.prompt, pid)

def cmd_upload_github(args: argparse.Namespace) -> None:
    ensure_zip(args.pack)
    s = sha1_file(args.pack).lower()
    url = gh_upload_release_asset(args.pack, args.owner, args.repo, args.tag, args.name)
    pid = compute_resource_pack_id(url)
    print(ASCII_BANNER)
    print("✔ Uploaded to GitHub Releases")
    print(hr())
    print(kv([
        ("asset_url", url),
        ("sha1", s),
    ]))
    print(hr())
    print("✔ server.properties snippet")
    print(hr())
    escaped = url.replace(":", r"\:")
    print(f"resource-pack={escaped}")
    print(f"resource-pack-id={pid}")
    print(f"resource-pack-sha1={s}")
    if args.require is not None:
        print(f"require-resource-pack={'true' if args.require else 'false'}")
    if args.prompt is not None:
        print(f"resource-pack-prompt={args.prompt}")
    print(hr())

# --- Parser / Main -----------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="rpkit",
        description="Resource Pack toolkit (analyze, edit, merge, upload to GitHub, server.properties).",
        formatter_class=argparse.RawTextHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("analyze", help="Analyze a resource pack")
    s.add_argument("pack", help="path to .zip")
    s.add_argument("--log", help="write analysis JSON to this path")
    s.add_argument("--no-mcmeta", action="store_true", help="do not print the pretty pack.mcmeta block")
    s.add_argument("--dump-mcmeta-in-log", action="store_true", help="include raw pack.mcmeta in --log JSON")
    s.set_defaults(func=cmd_analyze)

    s = sub.add_parser("edit", help="Edit pack.mcmeta (in-place by default)")
    s.add_argument("pack", help="path to .zip")
    s.add_argument("--output", "-o", help="output .zip (default: overwrite input)")
    s.add_argument("--description", help="set pack.pack.description")
    s.add_argument("--pack-format", type=int, help="set pack.pack_format (integer)")
    s.add_argument("--set", action="append", help="Set arbitrary key=value (dotted keys OK; value JSON-parsed)")
    s.set_defaults(func=cmd_edit)

    s = sub.add_parser("merge", help="Merge multiple packs into one")
    s.add_argument("packs", nargs="+", help="input .zip packs (2+)")
    s.add_argument("--output", "-o", required=True, help="output .zip")
    s.add_argument("--priority", choices=["first-wins", "last-wins"], default="first-wins",
                   help="conflict precedence (default: first-wins)")
    s.add_argument("--name", help="merged pack name (used if description not set)")
    s.add_argument("--pack-format", type=int, help="override pack_format for merged pack")
    s.add_argument("--description", help="override description for merged pack")
    s.add_argument("--log", help="write merge report JSON")
    s.set_defaults(func=cmd_merge)

    s = sub.add_parser("sha1", help="Compute SHA-1 of a pack")
    s.add_argument("pack", help="path to .zip")
    s.set_defaults(func=cmd_sha1)

    s = sub.add_parser("id", help="Compute resource-pack-id from URL (UUIDv5)")
    s.add_argument("--url", required=True, help="resource pack URL")
    s.set_defaults(func=cmd_id)

    s = sub.add_parser("serverprops", help="Print server.properties snippet")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--url", help="resource-pack URL")
    s.add_argument("--sha1", help="SHA-1 hex (40 chars). If omitted, provide --pack to compute.")
    s.add_argument("--pack", help="local .zip to compute SHA-1 when --sha1 omitted")
    s.add_argument("--id", help="explicit resource-pack-id (UUID). Omit to compute from URL.")
    s.add_argument("--require", action=argparse.BooleanOptionalAction, help="set require-resource-pack")
    s.add_argument("--prompt", help=r'JSON text, e.g. {"text":"§6Hello!"}')
    s.set_defaults(func=cmd_serverprops)

    s = sub.add_parser("upload-github", help="Upload to GitHub Releases and print server.properties")
    s.add_argument("pack", help="path to .zip")
    s.add_argument("--owner", required=True, help="GitHub owner/org")
    s.add_argument("--repo", required=True, help="GitHub repository")
    s.add_argument("--tag", required=True, help="release tag, e.g. rp-2025-08-18")
    s.add_argument("--name", help="asset filename on the release (default: source filename)")
    s.add_argument("--require", action=argparse.BooleanOptionalAction, help="set require-resource-pack")
    s.add_argument("--prompt", help=r'JSON text, e.g. {"text":"§6Hello!"}')
    s.set_defaults(func=cmd_upload_github)

    return p

def main(argv: Optional[List[str]] = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)

if __name__ == "__main__":
    main()

