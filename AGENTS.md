# AGENTS.md

Guidance for AI coding agents working in `xray.koplugin`. Read this before touching any file.

## Global rule: search KOReader core first

Before writing ANY code including new Lua utility, UI pattern, or API call, **always search
the sibling `koreader/` folder** for existing implementations.
KOReader ships a large frontend library (`frontend/`, `plugins/`) — reuse its helpers, widgets,
and conventions rather than reinventing them.

## What this plugin is

A KOReader plugin that brings an Amazon Kindle–style **X-Ray** feature to EPUB books: it uses an
LLM to analyze the text a reader has *already read* (zero spoilers) and produces characters,
locations, themes and a timeline, stored in `xray_data.json`.

X-Ray data is expected to be produced off-device and then synced to KOReader via cache/sync flows.
This plugin focuses on rendering, filtering by reading progress, notes, and transfer.

## Data contract expectations

`xray_data.json` is consumed by this plugin with these expectations:
- character `events` carry `{event, xref, anchor}`
- `timeline` entries carry `{sequence, event, character, xref, anchor}`
- `descriptions` are progressive `[{percent, text}]` entries
- progressive visibility relies on cache/progress behavior in `cachemanager.lua` and `main.lua`

## File map

### Device side (Lua, runs in KOReader)
- `main.lua` — plugin UI: menu, X-Ray viewer, text-selection handler, entity visibility.
- `cachemanager.lua` — progressive `xray_data.json` cache (loads only ≤ current reading %).
- `characternotes.lua` — per-character user notes.
- `sync.lua` — WebDAV upload/download of X-Ray data.
- `xray_receiver.lua` — tiny LuaSocket HTTP server that accepts `xray_data.json` pushed from a PC.
- `localization_xray.lua`, `languages/` — i18n strings.
- `_meta.lua` — plugin metadata (name/version/description).

## i18n rule

All user-visible strings **must** live in `languages/*.po` files.
`localization_xray.lua` loads translations from those `.po` files at runtime via `self.loc:t(key)`.
The `.po` file is the single source of truth — `localization_xray.lua` only keeps a small
hardcoded fallback table for strings that might be needed before the `.po` is loaded.

- Never hardcode a translated string in `main.lua` or other Lua files.
- When you add a new user-visible string, add it to `languages/zh.po` first, then reference it
  with `self.loc:t("your_key")` in the Lua code.
- The fallback table in `localization_xray.lua` should be updated too, but the `.po` file is
  canonical.
- **Never concatenate a non-ASCII string literal with `self.loc:t()`.**  Patterns like
  `"\u2713 " .. self.loc:t("key")` produce partially-translated strings that `check_i18n.py`
  will flag.  Put the whole visible string (including any symbol prefix/suffix) into a
  dedicated translation key instead: `self.loc:t("key_on")` vs `self.loc:t("key_off")`.

### GUI i18n (Python tooling, `generator_gui.py`)

The PyQt6 desktop GUI has its **own** i18n system, separate from the Lua `.po` files above
(different runtime, different strings). It lives in `gui_i18n.py`.

Pattern — **English source strings are the keys**:

- Every user-visible string in `generator_gui.py` is wrapped in `tr(...)`, imported from
  `gui_i18n`. The English text *is* the lookup key, so the code stays readable and grep-able:
  `QPushButton(tr("Start Analysis"))`.
- **Interpolate with `str.format`, never f-strings**, so the key stays stable regardless of the
  runtime value: `tr("{n} books").format(n=len(rows))` — the key is `"{n} books"`.
- All translations live in one registry in `gui_i18n.py`: `_TRANSLATIONS`, shaped as
  `{lang_code: {english_source: translated}}`. English is the source language and has no dict
  (keys fall through to themselves). A missing key falls back to the English source, so the UI
  never breaks on an untranslated string.
- Language is resolved (highest priority first) from an explicit `set_language()` call, the
  `XRAY_GUI_LANG` env var, then the system locale. Chinese variants collapse to `zh`
  (Simplified) or `zh_TW` (Traditional). The GUI persists the user's choice in preferences
  (`gui_lang`) and applies it on restart.

