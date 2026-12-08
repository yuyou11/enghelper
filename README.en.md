# EngHelper · An English Study Companion

[中文](README.md)

An offline-first English study tool: **ECDICT lookups + two-way AI sentence translation +
handwriting-to-wordbook OCR + multi-wordbook management**. Accounts, avatars and wordbooks
sync between phone and desktop through a built-in cloud server.
The UI is written in PyQt6; wordbooks and settings stay on disk. Handwriting recognition runs
locally by default, and only AI, accounts, sync and the optional cloud OCR touch the network.

```
Word lookup      Local 770k-entry ECDICT with lemmatization, prefix/substring/fuzzy matching,
                 and reverse lookup by Chinese gloss
AI translation   DeepSeek / OpenCode Go / any OpenAI-compatible service, EN→ZH / ZH→EN,
                 with translation, study notes, and key words (extracted from the result
                 when translating into English)
Handwriting OCR  Local PP-OCRv6_tiny model (offline) on photos → split English words →
                 match glosses → tick the ones to add (optional Baidu cloud OCR, off by default)
Wordbooks        Switch/search books, mark words as mastered, notes, export one JSON / CSV,
                 import shared files
Word lists       OCR results or a whole wordbook → standard/base forms → Word / Excel / TXT
Cloud account    Register / sign in (invite-code check) + emoji or gallery avatar;
                 the server address is built in
Data sync        Optional and off by default: incrementally sync wordbooks and the avatar
                 for the same account across desktop and phone; only changed rows are sent
Admin (hidden)   Administrator accounts get an 管理员 tab inside Settings (desktop and
                 phone) for 词库扩容 / 修改 of every cloud-dictionary field plus 注册口令
                 (generate / rotate the user and admin invite codes); avatars get a gold ring
Window           Native system title bar (WM handles corners/shadow/focus) over four tabs;
                 Settings lives behind the gear at the right end of the tab row (as on mobile)
```

![Lookup](docs/screenshots/01_lookup.png)

## Quick start

From source:

```bash
cd /home/shark/Documents/Projects/enghelper
python3 scripts/install_ecdict_db.py     # first clone: restores the 771,045-entry data/ecdict.db and builds the fuzzy index
.venv/bin/python desktop/main.py        # prepared environment (numpy + onnxruntime)
```

The dictionary ships as the 33 MB snapshot `data/ecdict.db.xz` (118 MB extracted). Rebuilding
it from `data/repos/ECDICT-master/ecdict.csv` only yields 770,614 base entries and loses the
word-book tags, so use the snapshot.

If `.venv` is missing, create one that reuses the system PyQt6:

```bash
uv venv .venv --python /usr/bin/python3.14 --system-site-packages
uv pip install --python .venv/bin/python \
    --index-url https://pypi.tuna.tsinghua.edu.cn/simple numpy onnxruntime
```

Or install the DEB (recommended for regular users):

```bash
sudo apt install ./dist/enghelper_1.1.2_all.deb
enghelper
```

Runtime dependencies: `PyQt6`, `requests`, `Pillow` for the UI and networking, plus `numpy`
and `onnxruntime` for local handwriting recognition. The DEB's `Depends` covers the first
three and `Recommends` adds `python3-numpy` / `python3-onnxruntime`; from a source checkout use
the `.venv` above or `pip install -r requirements.txt`.

The first run creates:

- `config.json`: settings and secrets (mode 600, ignored by `.gitignore`)
- `data/wordbooks/默认词库.json`: the personal wordbook
- `data/account.json`: local cache of the cloud account (username/avatar; created after login, mode 600)
- `data/sync.json`: login token, cursor and incremental snapshot (created after login, mode 600)

After installing the DEB:

- Read-only dictionary: `/usr/share/enghelper/ecdict.db`
- Settings and secrets: `~/.config/enghelper/config.json`
- Wordbooks / account / sync state: `~/.local/share/enghelper/data/`
- Uninstall with `sudo apt remove enghelper`; the personal data above is kept.
- Migrating from the source version: copy the old `data/wordbooks/*.json` into
  `~/.local/share/enghelper/data/wordbooks/`. `config.json` contains API keys, so re-entering
  them in the UI is safer.

