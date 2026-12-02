# InstagramSync

[![Python 3.7+](https://img.shields.io/badge/python-3.7%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](./LICENSE)
[![Stdlib only](https://img.shields.io/badge/dependencies-none-lightgrey.svg)](#requirements)

InstagramSync is a Python tool that turns Instagram data export ZIP files into a private, offline-browsable archive. It parses exported messages and account data, merges them into a persistent local archive, and generates a static HTML interface for browsing chats, media, and account insights without any external services.

## Highlights

- **Offline-first archive** — Generates a self-contained static site under `synceddata/` that can be opened locally in a browser.
- **Incremental sync** — Re-running the tool merges new exports into existing archive data instead of starting over.
- **HTML + JSON export support** — Reads Instagram message exports in both HTML and JSON formats.
- **Chat viewer** — Renders direct and group conversations with message bubbles, timestamps, reactions, links, system messages, and deep links to specific messages.
- **Global search** — Search across all chats and jump directly to matching messages.
- **Media gallery** — Browse photos, videos, and audio with an in-page modal viewer and “go to message” navigation.
- **Account data pages** — Extracts and presents non-message export sections such as followers, following, saved posts, liked posts, login activity, profile information, and more.
- **Multi-account aware** — Handles exports from multiple Instagram accounts and provides profile filtering in the generated UI.
- **Raw archive preservation** — Keeps original ZIP files in `synceddata/raw/`, with media stripped from preserved copies to reduce storage footprint.
- **No external dependencies** — Built entirely on the Python standard library.

## How It Works

1. Place one or more Instagram data export ZIP files in `newdata/`.
2. Run `sync.py`.
3. The script scans the ZIPs, extracts supported message and account data, merges with existing synced data, copies media assets, and regenerates the static HTML archive.
4. Open `synceddata/index.html` to browse the result.

The sync process is designed to be additive: existing chat data is preserved, duplicate messages are deduplicated, and new content is merged in.

## Project Structure

```text
InstagramSync/
├── sync.py             # Main sync and static site generation script
├── check_sync.py       # Small utility for sanity-checking generated output
├── README.md
├── LICENSE
├── AGENTS.md
├── newdata/            # Input: Instagram export ZIP files (gitignored)
└── synceddata/         # Output: generated archive (gitignored)
    ├── index.html      # Main menu / dashboard
    ├── chats.html      # Chat list view
    ├── search.html     # Global message search
    ├── media.html      # Media overview
    ├── stats.html      # Archive statistics
    ├── raw.html        # Preserved raw archive listing
    ├── data_*.html     # Per-account non-chat data pages
    ├── *.html          # Typed aggregate pages (followers, saved, etc.)
    ├── html/           # Individual chat pages
    ├── json/           # Parsed/merged chat data
    ├── media/          # Extracted media files
    ├── extras/         # Extracted non-message account sections
    ├── raw/            # Preserved ZIP archives (media stripped)
    └── backups/        # Automatic backups of generated index/chat pages
```

## Requirements

- **Python 3.7+**
- No third-party packages required

The repository currently includes a `.gitignore` for local data/output directories and common OS/Python artifacts.

## Usage

### 1. Add Instagram exports

Download your Instagram data export from Meta and place the ZIP file(s) into `newdata/`:

```text
newdata/
  instagram-yourusername-YYYY-MM-DD-xxxx.zip
```

### 2. Run the sync

```bash
python sync.py
```

### 3. Open the archive

Open the generated dashboard in your browser:

```text
synceddata/index.html
```

## Generated Interface

The generated static site includes:

| Page / Area | Purpose |
|---|---|
| `index.html` | Main dashboard with profile selection and navigation tiles |
| `chats.html` | Chat list with DM/group separation and profile filtering |
| `html/*.html` | Individual chat pages with paginated/scrollable message history |
| `search.html` | Global search across archived messages |
| `media.html` | Consolidated media browser |
| `stats.html` | Archive and account summary statistics |
| `raw.html` | Links to preserved original export archives |
| `data_*.html` | Per-account extracted data sections |
| Typed pages | Aggregate views like followers, following, saved, liked posts, login activity, etc. |

## Data Handling Notes

- **Local-only processing:** All parsing and generation happens locally on your machine.
- **Additive merge:** Existing synced data is loaded and merged with newly provided exports.
- **Deduplication:** Messages are deduplicated using timestamp/sender/content heuristics, with special handling for same-minute ordering and media enrichment.
- **Media handling:** Media files referenced by messages are extracted into `synceddata/media/`.
- **Raw ZIP preservation:** Original ZIPs are preserved under `synceddata/raw/`; the preserved copies exclude media file types to save space while keeping archive structure/data files.
- **Backups:** Generated index/chat HTML files are backed up automatically (limited rotation).

## Supported Instagram Export Shapes

Instagram export formats can vary over time. InstagramSync currently includes parsers/handling for:

- HTML message exports (`message_*.html`)
- JSON message exports (`message_*.json`)
- Common media attachments in messages (photos, videos, audio)
- Selected non-message account data sections surfaced as browsable HTML pages

If an export contains unsupported or unexpected structures, the tool may skip those parts while still processing supported content.

## Limitations

- This project is a local archive/viewer tool, not an official Instagram client or API integration.
- Output quality depends on the structure and completeness of Instagram’s exported data.
- The generated UI is static HTML; there is no backend server or database.
- Large exports can produce large output directories and may take time/memory to process.

## Development

There is no build step or dependency installation. Useful checks:

```bash
python -m py_compile sync.py
python sync.py
```

A small helper script, `check_sync.py`, is included for basic output inspection.

## Privacy & Safety

Instagram exports may contain sensitive personal data. Treat `newdata/`, `synceddata/`, and generated archives as private. This repository’s `.gitignore` excludes data/output directories by default, but you should still review before publishing any fork or artifact.

## License

This project is licensed under the [MIT License](./LICENSE).
