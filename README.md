# rpkit — Resource Pack CLI (v2.1.0)

[![CI](https://github.com/kleinpanic/rpkit/actions/workflows/ci.yml/badge.svg)](https://github.com/kleinpanic/rpkit/actions/workflows/ci.yml)

A single-file Python tool to **analyze**, **edit**, **merge**, and **publish** Minecraft **Resource Packs**, then print a ready-to-paste `server.properties` snippet:

```
resource-pack=
resource-pack-id=
resource-pack-sha1=
[require-resource-pack=...]
[resource-pack-prompt=...]
```

It also surfaces `pack.mcmeta` details (including `supported_formats` and extra metadata like author/credits/license), estimates **compatible Minecraft versions** from `pack_format`, and can upload the ZIP to **GitHub Releases** to get a stable HTTPS URL.

> This tool is for **Resource Packs** (client assets). It is **not** a datapack/mod/plugin manager.

---

## Features

- **Analyze** a pack: SHA‑1, size, `pack_format`, `supported_formats`, description, namespaces, file count, and a pretty-print of `pack.mcmeta` (optional).
- **Version guess**: human-friendly MC version range derived from `pack_format` / `supported_formats`.
- **Edit** `pack.mcmeta`: set description, `pack_format`, or arbitrary keys via `--set key=value` (dotted paths allowed).
- **Merge** packs: first-wins or last-wins precedence with conflict reporting and JSON log.
- **Publish** via **GitHub Releases** and print a ready-to-paste `server.properties` snippet.
- Clean **ASCII** output and optional JSON logs.

---

## Requirements

- Python **3.10+** (tested in CI on 3.10 and 3.13)
- Standard library only, **except** for GitHub uploads:
  - `requests` → `python -m pip install requests` (or install the `upload` extra, below)

**GitHub auth (for uploads)**

Set one of these environment variables with a token that has **repo** scope:

```bash
export GITHUB_TOKEN=ghp_your_token_here
# or
export GH_TOKEN=ghp_your_token_here
```

---

## Installation

It's still a single file, so you can just run it:

```bash
python rpkit.py --version
```

Or install it so `rpkit` is on your `PATH` (from a clone of this repo):

```bash
python -m pip install .            # core commands
python -m pip install ".[upload]"  # + requests, for upload-github
rpkit --version
```

The examples below use `python rpkit.py`; with the install, `rpkit` works the same.

---

## Quick Start

**Analyze a pack** and see version compatibility:

```bash
python rpkit.py analyze ~/.minecraft/resourcepacks/"Fancy Crops v1.1.zip"
```

**Upload to GitHub** as a release asset and print `server.properties` lines:

```bash
export GITHUB_TOKEN=ghp_XXXXXXXXXXXXXXXXXXXX
python rpkit.py upload-github ~/.minecraft/resourcepacks/"Fancy Crops v1.1.zip" \
  --owner youruser --repo yourrepo --tag rp-2025-08-18 --name fancy-crops-1.1.zip \
  --require --prompt '{"text":"§6Welcome!"}'
```

**Edit** the `pack.mcmeta` description in-place:

```bash
python rpkit.py edit pack.zip --description "BeautifulSkys — curated clouds"
```

**Merge** multiple packs (first wins on conflicts) and write a log:

```bash
python rpkit.py merge sky.zip sounds.zip -o merged.zip \
  --priority first-wins --log merge-report.json
```

**Compute SHA‑1 only:**

```bash
python rpkit.py sha1 pack.zip
```

**Compute `resource-pack-id`** for a URL (UUIDv5(URL)):

```bash
python rpkit.py id --url https://example.com/path/abcdef...40hex.zip
```

**Print server.properties** if you already know the URL + SHA‑1:

```bash
python rpkit.py serverprops \
  --url https://cdn.example.com/pack/abcdef...40hex.zip \
  --sha1 abcdef...40hex --require \
  --prompt '{"text":"§6This pack…"}'
```

---

## Commands

### `analyze <pack.zip>`
Prints detailed information about the resource pack:

- file path, size, SHA‑1
- `pack.mcmeta` presence
- `pack_format` and (if present) `supported_formats`
- **Version (best-guess)** derived from `pack_format` / `supported_formats`
- description, total file count, namespaces
- pretty `pack.mcmeta` dump (toggle with `--no-mcmeta`)
- extra metadata keys if present: `author`, `authors`, `credits`, `homepage`, `url`, `license`, `contact`, `source`

**Options**
- `--log <path>` — write a JSON report
- `--no-mcmeta` — don’t print the pretty `pack.mcmeta` block
- `--dump-mcmeta-in-log` — include raw `pack.mcmeta` JSON inside the log

---

### `edit <pack.zip>`
Rewrite `pack.mcmeta` in the ZIP (in-place unless `--output` is given).

**Options**
- `--output/-o <zip>` — write to a different file
- `--description <text>` — set `pack.description`
- `--pack-format <int>` — set `pack.pack_format`
- `--set key=value` (repeatable) — set arbitrary JSON paths; dotted keys allowed
  - Values are JSON-parsed when possible. Examples:
    - `--set pack.contact.discord='"@name"'`
    - `--set pack.license='"CC-BY-4.0"'`
    - `--set 'pack.custom={"foo":123}'`
- The rewrite goes to a temp file first and is then moved into place, so an in-place edit never leaves a half-written ZIP.

---

### `merge <A.zip> <B.zip> ... --output merged.zip`
Combine multiple packs into one **merged.zip**.

**Behavior**
- Conflict precedence via `--priority`:
  - `first-wins` (default): earlier packs override later ones
  - `last-wins`: later packs override earlier ones
  - Each path is written once; every overridden copy is listed as a conflict (winner and loser).
- Input `pack.mcmeta` files are not copied; directory entries are skipped.
- `--output` must not be one of the input packs (rpkit refuses rather than overwrite it).
- New `pack.mcmeta` is created:
  - `pack_format`: highest across inputs (or override with `--pack-format`; default fallback `22`)
  - `description`: from `--description`/`--name` or `"Merged resource pack"`

**Options**
- `--priority first-wins|last-wins`
- `--pack-format <int>`
- `--description <text>`
- `--name <text>`
- `--log <path>` — JSON with conflicts, file counts, etc.

---

### `sha1 <pack.zip>`
Print the pack’s SHA‑1 (40 lowercase hex).

---

### `id --url <resource-pack URL>`
Print a stable **UUIDv5** of the URL (`uuid5(NAMESPACE_URL, url)`). The same URL always gives the same ID, and `serverprops` / `upload-github` print it as an explicit `resource-pack-id=` line, so the server uses this value rather than deriving its own.

---

### `serverprops [--url URL] [--sha1 HEX] [--pack ZIP] [--id UUID] [--require/--no-require] [--prompt JSON]`
Print a `server.properties` snippet.

- Provide `--url` and either `--sha1` **or** `--pack` (to compute the hash).
- `--id` is optional; if omitted, it’s computed from the URL (UUIDv5).
- `--require` / `--no-require` sets `require-resource-pack`.
- `--prompt` accepts JSON (e.g., `{"text":"§6Welcome!"}`).

> The printed URL escapes `:` (e.g., `https\://...`) to match common vanilla examples.

---

### `upload-github <pack.zip> --owner <org|user> --repo <name> --tag <tag> [--name <asset-name>] [--require/--no-require] [--prompt JSON]`
Upload the ZIP as a **GitHub Release asset** and print the `server.properties` snippet using the asset’s HTTPS URL.

**Behavior**
- If the release tag doesn’t exist, one is **created**.
- If an asset with the same name exists, it is **replaced**.
- Requires `GITHUB_TOKEN` or `GH_TOKEN` (with **repo** scope).
- Network calls time out (60 s for API calls, 600 s for the upload) instead of hanging.

**Example**
```bash
export GITHUB_TOKEN=ghp_XXXXXXXXXXXXXXXXXXXX
python rpkit.py upload-github merged.zip \
  --owner myuser --repo mc-packs --tag rp-2025-08-18 --name server-pack.zip \
  --require --prompt '{"text":"§6Welcome!"}'
```

---

## Version Compatibility (best-guess)

`rpkit` maps `pack_format` and/or `supported_formats` to a human-friendly MC version range (approximate):

| pack_format | Minecraft versions (approx) |
|---:|---|
| 1 | 1.6 – 1.8.x |
| 2 | 1.9 – 1.10.x |
| 3 | 1.11 – 1.12.x |
| 4 | 1.13 – 1.14.x |
| 5 | 1.15 – 1.16.1 |
| 6 | 1.16.2 – 1.16.5 |
| 7 | 1.17 – 1.17.1 |
| 8 | 1.18 – 1.18.2 |
| 9 | 1.19 – 1.19.2 |
| 12 | 1.19.3 |
| 13 | 1.19.4 |
| 15 | 1.20 – 1.20.1 |
| 18 | 1.20.2 |
| 22 | 1.20.3 – 1.20.4 |
| 32 | 1.20.5 – 1.20.6 |
| 34 | 1.21 – 1.21.1 |
| 42 | 1.21.2 – 1.21.3 |
| 46 | 1.21.4 |
| 55 | 1.21.5 |
| 63 | 1.21.6 |
| 64 | 1.21.7 – 1.21.8 |

> Treat this as guidance, not a guarantee. Formats not in the table show as `pf=<n>?`. Newer releases (1.21.9+) describe formats as `major.minor` and may not map cleanly.

---

## Typical Workflows

### Publish a pack and update your server
1. Merge/edit packs locally:
   ```bash
   python rpkit.py merge a.zip b.zip -o merged.zip --priority first-wins
   ```
2. Upload to GitHub:
   ```bash
   export GITHUB_TOKEN=...
   python rpkit.py upload-github merged.zip \
     --owner you --repo repo --tag rp-2025-08-18 --name server-pack.zip
   ```
3. Copy the printed lines into `server.properties`.

### Validate a third‑party pack
```bash
python rpkit.py analyze Downloads/coolpack.zip --log coolpack.json
# Inspect pack_format/version_guess and pack.mcmeta metadata.
```

### Generate snippet from a known URL
```bash
python rpkit.py serverprops --url https://host/pack/abcd...40hex.zip --sha1 abcd...40hex --require
```

---

## Troubleshooting

- **`requests` not installed** → `python -m pip install requests`
- **GitHub: “create/get release failed”** → check token, scopes, repo/owner/tag spelling, and your permissions.
- **GitHub: upload fails / asset exists** → the tool deletes & replaces if names match; ensure you have `--name` right.
- **Pack won’t enable** → ensure `pack_format` (version guess) matches your **client** version.
- **Purple/black textures** → often an incompatible version or missing/overwritten asset in a merge (check conflicts).

---

## Security Notes

- Keep your `GITHUB_TOKEN` secret. Do **not** commit it to git or echo in logs.
- Rotate tokens periodically and restrict scopes to `repo` only.

---

## Development

```bash
python -m pip install ".[dev]"
ruff check .
python -m pytest -q
```

The tests build tiny resource packs in a temp dir and run `analyze`, `edit`, `merge`, `sha1`, `id` and `serverprops` on them. They never call GitHub; `upload-github` is not exercised in tests or CI.

---

## License

MIT — see [LICENSE](LICENSE).

---

## Changelog

**Unreleased**
- Fix `edit` crashing (`write_pack_mcmeta_in_zip` was called without the new mcmeta) and make in-place edits safe.
- Fix `merge --priority last-wins`: it wrote duplicate ZIP entries and the earlier pack actually won. Each path is now written once by the right pack.
- `merge` refuses to write over one of its inputs.
- Fix the `pack_format` table (1.20.5–1.20.6 is 32, not 26) and add formats through 1.21.8.
- Timeouts on GitHub API calls; `pyproject.toml` (`rpkit` entry point, `upload` extra), ruff + pytest CI, Dependabot.

**2.1.0**
- GitHub Release upload command.
- Richer `analyze` with `supported_formats`, version guess, extra metadata dump.
- Pretty `pack.mcmeta` output and improved error messages.