## Setup

Open **Settings** from the gear at the right end of the tab row (or `Ctrl+,`); the back arrow
(or `Esc`) returns to the previous tab. Only the dictionary and AI are required; handwriting
OCR works out of the box.

1. **Dictionary & data** — make sure the ECDICT path is `data/ecdict.db` (770k entries);
   the **Check** button should report the entry count.
2. **Handwriting OCR (optional)** — the local PP-OCRv6_tiny model is used by default and needs
   **no configuration at all**. For cloud recognition, tick *Enable cloud OCR* under
   **Settings → Handwriting OCR**, then fill in the Baidu AppID / API Key / Secret Key and click
   **Test authentication**. Leaving it disabled keeps everything local.
3. **AI service** — choose a provider and enter an API key:

   | Provider | Chat URL | Models URL | Notes |
   | --- | --- | --- | --- |
   | DeepSeek | `https://api.deepseek.com/v1` | `https://api.deepseek.com/v1/models` | e.g. `deepseek-chat` |
   | OpenCode Go | `https://opencode.ai/inference/go/openai/v1` | `https://opencode.ai/inference/go/v1/models` | sends the `x-opencode-session` header automatically |
   | Custom | any OpenAI-compatible URL | may be empty | local vLLM / one-api, etc. |

   **Test connection / fetch models** requests `/models` and fills the **Default model** dropdown.
   The OpenCode Go model catalog is public, so it can be listed without a key. Pick a model and save.

## Using each page

### Word lookup

Type English and press Enter. Supports:

- Prefix (default), exact, substring, and fuzzy matching
- Misspellings still work: choose "fuzzy" or click a "did you mean" suggestion on a miss
- Reverse lookup by Chinese, e.g. `放弃`
- Automatic form fallback: `running` → `run`, `studies` → `study`, `better` → `good`
- **Add to current wordbook** to save a word; words already in the book are disabled and
  show a green badge

### AI translation

1. Choose the provider and model at the top (type a model name or click **Refresh models**).
2. Switch **Translation direction** between **EN → ZH** and **ZH → EN** (remembered); paste text
   and press `Ctrl+Enter`. You can also click **Image OCR**, choose a handwritten/printed photo and
   let OCR fill the input (local PP-OCRv6 by default; Baidu when cloud OCR is enabled in settings).
3. The result is rendered as Markdown; the word list below is extracted and glossed automatically:
   EN→ZH uses the source text, ZH→EN uses the English translation and notes. All new words are
   selected by default; click **Add selected words** to save them.
4. The live word/character count is shown at the top right (words for English, characters for Chinese).

The translation prompt can be overridden in **Settings → General**; when empty, the built-in
prompt for the current direction is used.

### Handwriting-to-wordbook (core feature)

1. Click **Add images**, or drag JPG/PNG/BMP/WEBP files into the window (multiple files supported).
2. The engine is **Local PP-OCRv6 (offline)** by default; Baidu handwriting/printed modes only
   appear after cloud OCR is enabled in Settings.
3. Click **Start recognition**: binarize each photo → segment lines by connected components →
   deskew → ONNX inference → CTC decode → split English words → deduplicate → batch-match ECDICT;
   recognised line boxes also drive column/cross-line layout, so collocations such as `give up`
   or `pay attention to` become candidates.
4. In the **phrase candidates** table (top) and the **word candidates** table (below), **new**
   entries are checked by default; **already in wordbook** and **not found** cannot be checked.
   Add them with **Add selected phrases** / **Add to current wordbook**.
5. If OCR misses a word, use **Add words manually** at the bottom (comma/space separated) to look
   it up and add it.
6. Click **Generate word list** to convert OCR results to standard forms (`running → run`,
   `studies → study`, duplicates merged). Options: part of speech, Chinese gloss, shuffle; then
   export Word / Excel / TXT.

Notes:

- Phrase candidates come from `data/phrases/` (generated by `scripts/build_phrase_index.py` and
  shared with the phone). Without that directory OCR still works, it just shows no phrase rows.

- The local model ships with the app (`data/ocr/ppocr/`: det 1.7 MB + rec 4.3 MB, CPU inference
  via ONNX Runtime): no network, no quota; a photo with four words takes about 0.3 s.