To **add a new UI string**:
1. Write it in English inside `tr("…")` at the call site in `generator_gui.py`.
2. Add the same English text as a key to each language dict in `gui_i18n.py::_TRANSLATIONS`.

To **add a new language**:
1. Add `("code", "Native Name")` to `gui_i18n.py::AVAILABLE_LANGUAGES`.
2. Add a `"code": { … }` dict to `_TRANSLATIONS`.

Rules:
- Never hardcode a user-visible English string in `generator_gui.py` without `tr(...)`.
- Never use f-strings for translatable text — always `tr("…{name}…").format(name=…)`.
- Keep `gui_i18n.py` (Python GUI) and the `languages/*.po` files (Lua plugin) as **separate**
  systems; do not try to share keys between them.

### GUI Settings Persistence (Python tooling, `generator_gui.py`)

The desktop GUI operates on a **two-layer persistence architecture**:

1. **`.env` (Canonical store for backend and CLI)**:
   - Contains API credentials, base URLs, endpoints, and CLI settings:
     `ANTIGRAVITY_API_KEY`, `ANTIGRAVITY_API_BASE`, `ANTIGRAVITY_MODELS_ENDPOINT`,
     `CLAUDE_API_KEY`, `GROQ_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`,
     `XRAY_API_KEY`, `XRAY_API_BASE`, `XRAY_MODELS_ENDPOINT`, `XRAY_API_HEADERS`,
     `CALIBRE_LIBRARY`, `XRAY_OUTPUT_DIR`, `XRAY_MODEL`, `GEMINI_USE_BATCH_API`.
   - Used directly by `ai_client.py`, `generator.py`, and `generator_gui.py` (`load_dotenv` with `override=True`).
   - `_save_env()` updates `.env` in-place to preserve user comments and unmanaged custom variables.

2. **`.xray_prefs.json` (via `calibre_browser._save_preferences`)**:
   - Contains UI state, retry chain configurations, limits, and sync options:
     `last_api`, `last_model`, `device`, `auto_push`, `webdav_*`, `temperature`,
     `gui_lang`, `is_dark`, `retry_chain`, `retry_chain_options`, `max_workers`,
     `max_chunk_size`, `consolidation_batch_*`.
   - Also retains an `api_keys` dictionary as a resilient fallback if `.env` is absent or read-only.

**Rules for Settings Persistence**:
- **Atomic dual persistence**: Whenever settings are applied or modified in the GUI, **both** `.env` and `.xray_prefs.json` must be persisted.
  - `_apply_config()` must always call `self._save_env(show_status=False)` alongside `self._save_prefs()`.
  - `SetupWizard.apply_to_parent()` must synchronize the retry chain's primary entry and call `_apply_config()`.
  - `_open_add_model_dialog()` must call `self._apply_config()` upon accepting a new provider/model.
  - `closeEvent()` must call `self._apply_config()` so closing the application never loses unsaved field edits.
  - `_add_key_row()` must fall back to `self._prefs.get("api_keys", {}).get(env_var, "")` if `os.environ` is empty.
  - Any new credential added to `KEY_FIELDS` or `_PROVIDER_KEY_MAPPING` must be wired into `_save_env`, `_apply_config`, and `_add_key_row`.

### PC side (Python batch generator)
- `generator.py` — entry point / orchestration for off-device generation.
  Exposes optional GUI hooks: `set_gui_hooks(progress_hook, fatal_raises)`, `FatalChunkError`,
  and `_fatal_stop()` (used instead of `os._exit(1)` in the chunk worker). These are **inert in
  CLI mode** (default hard-exit / `[PROGRESS]` prints unchanged); only `generator_gui.py` sets them.
