# AGENTS.md — Repository Instructions

## Repository Structure

Two independent Python sync tools (no shared code, no dependencies):

| Path | Purpose |
|------|---------|
| `sync.py` | **Main project** — Snapchat data archive sync tool |
| `insta/sync.py` | **Secondary** — Instagram chat archive sync tool |

## Key Commands

```bash
# Snapchat tool (root)
python sync.py

# Instagram tool (subdirectory)
cd insta && python sync.py
```

Both use **stdlib only** — no `requirements.txt`, no virtualenv needed.

## Snapchat Tool (`sync.py`) — Critical Rules

- **Input sources** (any combination): `olddata/` or `olddata.zip`, `newdata/` or `newdata.zip`, optional `firstdata/` or `firstdata.zip`, optional `synceddata/` or `synceddata.zip`
- **Output**: always `synceddata/` directory (never a ZIP)
- **Union-only**: never deletes data; merges JSON, copies media only if missing
- **Backups**: `json/` and `html/` backed up to `synceddata/backups/<timestamp>/` before changes
- **Username conflict**: prompts interactively (`input()`) if `account.json` usernames differ
- **Single-account enforced**: multi-account merge aborts with error

## Instagram Tool (`insta/sync.py`) — Key Points

- Input: `insta/newdata/*.zip` (Instagram HTML export format)
- Output: `insta/synceddata/` with HTML chat pages + search + data pages
- Processes multiple accounts from ZIPs
- Preserves raw ZIPs to `synceddata/raw/`
- **Profile selection**: Main menu (`index.html`) shows profile cards; clicking a profile filters `chats.html` to show only that account's chats. Profile persists via `localStorage` and URL `?profile=` param.
- **Data pages**: Each account gets `data_<slug>.html` with all non-chat data sections (followers, following, saved posts, etc.)
- **Typed aggregate pages**: `followers.html`, `following.html`, `saved.html`, `liked_posts.html`, etc. merge data across accounts

## Data Directories (gitignored)

```
olddata/       # Snapchat old export
newdata/       # Snapchat new export  
firstdata/     # Snapchat first export (single-source mode)
synceddata/    # Snapchat merged output
insta/         # Entire Instagram tool + its data dirs
*.zip          # Any zip files
__pycache__/
```

## Testing / Verification

No test framework, no lint, no typecheck. Manual verification:
1. Run sync
2. Open `synceddata/index.html` in browser
3. Check chat counts, media, navigation

## Operational Notes

- **Turkish output**: Console prints Turkish; encoding issues in terminal are display-only (files are UTF-8)
- **Windows paths**: Uses `pathlib`, works on Windows
- **Large HTML generation**: `sync.py` builds 20+ HTML pages per run; first run is slower
- **Memory**: Loads full JSON into memory; fine for typical Snapchat exports (~100MB)