- On the IAM handwriting test set the model reaches roughly 92% character accuracy (no language
  model). Cursive or very small writing may be misread — use **Add words manually** as a fallback.
- Cloud OCR is off by default. When enabled, images are resized/transcoded to JPEG locally under
  4 MB base64 / 4096 px, the access token is cached for 30 days, and 110/111 errors trigger a
  refresh plus one retry; common errors are translated into Chinese.

### Wordbooks

- Each wordbook is one `data/wordbooks/<name>.json` file; several can coexist, and the dropdown
  switches the **current wordbook**.
- Create / import / rename / delete / export; export as JSON or CSV (Excel-friendly).
- **Word list** converts the whole book to standard forms, optionally including mastered words,
  and exports Word / Excel / TXT (export only; the book is not modified).
- **Recite** opens a full-window drill over the current book's unmastered words (no repeats in a
  round); choose EN→ZH or ZH→EN recall, optionally show POS. Correct answers are marked mastered,
  and the round ends with the remembered and remaining counts.
- The table can filter by word or gloss, filter by mastery, and sort by time or alphabetically.
- Select rows to mark **Mastered / Unmastered**; double-click a row for the full gloss, notes, and delete.
- Words added from lookup, AI translation, or OCR go into the current wordbook; the status bar
  shows the current book and entry count live.

Wordbook file format (editable/shareable):

```json
{
  "format": "enghelper.wordbook",
  "version": 1,
  "name": "四级核心词",
  "created_at": "2026-11-17 09:58:41",
  "updated_at": "2026-11-17 10:12:03",
  "entries": [
    {
      "word": "abandon",
      "phonetic": "ә'bændәn",
      "translation": "vt. 放弃, 抛弃…",
      "definition": "v. forsake, leave behind",
      "tag": "gk cet4 ky toefl gre",
      "source": "手写识别",
      "note": "",
      "added_at": "2026-11-17 09:58:41",
      "mastered": false
    }
  ]
}
```

### Settings

Settings keeps no tab of its own: click the gear at the right end of the tab row (or press
`Ctrl+,`) to open it as a full page; the back arrow (or `Esc`) returns to the tab you came from.
The left rail holds the sections — Account, Data sync, Dictionary & data, Handwriting OCR,
AI service, General, Help. **Save** only shows for the four configuration sections; account
and sync changes apply immediately.

### Cloud account and avatar

The **Account** page in Settings talks directly to the built-in cloud server
`https://api.stushark.cn`; the website is `https://stushark.cn` (port 80 is blocked pending ICP filing, so use HTTPS):

- **Register** requires username + password + invite code (supplied by the author and checked
  by the server; administrator accounts use a separate invite code).
- **Sign in / sign out** go through the cloud; after signing out only the username/avatar cache
  remains locally, and lookup, translation, OCR and wordbooks keep working.
- The password is stored on the server only as a PBKDF2-SHA256 digest; the device stores no
  password, only a login token (mode 600).
- The signed-in avatar is a centered 128px circular button; administrators get a gold ring.
- Click the avatar or **Change avatar** to pick one of 8 emoji, or choose an image from the
  computer (cropped to a 180×180 JPEG). Avatar changes upload immediately; other devices fetch
  them on sign-in/startup and every 3 minutes.
- The server address is hard-wired in both clients; the UI has no field to change it.

### Internet data sync (optional)

The account is already a cloud account; the wordbook sync switch is **off by default**. To enable:

1. Open **Settings → Account**, click **No account? Register** to create a cloud account
   (invite code required), or sign in to an existing one; the phone works the same way.
2. Open **Settings → Data sync** and check **Enable internet data sync**.
3. The first run performs a full merge; afterwards only changed entries are uploaded.

The server is fixed at `https://api.stushark.cn` (built-in self-signed CA, pinned by the clients);
no server address needs to be entered.

Behaviour and limits:

- **Scope**: wordbooks (name, word, phonetic, gloss, tags, mastery, notes) and the account avatar.
  AI API keys, Baidu OCR secrets and local settings are never uploaded. The avatar is LWW by
  modification time, about 20 KB per upload.