- `generator_gui.py` — **PyQt6 desktop front-end** for `generator.py` (optional). Thin UI layer
  only: it reuses the backend functions (`process_book`, `create_client`, `scan_calibre_library`,
  `push_to_koreader`, …) and adds no pipeline logic, so the PARITY RULE does not apply to it.
  Run with `python generator_gui.py`. Requires `pip install PyQt6` (see `requirements.txt`).
  `python generator_gui.py --generate BOOK.epub …` runs the **Generate X-Ray** button headlessly:
  it builds the same `MainWindow` offscreen (so saved settings load the same way) and calls the
  button's `_begin_analysis(paths)`. Exit codes: 0 all succeeded, 1 a book failed, 2 couldn't start.
  `python generator_gui.py --describe` prints one JSON line with the settings that run would use
  (`models`, `apiKeyPresent`, `outputDir`, `pushToDevice`, `webdavUpload`, `geminiBatch`), read
  through the same `_analysis_plan()`; Monitor Manager shows it in its X-Ray settings.
  Monitor Manager relies on this contract; keep the button and headless run on `_begin_analysis`.
- `gui_i18n.py` — i18n for the PyQt6 GUI (`tr()` + `_TRANSLATIONS` registry; see the GUI i18n
  section above). GUI-only; unrelated to the Lua `languages/*.po` files.
- `master_data.py` — accumulate/merge/dedup/serialize (mirror of Lua `MasterData`).
- `text_utils.py` — stateless helpers, `META_THEMES`, name normalization.
- `ai_client.py` — multi-provider client, retry, caching, model discovery.
- `epub_reader.py` — EPUB parsing, `get_sdr_name`.
- `webdav_sync.py` — WebDAV upload/download/status for the GUI (stdlib only). Mirrors the
  on-device `sync.lua` remote layout `<base>/<sdr_name>/xray_analysis/xray_data.json`, so data
  pushed from the PC is picked up by KOReader's X-Ray *Cloud Sync* and vice-versa.
- `calibre_browser.py`, `master_data.py`, `xray_web_monitor.py` (FastAPI progress dashboard).
- `.env` (from `.env.example`) — `XRAY_API_BASE`, `XRAY_API_KEY`, `XRAY_MODEL`, `CALIBRE_LIBRARY`.

### Shared
- `prompts/zh.json` — single source of truth for all prompts (see above).

## Build / test / lint

- **No build step** for Lua — files run directly in KOReader.
- **Lua syntax/lint**: use `luacheck` on plugin files (see repo tasks).
- **Python**: `python generator.py book.epub` (single book) or `--browse` (Calibre library).
  Requires `pip install openai opencc-python-reimplemented python-dotenv` (`anthropic` optional).
- **GUI (optional)**: `python generator_gui.py` (`pip install PyQt6`, or `requirements.txt`).
  It drives the same backend as the CLI; the CLI (`python generator.py …`) is unaffected by it.
- **GUI i18n check**: `python check_i18n.py` — verifies every `tr()` key exists in all
  language dicts in `gui_i18n.py`, and flags f-strings in translatable contexts.
  **Run this whenever `generator_gui.py` or `gui_i18n.py` is touched.**
- **Sync test**: generate data with Python tooling, push/sync into KOReader, then confirm
  `xray_data.json` is loaded and visible as expected in plugin UI.

### Required KOReader emulator check

Use the **sibling `../koreader/` SDL emulator** for changes affecting reader UI,
progress filtering, generated data, transfer, localization or packaging. Also run
`luajit tests/reader_progress.lua`, `luajit tests/transfer.lua` and
`luajit tests/localization.lua`. Those tests stub host services
and cannot establish that the installed plugin works.

Keep the sibling checkout read-only. Check its revision, `doc/Building.md`, `kodev`
and `make/emulator.mk`. Reuse an existing isolated build of that revision or
build a disposable clone on Linux or macOS (on Windows use WSL or a Linux VM).
From the plugin root, with KOReader's build prerequisites installed:

