# X-Ray release readiness

**Decision on 2026-12-20 — NO-GO for publication.** Local regressions are green. The KOReader emulator smoke test passed. Independent device acceptance and hosted CI remain open. This record describes a development candidate built from the changes following `258704e` on main. It does not authorize tagging.

## Reader outcomes and priorities

A new reader must be able to configure a model, generate a usable EPUB analysis, transfer it to the intended book, look up a character without future revelations and get back to the passage. A batch user must know what failed and retain completed work. The product owner reviewed these journeys against [Kindle X-Ray](https://kdp.amazon.com/en_US/help/topic/G202187230) for contextual answers, [calibre Jobs](https://manual.calibre-ebook.com/gui.html) for progress and failure diagnosis, and native KOReader highlight and navigation behavior.

| ID and severity | Evidence and decision | Owner, dependency and acceptance |
| --- | --- | --- |
| R1 P1 | Chapter progress at 100%, an early event with a late description, selection and untimed details could disclose unread content. Use book progress and resolved event pages. Hide combined material until its analyzed range is read. Keep explicit Full Text Mode. | Reader, medium. `tests/reader_progress.lua` covers boundaries, selection, reflow, aliases, summary, navigation and later search hits. Device replay pending. |
| R2 P1 | Duplicate or absent quotations were positioned at the first hit or midpoint. Search actual spine slices and defer uncertain positions to the chunk end. This can delay an event. | Pipeline, medium. `tests/test_pipeline.py` checks repeated anchors, synthetic headers and unique text. Older completed analyses require regeneration for new positions. |
| T1 P1 | The baseline workflow file list produced a ZIP that failed to require webdavapi twice. The sibling lacks the old standalone modules. Package tracked root Lua modules and test the extracted ZIP. | Release, small. All three Lua suites pass without source-tree imports. The emulator downloaded data from a loopback WebDAV fixture. External Cloud Sync is pending. |
| T2 P1 | A forced download returning 503 destroyed local analysis. An HTML response with status 200 overwrote desktop JSON. Stage and validate each file before replacing it. Preserve existing notes. | Transfer, medium. `tests/transfer.lua` and `tests/test_transfer.py` cover failed, malformed and successful transfers. Real server and filesystem testing pending. |
| T3 P1 | Multiple direct pushes target one open book. Reject multi-book direct push in desktop and headless mode. Retain the CLI prompt per book. Use explicit remote folder matching for renamed EPUBs. | Desktop, small. Automated selection and start checks pass. Confirm intended book on device. |
| D1 P1 | Apply passed a false button state that skipped .env. The wizard hid the optional OpenAI-compatible key. Save both stores and show failures. Each file is replaced individually, so a failed second write needs a retry. | Desktop, medium. `tests/test_settings.py` exercises real controls, wizard, restart, fallback and retry. |
| D2 P1 | A missing client or expired job could report success. Stop could call the network on the UI thread. Defer cancellation to the worker. Keep completed checkpoints and report unsuccessful jobs. | Pipeline and desktop, medium. Worker, stop, malformed EPUB, batch gap and resume checks pass. Live service cancellation pending. |
| D3 P2 | The 760×600 view cropped retry controls, primary book actions and the default dialog button. Split rows, preserve scrolling and update button padding. | UX, small. Native captures reviewed. Verify with assistive technology. Slight horizontal scrolling in Sync remains. |

The order was fixture reproduction, producer and reader changes in parallel, then desktop integration and packaged replay. Independent reviews found additional untimed data, repeated-anchor and cancellation failures. Regression cases now cover them. No open confirmed P0. P1 local fixes require the device and service gates below before closure.

## Environment, research and tradeoffs

- Windows, Python 3.14.11, PyQt6 6.12.1, Lupa 2.9 with LuaJIT 2.1 and Luacheck 1.2.0. Sibling KOReader reference was ota-1-g26bcacf80. The initial Windows environment had no built emulator or WSL installation. The follow-up SDL check used an isolated QEMU Linux guest. Use the [KOReader releases](https://github.com/koreader/koreader/releases) page to select a stable device build and record its version separately from OTA.
- Keep Python and Qt for the desktop, Lua for the reader, and the existing JSON contract and Monitor Manager entry points. Preserve settings, comments and per-book notes. No schema migration or new runtime dependency. Removed unused google-generativeai after verifying google.genai imports and the [maintainer retirement notice](https://github.com/google-gemini/deprecated-generative-ai-python) dated 2025-11-30. Requirements use lower bounds. The desktop install is not locked.
- Guidance consulted on 2026-12-20 included [Python support](https://devguide.python.org/versions/), [replacement semantics](https://docs.python.org/3.14/library/os.html#os.replace), [Qt thread affinity](https://doc.qt.io/qt-6/threads-qobject.html), [accessibility](https://doc.qt.io/qt-6/accessible.html), [EPUB spine order](https://www.w3.org/TR/epub-rs-33/) and [WebDAV](https://www.rfc-editor.org/info/rfc4918/). Context7 resolution was quota-blocked. No Context7 verification or Ultra reasoning selector was available.
- Desktop remains source-distributed. The ZIP includes LICENSE. Confirm attribution and redistribution terms for the vendored provider and any future Qt bundle before publishing. Local tags ended at v0.1.3 while _meta.lua says 2.0.0. Reconcile with published history before selecting a release number.

## Repeatable checks and evidence

Run from a disposable clean checkout. Do not copy personal .env, preferences or books. Install requirements in an isolated Python environment. On a system with LuaJIT and Luacheck run the following from the root.

```sh
python -m pip check
python check_i18n.py
python -m unittest discover -s tests -v
luacheck .
python .github/package_plugin.py candidate.zip
python -m zipfile -t candidate.zip
root="$PWD"
stage=$(mktemp -d)
unzip -q candidate.zip -d "$stage"
(cd "$stage/xray.koplugin" && luajit "$root/tests/reader_progress.lua")
(cd "$stage/xray.koplugin" && luajit "$root/tests/transfer.lua")
(cd "$stage/xray.koplugin" && luajit "$root/tests/localization.lua")
```

- Baseline had 10 passing Python tests. The integrated suite passed 24 tests including an isolated subprocess running eight Qt cases. The virtual environment was installed from baseline requirements, then the retired direct package was uninstalled. pip check passed. i18n passed for 355 desktop keys, two translation dictionaries, 11 Lua files and three catalogs. Luacheck reported zero warnings and errors across 13 Lua files.
- Two ZIP builds produced identical SHA-256 `da53074719e52b9a9debe69c5e1718291a0d24ffd46aa328bbf582b7928bdb04`. ZIP integrity and both extracted Lua suites passed using Lupa and stubbed KOReader services. The Windows C runtime refused replacing an existing file via Lua rename. The failure kept original bytes. Confirm successful overwrite on reader storage.
- Local OpenAI-compatible HTTP fixture and original Beacon EPUB produced Mira, a timed description and an anchored event. --describe emitted one JSON line. --generate exited 0 on success, 1 on malformed EPUB and 2 for missing input. CLI book selection and --browse found the synthetic Calibre entry. A local WebDAV fixture with Unicode and spaces and a Wi-Fi HTTP endpoint returned identical bytes. The local test server needed a short delay before closing to avoid Windows resets. Passing the returned file to the packaged receiver and cache with host stubs preserved a note and hid the 100% description at 90%.
- Native Windows Qt captures covered the five main tabs at 760×600 and 1440×900 in light and dark themes, with English, Simplified and Traditional Chinese samples. Opened and compared selected images. The first-run application showed the setup prompt and wizard. Ctrl+Tab moved to Books. Independent review checked the desktop and reader logic. This was partial visual coverage. Local evidence is under the temporary xray-qa-258704 directory, including base/winbase, current/final, ui-zh/final, ui-zh_TW/final, first2 and latest.err. These artifacts are transient.
- Proposed budgets are zero premature fixture revelations, zero lost notes or completed analyses, no network call from Stop, and no clipped primary action at 760×600. Individual hidden-window startup samples were 1.33 s before and 1.41 s during integration. These single samples cannot establish a performance trend. Collect repeated cold starts, peak memory, event-loop delays during a large library scan and selection-to-detail timings on matched hardware. Compare medians and tails against the same fixtures on the baseline.

## SDL emulator follow-up on 2026-12-20

The [emulator procedure](../AGENTS.md#required-koreader-emulator-check) passed for plugin `a2aa9b9` using the sibling KOReader frontend and plugins at `26bcacf80`. The Linux x86-64 nightly `abc1062` supplied native binaries and fonts. Both revisions pin koreader-base `7500d3034`. The headless SDL device identified itself as Emulator at 600×800 and 160 DPI.

The fresh profile from `tests/emulator/prepare.py` rendered 11 pages. The installed ZIP loaded the local analysis. Mira's early description appeared at 9%, Noah and Mira's later description appeared on the last page, and Noah disappeared again on page one. Note save and reload and sync module initialization passed. The log contained `XRAY EMULATOR PASS` and exit code 0. Visual inspection confirmed readable book text, menu and character details. The test calls reader methods directly. That first run did not exercise touch input or live transfers.

### Localization and transfer follow-up

The initial run exposed Chinese controls in an English reader. X-Ray now follows KOReader and falls back to English for unsupported locales. The release workflow runs the localization suite against the extracted ZIP. It covers locale aliases, missing catalogs and keys, escaped quotes and formatting.

The same sibling emulator ran the corrected ZIP with English, Simplified Chinese and Traditional Chinese profiles. The menu title and detail controls matched each profile. The 11-page progress and note checks passed.

For transfer testing, a temporary harness in the isolated guest sent new analysis over HTTP to the packaged receiver, then forced a WebDAV download using a local PROPFIND and GET fixture. Each replacement changed Mira's visible description and preserved her note. The guest had only loopback networking. This extra harness is separate from the default smoke test. Physical input, LAN access and external providers remain unverified.

## Remaining release gates and rollback

1. **Next executable step for reader QA** — extract the development ZIP into a clean KOReader profile under plugins/, restart and open the matching EPUB. Verify menu registration, long press, lists, chapter details, timeline jump and Back, before and after a revelation, font reflow, Full Text Mode and return to normal mode. Record images and original passage. Test e-ink contrast, touch, rotation and larger text.
2. **Transfer QA** — use a disposable WebDAV account and test reader. Push on port 8763 and download through Cloud Sync. Try a renamed book and a similar title. Check a wrong folder, interrupted replacement, retry, note editing and restart. Compare contents, status and affected paths. Explicitly verify actual single-book identity before Wi-Fi push.
3. **Desktop QA** — verify keyboard order and screen-reader announcements, long results and logs, high scaling, supported operating systems, cancellation under provider delay and accessibility of errors. Inspect loading, failure and recovery captures. Execute clean dependency resolution and hosted workflow checks. No hosted run, live provider, physical reader or production transfer was performed.
4. **Release owner** — back up the plugin folder, .sdr directories, generated output and both settings files. Rehearse upgrade and interrupted installation in a copy. Restore the prior plugin and Python environment with their original data if counts, notes or sync regress. Restart and verify the same passage. Retain sanitized per-book logs, exit codes and KOReader crash logs for support. Keep commit-derived changes before installation notes. No tag or publication until the independent replay passes.

Provisional evidence scores out of ten reflect coverage. Onboarding 7 (wizard and restart), reading accuracy 7 (synthetic boundaries only), accessibility 6 (keyboard sample, no screen reader), batch reliability 8 (local retries and errors), responsiveness 6 (limited timings), transfer and persistence 7 (loopback only), installation and recovery 6 (deterministic archive, pending host rollback). These scores do not override the open gates.