- **Upload**: changes are debounced for 0.7 s and merged; the body is gzipped; only changed rows
  or deletion tombstones are sent.
- **Pull**: on startup, on **Sync now**, and every 3 minutes; 300 rows per page with resumable
  pagination.
- **Conflicts**: last-write-wins per row by `updated_at`; deletions are ordinary rows and
  propagate to the other device.
- The right side of the status bar shows *Sync: off / on · time*; pending changes are flushed
  before the window closes.

## Implementation notes

- **Lookup**: read-only `sqlite3` connection with `word` (NOCASE) / `sw` indexes; exact match →
  punctuation-stripped fuzzy key → suffix rules (`-ies/-ed/-ing/-ly/...`, including doubled
  consonants and added `e`); Chinese reverse lookup uses `translation LIKE` and then ranks by
  sense position + word frequency (`history` ranks first for `历史`); English prefix/substring
  results are ranked by commonness with exact forms pinned first. Spelling suggestions use the
  BK-tree in `data/fuzzy.bin` (one edit plus adjacent transpositions; the explicit fuzzy mode
  retries at two edits on a miss) and rank by distance, frequency bands and shared prefix.
- **OCR**: `/oauth/2.0/token` for the token → `/rest/2.0/ocr/v1/{handwriting|accurate_basic|general_basic}`;
  an expired token (110/111) is refreshed once; error codes are mapped to Chinese messages.
- **AI**: unified OpenAI Chat Completions protocol; OpenCode Go uses
  `https://opencode.ai/inference/go/openai/v1/chat/completions` with an `x-opencode-session`
  header (auto-generated when empty); a model's `base_url` overrides the chat URL; HTTP proxy and
  timeouts are supported.
- **Word lists**: look up the original word in ECDICT, follow `lemma` (e.g. `running → run`) for
  the base form and gloss, then build the three columns word / POS / gloss from POS markers and
  the first gloss line. Word and Excel files are minimal OOXML (store-only ZIP) written directly,
  not renamed text files.
- **Sync**: the client hashes each wordbook into a snapshot, compares it with the last successful
  sync, and sends only added/changed entries plus deletion tombstones. The server applies
  per-row LWW by `updated_at` and assigns a monotonically increasing `rev`; clients page by `rev`.
  Accounts use PBKDF2 digests and Bearer tokens over HTTPS pinned by the built-in CA.
- **Threading**: OCR, AI and sync requests run in `QThread`, so the UI never blocks; the progress
  bar advances image by image.

## Frameless title bar and KWin shadow

The main window is client-side decorated: the tab row doubles as the title bar,
with the gear followed by minimise / maximise-restore / close buttons.  Corners
are rounded to 10 px with a 1 px outline; the drop shadow outside the corners is
composited by **KWin** through `org_kde_kwin_shadow` (the app only submits the
eight nine-patch tiles).

- Shadow: `desktop/enghelper/ui/kwinshadow.py` → `desktop/enghelper/native/libenghelperkwin.so`
  (a ~150-line C++ wrapper around KF6 `KWindowShadow`, linking
  `KF6::WindowSystem`).  If `create()` fails or the compositor is not KWin the
  controller falls back to a painted nine-patch; the two paths are exclusive.
- States: windowed = 10 px radius + shadow; maximised/full-screen = radius 0, no
  outline, shadow destroyed, input region cleared; tiled = radius 0 but the
  shadow is kept (Plasma sizes the tile gap for it).
- Input: on Wayland `QWindow::setMask()` carves the corner notches out of the
  input region (clicks pass through); on X11 `setMask()` changes the bounding
  shape and would stair-step the rounded corners, so it is not used there.
- Build: `bash desktop/scripts/build_native.sh` produces
  `desktop/enghelper/native/libenghelperkwin.so`; without it the app still starts and
  uses the painted fallback.  `desktop/scripts/build_rpm.sh` builds an RPM.
- **PyQt6 must come from the distribution** (`python3-pyqt6`).  A pip-installed
  PyQt6 bundles its own Qt; mixing that with the system Qt the shim links
  against means two Qt instances and a crash.