```sh
work=$(mktemp -d)
python tests/emulator/prepare.py "$work/profile"
git clone --local ../koreader "$work/koreader"
cd "$work/koreader"
./kodev fetch-thirdparty
./kodev build
KO_HOME="$work/profile" ./kodev run --no-build -W 600 -H 800 -D 160 "$work/profile/book.epub"
```

For localization changes, repeat with fresh profiles. Before each run, set
the disposable profile's `settings.reader.lua` to `return { language = "en" }`,
then use `zh_CN` and `zh_TW` for the other two runs. Check the title and controls
in each language.

For a prebuilt emulator, skip cloning and building. Use the same fresh profile.
The helper packages the current plugin via `.github/package_plugin.py` (stage
new runtime Lua modules by name first), installs the ZIP under `KO_HOME/plugins/`
and creates a synthetic EPUB, local `book.sdr/xray_analysis/xray_data.json`
and a test-only startup patch. Never install the patch in a personal profile.

For headless Linux, run from the emulator directory containing `luajit` and
`reader.lua`. When no build is available, a matching KOReader Linux bundle can
supply native libraries, LuaJIT and fonts. Verify the same `base` revision and
overlay the sibling's frontend, root Lua entry points, resources and plugins
in the disposable runtime. Leave `KO_MULTIUSER`, `APPIMAGE` and `FLATPAK` unset.

```sh
KO_HOME="$work/profile" SDL_VIDEO_DRIVER=dummy SDL_AUDIO_DRIVER=dummy \
  SDL_RENDER_DRIVER=software EMULATE_READER_W=600 EMULATE_READER_H=800 \
  EMULATE_READER_DPI=160 ./luajit reader.lua "$work/profile/book.epub"
```

Require exit 0 and `XRAY EMULATOR PASS`. Inspect `book.png`, `menu.png` and
`detail.png` in that profile for rendered book text, X-Ray controls and Mira's
early description. The smoke test checks progress in both directions, note
persistence and sync module loading. Exercise the specific changed workflow
separately, including a real transfer for sync changes. Report the sibling
revision, runtime, results and any untested device behavior. If blocked, name
the missing prerequisite, run the remaining checks and mark emulator testing
unverified.

## Release note contract (GitHub Releases)

The release body is generated in `.github/workflows/release.yml` (step: **Build release notes**)
and the static install section lives in `.github/release_notes_installation.md`.

When editing release notes, keep this structure:
- First block: commit-derived content (`git log -1 --pretty=%B`) under a clear changelog heading.
- Second block: hardcoded installation content (Quick Start + detailed instructions).

Formatting guidance for GitHub markdown:
- Prefer headings, short bullet lists, fenced code blocks, and `<details>` sections for long docs.
- Keep the top section concise (high signal first), with deep install details collapsed.
- Keep asset names/version references generated from workflow variables, not hardcoded literals.
- Put long, static release markdown in `.github/release_notes_installation.md` rather than inline shell heredocs.

## Change checklist for agents

When editing data ingestion/rendering in this plugin:

1. Make the change on one side.
2. Keep the output contract (fields, ordering, caps) unchanged unless the task explicitly
   requires it — and if it changes, update `cachemanager.lua`/`main.lua` consumers too.

When editing Python generator tooling (`generator.py`, `generator_gui.py`, `gui_i18n.py`):

3. **Run `python check_i18n.py` and fix all errors before committing.**
   This script uses AST-based analysis to verify every `tr("key")` call has a
   matching entry in every language dict in `gui_i18n.py`, and flags f-strings
   passed to Qt text methods without `tr()`. Exit 0 = clean.
4. **Preserve dual settings persistence.** When adding or modifying settings or API
   credentials in the GUI, ensure they are saved to both `.env` (via `_save_env` in-place
   update) and `.xray_prefs.json` (via `_save_prefs`), wired into `_apply_config()`, and
   loaded with fallback in `_add_key_row()`. Never rely solely on in-memory state.

For every request that changes files:

5. **Commit and push.** After the checks pass, stage only this request's paths (never
   `.env`), make one conventional commit, then `git push` to `origin/main`.