- Self-check: `ENGHELPER_LOG=INFO python3 desktop/main.py` should print
  `compositor window shadow created (active=...)`.

## Project layout

```
desktop/                    desktop app (PyQt6)
├── main.py                 entry point
├── requirements.txt        runtime dependencies
├── config.example.json     settings template
├── native/                 KWindowShadow C++ shim (CMake, builds libenghelperkwin.so)
├── packaging/              RPM spec, DEB launcher, desktop entry, man page, changelog
├── scripts/                desktop builds and screenshots (build_rpm / build_deb / build_native / ui_snapshot)
├── tests/                  179 unit/UI/two-device-sync/local-OCR tests
└── enghelper/              Python package
    ├── config.py           settings I/O (JSON, mode 0600, default merging)
    ├── dictdb.py           ECDICT lookup/search, word and stopword filtering
    ├── wordbook.py         wordbook JSON storage, import/export, stats
    ├── account.py          local cache of the cloud account
    ├── cloud.py            fixed server URL and bundled CA certificate
    ├── cloud_ca.crt        current private CA (pinned by clients)
    ├── wordlist.py         word-list generation and Word / Excel / TXT export
    ├── sync.py             sync client, state file, incremental diff
    ├── sync_engine.py      debounced upload, periodic pull, remote merge (Qt)
    ├── ocr.py              Baidu cloud OCR client and image preprocessing (optional)
    ├── ppocr.py            local PP-OCRv6_tiny detection + recognition (ONNX Runtime)
    ├── ai.py               OpenAI-compatible client (two-way translation)
    └── ui/                 lookup / translate / OCR / wordbook / settings / recite / title bar
mobile/                     Android app (WebView + native bridge)
├── android/                Java shell (MainActivity / WebBridge / PpOcrEngine)
├── assets/ppocr/           OCR models bundled into the APK
├── www/                    single-page front end (index.html / app.js / style.css / dict/)
├── scripts/                APK build, offline dictionary, signing key, phone tests
└── README.md
server/                     sync server
├── enghelper_sync.py       sync server (Python stdlib + SQLite, single file)
├── enghelper-sync.service  systemd unit (127.0.0.1:8787)
├── nginx/enghelper.conf   443 routing: website / API / legacy IP certificate
├── scripts/                public certificate renewal script
├── systemd/                renewal timer
└── README.md              deployment, nginx, certificates, backup and bandwidth notes
windows/                    Windows build (reuses desktop/enghelper; see windows/README.md)
├── main.py                 entry point: platform setup, then the shared main window
├── platform_win.py         data dirs / DPI / taskbar identity / frame policy
├── setup.ps1               one-shot environment (venv + deps + dictionary restore)
├── packaging/              PyInstaller spec, Inno Setup, icon generation
└── scripts/                exe build and headless smoke test
site/                       static website (deployed to /var/www/stushark.cn)
data/                       ECDICT / OCR / wordbook data (see DATA.md)
docs/                       screenshots, manuals, phone audit
scripts/                    shared data pipeline (ECDICT build, CET / wordbook merges, dict admin)
dist/                       release artifacts for both ends (RPM / DEB / APK / Windows exe, git-ignored)
README.md / README.en.md    overview
DATA.md                     dataset notes
AGENTS.md                   development conventions (RPM or DEB, by distro)
```

## Tests and screenshots

```bash
python3 -m unittest discover -s desktop/tests          # all tests (incl. offscreen Qt UI tests)
python3 desktop/scripts/ui_snapshot.py                 # write screenshots to docs/screenshots/
```

`desktop/scripts/ui_snapshot.py` uses temporary directories and a sample wordbook, so it never touches
your real wordbooks; OCR screenshots use the local PP-OCRv6 model (no network). Running the tests
needs numpy + onnxruntime from `.venv`.

## Mobile (Android APK)

- Package: `dist/EngHelper-2.4.2.apk` (about 37 MB, Android 10+), signed with the project's
  self-signed key. The teacher edition, `dist/EngHelper-Teacher-2.4.2.apk`, drops check-in and
  uses its own package id, so both can be installed side by side. Most of the size is the bundled
  PP-OCRv6_tiny models (6 MB) and ONNX Runtime (arm64-v8a / x86_64).
- UI: a native WebView hosting a single-page UI with four tabs (Lookup / AI Translate / OCR /
  Wordbooks) plus Settings.
- Lookup has two layouts: with no input the search box and the three match buttons float in the
  middle of the screen with no card outline; after a query the match buttons fold away, the search
  box docks at the top and a result card fades in below. Tapping the docked search box slides it
  back to the middle.
- Built-in offline dictionary of 50,471 words (exam tags + high-frequency words; tags were
  extended from 385 exam word books of English Vocabulary Vault, lifting tagged words from
  15.5k to 34.5k); lookup,
  lemmatization and Chinese reverse lookup work offline; AI translation uses DeepSeek / OpenCode Go
  / any compatible API. Recognition defaults to the bundled PP-OCRv6_tiny model on-device and
  can switch to Baidu cloud OCR by turning off the local OCR switch in Settings.
- **Cloud dictionary fallback**: when online, a word missing locally is checked against the full
  ECDICT on the server (770k entries); a hit is cached on the phone and marked *cloud*. If the
  cloud does not have it either, the app says so. Offline, only the local dictionary and cached
  entries are used; cloud timeouts/rate limits get their own messages instead of a false
  "not found".
- The cloud dictionary supports **remote add/update/delete** (`scripts/dict_admin.py`): the server
  keeps a read-only ECDICT plus an overlay, every change gets a revision, and phones pull deltas;
  remote deletions propagate as tombstones and hide the same word in the phone's built-in
  dictionary, so future dictionary growth needs no re-import or APK reinstall.
- AI translation supports **EN→ZH and ZH→EN**; provider and model are chosen in a bottom sheet
  (model list can be refreshed or typed). OCR results can be converted to standard-form word lists
  with optional shuffle, POS and gloss, then exported as **Word / Excel / TXT**; the wordbook page
  does the same for a whole book, with an **include mastered** switch.
- Settings is grouped into **Account / Wordbook management / Internet sync / AI translation /
  OCR / General / About**. **Account** supports cloud register/sign-in with username + password +
  invite code, plus emoji or gallery avatars; the invite code is supplied by the author, and not
  signing in does not block lookup, translation, OCR or wordbooks.
- Wordbooks share the desktop JSON format and can be imported/exported both ways; multiple books,
  mastery and notes are included. A large book renders 80 rows at a time and appends the next
  batch on scroll ("shown 160 / 8,006"), so opening a thousands-word book stays responsive.
  **Properties** opens a mastery pie chart and per-tag percentages; a red × on a tag deletes
  every word carrying that tag after a confirmation. **Import/export** are merged: one export
  sheet offers a full JSON backup plus Word / Excel / TXT word lists, and the importer accepts
  .json / .txt / .csv / .docx / .xlsx. Check-in cycles do not repeat a word until every word of
  the book has appeared once.
  **Wordbook management** lists all books (the list scrolls on its own) with a fixed
  **New wordbook** button at the bottom; tapping a book opens a sheet with
  details and import / export / rename / delete. The Wordbooks tab only keeps book switching and
  word lists.
- Avatars support a **circular crop** after picking a gallery image (drag / pinch / slider). After
  signing in, the `E` icon and `EngHelper` name in the top bar become the avatar and username;
  signing out restores them.
- **Memorize** on the Wordbooks tab: full-screen drilling of the current book's unmastered words (non-repeating),
  with English/Chinese modes, optional POS, a progress bar, and the
  *Forgot / Remembered → Wrong / Right* flow. **Right** marks the word mastered; a round ends with
  a summary. The **Unmastered** filter shows the percentage of unmastered words in the current book.
- **Daily check-in**: a blue round button at the bottom right of the Wordbooks tab opens a
  check-in version of the memorize flow — pick a wordbook from a horizontally scrollable card
  strip (each card shows its unmastered count) and a word count (30 by default), then
  finish the round to see *恭喜，打卡成功 🏅*; today is recorded as checked in. Under
  **Settings → Account** the *About account* card is replaced by a **monthly dot chart**: blue for
  checked-in days, red for missed days, a larger dot for today (blue when checked in, black when
  not), grey before 2026-11-23 and after today, with month arrows that never move past the
  current month. Check-in data is stored on the device only. Opening the check-in screen reuses
  the tab page fade/rise animation; only switching months slides the old and new calendars
  horizontally. The teacher edition has no check-in button and no check-in chart on the account
  page.
- **Batch wordbooks**: creating a wordbook can preload the complete CET-4 (6,288), CET-6 (8,006, cumulative CET-4 + CET-6),
  junior-high (1,749) and/or senior-high (3,278) vocabulary lists from the bundled dictionary.
  The lists are **multi-select** — pick CET-4 and CET-6 together, for example — and are merged
  with automatic de-duplication, keeping the usual phonetics, glosses and exam tags. The
  junior/senior-high lists now follow the official curriculum standards (2022 compulsory
  education 1,600 words + appendix; senior-high 3,100 words + appendix) instead of a union of
  commercial word books.
- **Internet data sync** (off by default): sign in with the same cloud account as the desktop;
  only changed entries are uploaded, and the other device pulls on startup / every 3 minutes /
  manually.
- **Administrator tools match the desktop**: an administrator account sees a **管理员** row in
  Settings with **词库扩容** (stage a batch, then write it in one go), **词库修改**
  (search the local + cloud dictionary, edit phonetic / POS / tags / translations /
  forms / Collins·Oxford·BNC·frequency, then save), and **注册口令** (generate / rotate
  the normal-user and administrator invite codes; the old code stops working immediately
  and the new one is shown only once). Writes go to the same cloud overlay with an
  increasing version, so phone and desktop pick them up incrementally.
- See [`mobile/README.md`](mobile/README.md) for installation, build, tests and differences;
  screenshots are in `docs/mobile-screenshots/`.

```bash
bash mobile/scripts/build_apk.sh                  # writes dist/EngHelper-2.4.2.apk
VARIANT=teacher bash mobile/scripts/build_apk.sh  # teacher edition: EngHelper-Teacher-2.4.2.apk
```

Building and installing the desktop DEB:

```bash
bash desktop/scripts/build_deb.sh
sudo apt install ./dist/enghelper_1.1.2_all.deb
```

The packaging script installs the dictionary at `/usr/share/enghelper/ecdict.db`, `main.py` and
`enghelper/` under `/usr/lib/enghelper/`, plus the launcher, icon, desktop entry and man page.

## Known limitations

- No pronunciation, spelling quizzes or review scheduler; the focus is lookup, translation and
  collecting words.
- The phone dictionary is a curated subset (50,471 words), not the full 770k.
- Desktop and mobile now share the same PP-OCRv6_tiny (det + rec) models; only the inference code
  differs (Python vs Java).
- OCR supports images only (JPG/PNG/BMP/WEBP), not PDF or HEIC.
- The local model is an English handwriting model; Chinese handwriting or heavy cursive is
  limited, and printed text is better handled by the cloud high-accuracy mode.
- Form fallback is rule-based; a few irregular forms may still be missed (the `sw` fuzzy match
  catches some).
- AI translation needs your own API key; OpenCode Go's free/quota rules follow its official terms.
- Sync is last-write-wins per row with no history; concurrent edits within the same second merge
  in arrival order.
- Cloud account sign-in needs a network connection; the server and address are built in and cannot
  be changed in the UI.

## Security

- `config.json` contains AI API keys and the optional Baidu OCR secret; mode 600 and ignored by `.gitignore` — never
  commit or share it.
- `data/account.json` contains only the cloud username and avatar cache; the password is never
  stored in a local file or uploaded from it.
- `data/sync.json` contains the sync token (mode 600); the server stores only its SHA-256, never
  plaintext.
- Wordbooks and screenshots are yours to share; exported files include the notes you wrote.

## Data and license

Dictionary data comes from [ECDICT](https://github.com/skywind3000/ECDICT) (MIT); the CET level
notes are in `DATA.md`. The PP-OCRv6_tiny models come from
[PaddlePaddle](https://hf-mirror.com/PaddlePaddle/PP-OCRv6_tiny_det_onnx) (Apache-2.0); Baidu OCR,
DeepSeek and OpenCode Go are subject to their own terms of service.
