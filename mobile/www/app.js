/*
 * EngHelper mobile UI.
 * Runs inside the Android WebView and talks to the platform through window.Bridge
 * (see WebBridge.java). bridge-mock.js provides the same API in a desktop browser.
 */
"use strict";

const APP_VERSION = (() => {
  try {
    if (window.Bridge && typeof Bridge.appVersion === "function") {
      const version = String(Bridge.appVersion() || "").trim();
      if (version) return version;
    }
  } catch (error) {
    /* fall through to the preview label */
  }
  return "开发预览";
})();
/* Build variant, set by variant.js (scripts/build_apk.sh swaps it when
   packaging the teacher edition). */
const PRODUCT_VARIANT = String(window.ENGHELPER_VARIANT || "student").toLowerCase();
const TEACHER_VARIANT = PRODUCT_VARIANT === "teacher";
const LETTERS = "abcdefghijklmnopqrstuvwxyz".split("");
const BOOK_FORMAT = "enghelper.wordbook";

const BAIDU_TOKEN_URL = "https://aip.baidubce.com/oauth/2.0/token";
const BAIDU_ENDPOINTS = {
  handwriting: "https://aip.baidubce.com/rest/2.0/ocr/v1/handwriting",
};
const BAIDU_ERRORS = {
  4: "请求达到上限",
  17: "今日请求量已达上限",
  18: "请求过于频繁（QPS 超限），稍后再试",
  19: "请求总量已达上限",
  110: "access_token 无效或已过期",
  111: "access_token 已过期",
  216015: "模块未开通，请到百度智能云控制台开通「手写文字识别」",
  216100: "请求缺少必要参数",
  216201: "图片格式错误（支持 JPG/PNG/BMP）",
  216202: "图片过大（Base64 后需小于 4MB）",
  216203: "图片长宽比或尺寸不符合要求",
  216204: "图片最短边过小",
  216205: "图片最长边过大",
  216630: "识别失败，请检查图片清晰度",
};

const TAG_LABELS = {
  zk: "中考", gk: "高考", cet4: "四级", cet6: "六级",
  ky: "考研", toefl: "托福", ielts: "雅思", gre: "GRE",
};

/* Exam lists offered by the batch "new wordbook" picker, in display order. */
const EXAM_TAGS = ["cet4", "cet6", "zk", "gk"];
const EXAM_FALLBACK_COUNTS = { zk: 1749, gk: 3278, cet4: 6288, cet6: 8006 };

/* Check-in tracking starts on this local date; earlier days stay grey. */
const CHECKIN_START = "2026-11-23";
const CHECKIN_DEFAULT_COUNT = 30;
const CHECKIN_MAX_COUNT = 500;

/* The teacher edition ships without the check-in feature at all. */
function checkinEnabled() {
  return !TEACHER_VARIANT;
}

const SUFFIX_RULES = [
  ["ies", "y"], ["ied", "y"], ["ier", "y"], ["iest", "y"],
  ["ing", ""], ["ing", "e"], ["ed", ""], ["ed", "e"],
  ["es", ""], ["s", ""], ["ly", ""], ["ily", "y"],
  ["er", ""], ["er", "e"], ["est", ""], ["est", "e"],
  ["ably", "able"], ["ibly", "ible"], ["ally", "al"],
];

const STOPWORDS = new Set(`
a an the and or but if then than that this these those there here of to in on at by for with
about against between into through during before after above below from up down out off over under
again further once only own same so such no not nor too very can will just should now is am are was
were be been being have has had having do does did doing done would could might must shall may
i me my myself we us our ours ourselves you your yours yourself yourselves he him his himself she her
hers herself it its itself they them their theirs themselves what which who whom whose when where why
how all any both each few more most other some many much every either neither also as because while
until unless though although whether yet still even ever never always often sometimes usually
s t re ve ll d m o y ain don didn doesn isn wasn aren weren won couldn wouldn shouldn
one two three four five six seven eight nine ten first second third another others anyone everyone
someone something anything nothing everything somebody many little
sb sth
`.split(/\s+/).filter(Boolean));

const AI_DEFAULTS = {
  deepseek: {
    label: "DeepSeek",
    chat: "https://api.deepseek.com/v1",
    models: "https://api.deepseek.com/models",
    key: "",
    model: "deepseek-chat",
  },
  opencode: {
    label: "OpenCode Go",
    chat: "https://opencode.ai/inference/go/openai/v1",
    models: "https://opencode.ai/inference/go/v1/models",
    key: "",
    model: "deepseek-v4.1-flash",
    bases: {},
  },
  custom: {
    label: "自定义（OpenAI 兼容）",
    chat: "",
    models: "",
    key: "",
    model: "",
  },
};

const CLOUD_SERVER = "https://api.stushark.cn";
/* Legacy, SNI-free endpoint.  Some mainland networks reset TLS 1.2 handshakes
   whose SNI is the (still unfiled) api.stushark.cn domain while TLS 1.3 and the
   bare IP pass; see the 2.2.5 release notes.  Both hosts share one database. */
const LEGACY_CLOUD_SERVER = "https://101.201.154.91";
let cloudServer = CLOUD_SERVER;
let cloudFallback = "";

const DEFAULT_SYNC = {
  server: CLOUD_SERVER,
  username: "",
  token: "",
  enabled: false,
  deviceId: "",
  cursor: 0,
  lastSync: "",
  snapshot: {},
  remoteAvatar: "",
  remoteAvatarUpdatedAt: "",
};

/* Locally cached cloud-dictionary entries (overlay additions/updates) plus
   tombstones pushed by the server.  Kept inside the normal state file so a
   reinstall-free update is enough; capped so it cannot grow without bound. */
const CLOUD_DICT_CACHE_LIMIT = 5000;
const DEFAULT_DICT = {
  version: 0,
  entries: {},
  deleted: {},
  syncedAt: "",
};

const DEFAULT_SETTINGS = {
  ocr: {
    localEnabled: true,
    appId: "",
    apiKey: "",
    secretKey: "",
  },
  ai: {
    active: "deepseek",
    providers: clone(AI_DEFAULTS),
  },
  filterStopwords: true,
  translateDirection: "en2zh",
  reciteShowPos: false,
  sessionId: "",
};

const SYSTEM_PROMPT_EN2ZH = [
  "你是一位面向中文母语学习者的资深英语老师。请翻译用户给出的英文内容，并给出学习提示。",
  "输出要求：",
  "1. 先用 **译文** 给出通顺、忠实的中文翻译，不要逐词罗列；",
  "2. 若原文有习语、歧义或口语色彩，用 **补充** 说明另一种译法或语气（没有则省略本节）；",
  "3. 用 **要点** 列出 1-4 条关键单词、短语或语法提示，每条单独一行；",
  "4. 全部使用 Markdown，简洁克制，不要输出与翻译无关的内容。",
].join("\n");

const SYSTEM_PROMPT_ZH2EN = [
  "你是一位面向中文母语学习者的资深英语老师。请把用户给出的中文翻译成自然、地道的英文，并给出学习提示。",
  "输出要求：",
  "1. 先用 **译文** 给出英文译文，意译优先，不要逐词硬译；",
  "2. 若中文有歧义、口语色彩或更地道的表达，用 **补充** 说明另一种说法（没有则省略本节）；",
  "3. 用 **要点** 列出 1-4 条关键英文单词、搭配或语法提示，每条单独一行，英文词后附简短中文解释；",
  "4. 全部使用 Markdown，简洁克制，不要输出与翻译无关的内容。",
].join("\n");

/* ------------------------------------------------------------------ state */
const STATE_VERSION = 2;
const AUX_SNAPSHOT = "sync-snapshot";
const AUX_DICT = "dict-cache";

const state = {
  version: STATE_VERSION,
  settings: clone(DEFAULT_SETTINGS),
  books: [],
  current: "",
  currentId: "",
  account: null,
  session: null,
  sync: clone(DEFAULT_SYNC),
  dict: clone(DEFAULT_DICT),
  checkins: {},
  /* Per-book words already used in the current check-in cycle.  A word only
     repeats after every word of the book has appeared once. */
  checkinSeen: {},
};

const translateCandidates = [];
const ocrCandidates = [];
const ocrPhrases = [];
const ocrFuzzy = [];
const ocrLines = [];
const ocrImages = [];
/* Bumped on every add / remove / re-crop so the recognition summary can tell
   whether it still describes the current set of images. */
let ocrImagesRev = 0;
const ocrResultStats = { rev: -1, images: 0, words: 0 };
let currentTab = "lookup";
let previousTab = "lookup";
let saveTimer = null;
let searchMode = "prefix";
let translateDirection = "en2zh";
let dictMeta = null;

/* ---------------------------------------------------------------- helpers */
function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function $(selector, root) {
  return (root || document).querySelector(selector);
}

function $$(selector, root) {
  return Array.from((root || document).querySelectorAll(selector));
}

function esc(text) {
  return String(text == null ? "" : text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function escAttr(text) {
  return esc(text).replace(/'/g, "&#39;");
}

function randomId() {
  const bytes = new Uint8Array(16);
  if (window.crypto && crypto.getRandomValues) crypto.getRandomValues(bytes);
  else for (let index = 0; index < bytes.length; index += 1) bytes[index] = Math.floor(Math.random() * 256);
  return Array.from(bytes).map((value) => value.toString(16).padStart(2, "0")).join("");
}

function nowPrecise() {
  const date = new Date();
  const pad = (n, width) => String(n).padStart(width || 2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ` +
    `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}.` +
    `${pad(date.getMilliseconds(), 3)}`;
}

function now() {
  const date = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ` +
    `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

/* ------------------------------------------------------------- check-in */
/* The check-in day rolls over at 04:00 local time: a round that ends at 01:30
   still belongs to the previous day.  Every check-in date (records, calendar
   "today", day summaries) goes through dateKey(), so this is the single knob. */
const CHECKIN_DAY_START_HOUR = 4;

function checkinDate(value) {
  const date = value ? new Date(value) : new Date();
  if (date.getHours() < CHECKIN_DAY_START_HOUR) date.setDate(date.getDate() - 1);
  return date;
}

function dateKey(date) {
  const value = checkinDate(date);
  const pad = (n) => String(n).padStart(2, "0");
  return `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())}`;
}

function monthKey(year, monthIndex) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${year}-${pad(monthIndex + 1)}`;
}

/* Keep only well-formed "YYYY-MM-DD" records with a positive word count. */
function normalizeCheckins(saved) {
  const result = {};
  if (!saved || typeof saved !== "object") return result;
  for (const [key, value] of Object.entries(saved)) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(key)) continue;
    if (!value || typeof value !== "object") continue;
    const count = Math.max(0, Math.round(Number(value.count) || 0));
    const record = {
      count,
      at: normalizeStamp(value.at) || `${key} 00:00:00`,
      book: String(value.book || ""),
    };
    // Records written before the missed-word feature have no `wrong` key at
    // all; that absence is what keeps those old dots inert.
    if (Array.isArray(value.wrong)) {
      const wrong = [];
      for (const word of value.wrong) {
        const clean = String(word || "").trim().toLowerCase();
        if (clean && !wrong.includes(clean)) wrong.push(clean);
      }
      record.wrong = wrong;
      record.perfect = value.perfect === true && wrong.length === 0;
    } else if (value.perfect === true) {
      // Legacy records carry no missed-word list, but the server may still know
      // the day ended perfect; keep the green dot alive on a fresh install.
      record.perfect = true;
    }
    if (value.last && typeof value.last === "object") {
      const lastWrong = [];
      for (const word of Array.isArray(value.last.wrong) ? value.last.wrong : []) {
        const clean = String(word || "").trim().toLowerCase();
        if (clean && !lastWrong.includes(clean)) lastWrong.push(clean);
      }
      record.last = {
        total: Math.max(0, Math.round(Number(value.last.total) || 0)),
        wrong: lastWrong,
        book: String(value.last.book || ""),
        mode: value.last.mode === "zh" ? "zh" : "en",
        at: normalizeStamp(value.last.at) || record.at,
      };
    }
    result[key] = record;
  }
  return result;
}

function checkinRecord(key) {
  return state.checkins[key] || null;
}

/* Keep only lowercase word keys; malformed entries are ignored. */
function normalizeCheckinSeen(saved) {
  const result = {};
  if (!saved || typeof saved !== "object") return result;
  for (const [bookKey, words] of Object.entries(saved)) {
    if (!Array.isArray(words)) continue;
    const clean = [];
    for (const word of words) {
      const key = String(word || "").trim().toLowerCase();
      if (key && !clean.includes(key)) clean.push(key);
    }
    if (clean.length) result[String(bookKey)] = clean;
  }
  return result;
}

function checkinSeenKey(book) {
  return String((book && (book.id || book.name)) || "");
}

function markCheckinSeen(book, words) {
  const key = checkinSeenKey(book);
  if (!key) return;
  const seen = new Set(state.checkinSeen[key] || []);
  for (const word of words || []) {
    const value = String(word || "").trim().toLowerCase();
    if (value) seen.add(value);
  }
  state.checkinSeen[key] = [...seen];
}

function checkinDaysInMonth(year, monthIndex) {
  const prefix = monthKey(year, monthIndex) + "-";
  return Object.keys(state.checkins).filter((key) => key.startsWith(prefix));
}

function recordCheckin(count, bookName) {
  const key = dateKey();
  const previous = state.checkins[key];
  state.checkins[key] = {
    count: (previous ? previous.count : 0) + Math.max(0, Math.round(Number(count) || 0)),
    at: now(),
    book: String(bookName || (previous && previous.book) || ""),
    wrong: previous && Array.isArray(previous.wrong) ? previous.wrong : [],
    perfect: Boolean(previous && previous.perfect),
    ...(previous && previous.last ? { last: previous.last } : {}),
  };
  persist();
  scheduleCheckinSync();
  return state.checkins[key];
}

/* Add today's missed words to the day record.  A day only turns green once it
   has a check-in and no word is left unremembered. */
function addCheckinWrong(bookName, words) {
  const key = dateKey();
  const previous = state.checkins[key];
  const wrong = new Set(previous && Array.isArray(previous.wrong) ? previous.wrong : []);
  for (const word of words || []) {
    const clean = String(word || "").trim().toLowerCase();
    if (clean) wrong.add(clean);
  }
  state.checkins[key] = {
    count: previous ? Number(previous.count) || 0 : 0,
    at: now(),
    book: String(bookName || (previous && previous.book) || ""),
    wrong: [...wrong],
    perfect: wrong.size === 0 && (previous ? Number(previous.count) || 0 : 0) > 0,
    ...(previous && previous.last ? { last: previous.last } : {}),
  };
  persist();
  scheduleCheckinSync();
  return state.checkins[key];
}

/* A word answered correctly during remediation no longer counts as missed for
   that day; when the list is empty the day turns green. */
function clearCheckinWrong(words) {
  const key = dateKey();
  const previous = state.checkins[key];
  if (!previous) return null;
  const drop = new Set((words || []).map((word) => String(word || "").trim().toLowerCase()).filter(Boolean));
  const wrong = (Array.isArray(previous.wrong) ? previous.wrong : []).filter((word) => !drop.has(word));
  state.checkins[key] = {
    count: Number(previous.count) || 0,
    at: now(),
    book: String(previous.book || ""),
    wrong,
    perfect: wrong.length === 0 && Number(previous.count) > 0,
    ...(previous.last ? { last: previous.last } : {}),
  };
  persist();
  scheduleCheckinSync();
  return state.checkins[key];
}

function checkinWrongWords(key) {
  const record = state.checkins[key];
  return record && Array.isArray(record.wrong) ? record.wrong : [];
}

/* ---------------------------------------------- check-in records (cloud) */
let checkinSyncTimer = null;

/* Merge server-side records into the local map (per day: keep the larger
   count).  The desktop app only reads these records, the phone writes them. */
function mergeCheckins(remote) {
  let changed = false;
  for (const [key, value] of Object.entries(remote || {})) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(key) || !value || typeof value !== "object") continue;
    const count = Math.max(0, Math.round(Number(value.count) || 0));
    const current = state.checkins[key];
    if (!current || count > (Number(current.count) || 0)) {
      const merged = {
        count,
        at: normalizeStamp(value.at) || `${key} 00:00:00`,
        book: String(value.book || (current && current.book) || ""),
      };
      // Missed-word detail lives only on this device; keep it across merges,
      // and keep legacy records (no `wrong` key) untracked.
      if (current && Array.isArray(current.wrong)) {
        merged.wrong = current.wrong;
        merged.perfect = current.perfect === true;
      } else {
        merged.perfect = value.perfect === true || Boolean(current && current.perfect === true);
      }
      if (current && current.last) merged.last = current.last;
      state.checkins[key] = merged;
      changed = true;
    }
  }
  if (changed) {
    persist();
    if (currentSettingsPage === "account") renderCheckinCard();
  }
  return changed;
}

async function syncCheckins() {
  if (!state.sync.token || !state.account) return null;
  try {
    const data = await syncHttp(
      syncBase(),
      "POST",
      "/api/v1/checkins",
      { days: state.checkins },
      state.sync.token
    );
    mergeCheckins(data && data.days);
    return data;
  } catch (error) {
    console.warn("check-in sync failed", error.message || error);
    return null;
  }
}

function scheduleCheckinSync(delay = 1500) {
  if (!state.sync.token) return;
  if (checkinSyncTimer) clearTimeout(checkinSyncTimer);
  checkinSyncTimer = setTimeout(() => {
    checkinSyncTimer = null;
    syncCheckins();
  }, delay);
}

/* Normalise any incoming timestamp to "YYYY-MM-DD HH:MM:SS" so that the
   last-write-wins comparisons stay valid.  ISO strings with a timezone are
   converted to local time; everything else is parsed as local wall time. */
function normalizeStamp(value) {
  if (value == null || value === "") return "";
  if (typeof value === "number") {
    const stamp = new Date(value);
    if (Number.isNaN(stamp.getTime())) return "";
    const pad = (n) => String(n).padStart(2, "0");
    return `${stamp.getFullYear()}-${pad(stamp.getMonth() + 1)}-${pad(stamp.getDate())} ` +
      `${pad(stamp.getHours())}:${pad(stamp.getMinutes())}:${pad(stamp.getSeconds())}`;
  }
  let text = String(value).trim();
  if (!text) return "";
  if (/T.*(?:Z|[+-]\d{2}:?\d{2})$/.test(text)) {
    const stamp = new Date(text);
    if (!Number.isNaN(stamp.getTime())) return normalizeStamp(stamp.getTime());
  }
  const match = /^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[T\s](\d{1,2}):(\d{1,2})(?::(\d{1,2}))?)?/.exec(text);
  if (match) {
    const pad = (n) => String(Number(n) || 0).padStart(2, "0");
    return `${match[1]}-${pad(match[2])}-${pad(match[3])} ` +
      `${pad(match[4] || 0)}:${pad(match[5] || 0)}:${pad(match[6] || 0)}`;
  }
  return "";
}

/* Clamp timestamps from other devices/imports that are in the future: a
   future stamp would otherwise win every comparison and freeze the entry. */
function safeStamp(value, fallback) {
  const stamp = normalizeStamp(value) || normalizeStamp(fallback);
  if (!stamp) return now();
  return stamp > now() ? now() : stamp;
}

let toastTimer = null;
function toast(message, duration) {
  const node = $("#toast");
  node.textContent = message;
  node.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.classList.remove("show"), duration || 2200);
}

function setBusy(button, busy, busyLabel) {
  if (!button) return;
  if (busy) {
    button.dataset.label = button.textContent;
    button.disabled = true;
    button.innerHTML = `<span class="spinner"></span>${esc(busyLabel || "处理中…")}`;
  } else {
    button.disabled = false;
    button.textContent = button.dataset.label || button.textContent;
  }
}

function mergeSettings(saved) {
  const merged = clone(DEFAULT_SETTINGS);
  if (!saved || typeof saved !== "object") return merged;
  if (saved.ocr && typeof saved.ocr === "object") {
    Object.assign(merged.ocr, saved.ocr);
    if (typeof saved.ocr.localEnabled !== "boolean") {
      // Migrate the old two-engine setting: engine "baidu" means local is off.
      merged.ocr.localEnabled = saved.ocr.engine !== "baidu";
    }
  }
  if (saved.ai && typeof saved.ai === "object") {
    merged.ai.active = saved.ai.active || merged.ai.active;
    if (saved.ai.providers && typeof saved.ai.providers === "object") {
      for (const [key, value] of Object.entries(saved.ai.providers)) {
        if (!merged.ai.providers[key]) merged.ai.providers[key] = Object.assign({}, AI_DEFAULTS.custom);
        Object.assign(merged.ai.providers[key], value);
        if (key === "opencode") {
          merged.ai.providers[key].bases = Object.assign({}, (value && value.bases) || {});
        }
      }
    }
    const deepseek = merged.ai.providers.deepseek;
    if (deepseek && /^https?:\/\/api\.deepseek\.com\/v1\/models\/?$/i.test(String(deepseek.models || ""))) {
      deepseek.models = "https://api.deepseek.com/models";
    }
  }
  if (typeof saved.filterStopwords === "boolean") merged.filterStopwords = saved.filterStopwords;
  if (saved.translateDirection === "zh2en" || saved.translateDirection === "en2zh") {
    merged.translateDirection = saved.translateDirection;
  }
  if (typeof saved.reciteShowPos === "boolean") merged.reciteShowPos = saved.reciteShowPos;
  if (saved.sessionId) merged.sessionId = saved.sessionId;
  return merged;
}

function ensureSessionId() {
  if (!state.settings.sessionId) {
    state.settings.sessionId = "m-" + Math.random().toString(36).slice(2) + Date.now().toString(36);
    persist();
  }
}

function normalizeDictState(saved) {
  const next = clone(DEFAULT_DICT);
  if (!saved || typeof saved !== "object") return next;
  next.version = Math.max(0, Number(saved.version) || 0);
  next.syncedAt = typeof saved.syncedAt === "string" ? saved.syncedAt : "";
  const sourceEntries = saved.entries && typeof saved.entries === "object" ? saved.entries : {};
  for (const [key, row] of Object.entries(sourceEntries)) {
    if (!Array.isArray(row) || row.length < 6) continue;
    const word = String(row[0] || "").trim();
    if (!word) continue;
    next.entries[key] = [
      word,
      String(row[1] || ""),
      String(row[2] || ""),
      String(row[3] || ""),
      String(row[4] || ""),
      Number(row[5]) || 0,
    ];
  }
  const sourceDeleted = saved.deleted && typeof saved.deleted === "object" ? saved.deleted : {};
  for (const key of Object.keys(sourceDeleted)) {
    if (key && typeof key === "string") next.deleted[key] = 1;
  }
  for (const key of Object.keys(next.deleted)) {
    delete next.entries[key];
  }
  const tombstoneKeys = Object.keys(next.deleted);
  if (tombstoneKeys.length > 10000) {
    for (const key of tombstoneKeys.slice(0, tombstoneKeys.length - 10000)) {
      delete next.deleted[key];
    }
  }
  const keys = Object.keys(next.entries);
  for (const key of keys.slice(0, Math.max(0, keys.length - CLOUD_DICT_CACHE_LIMIT))) {
    delete next.entries[key];
  }
  return next;
}

/* ------------------------------------------------------------------- boot */
document.addEventListener("DOMContentLoaded", boot);

function hideBootScreen() {
  const screen = document.getElementById("bootScreen");
  if (screen) screen.remove();
}

/* Variant-only tweaks that must happen before bindStaticUI(): the teacher
   edition drops the check-in button entirely instead of merely hiding it. */
function prepareProductVariant() {
  document.documentElement.classList.toggle("variant-teacher", TEACHER_VARIANT);
  if (!TEACHER_VARIANT) return;
  document.title = "EngHelper 教师版";
  const fab = $("#checkinFab");
  if (fab) fab.remove();
  const aboutName = $("#aboutProductName");
  if (aboutName) aboutName.textContent = "EngHelper 教师版";
}

function hideFatal() {
  const box = document.getElementById("fatalBox");
  if (box) box.remove();
}

function showFatal(message, options) {
  const recover = Boolean(options && options.recover);
  hideBootScreen();
  if (document.getElementById("fatalBox")) return;
  const box = document.createElement("div");
  box.id = "fatalBox";
  box.innerHTML = `<strong>EngHelper 运行出错</strong>
    <div class="msg">${esc(message)}</div>
    <div class="row">
      <button class="btn small" id="fatalCopy">复制错误</button>
      <button class="btn small primary" id="fatalReload">重新加载</button>
      ${recover ? '<button class="btn small" id="fatalRestore">从备份恢复</button>' +
        '<button class="btn small danger" id="fatalReset">重置本地数据</button>' : ""}
    </div>
    ${recover ? '<p class="hint" style="margin-top:8px">应用没有改动你的数据文件。可以先「从备份恢复」，' +
      '或把手机上的 enghelper.json 拷出来后点「重置本地数据」。</p>' : ""}`;
  document.body.appendChild(box);
  $("#fatalCopy").addEventListener("click", () => copyText(message));
  $("#fatalReload").addEventListener("click", () => location.reload());
  if (recover) {
    let resetArmed = 0;
    $("#fatalRestore").addEventListener("click", async () => {
      const ok = await Promise.resolve(Bridge.restoreBackup ? Bridge.restoreBackup() : false);
      if (ok) location.reload();
      else toast("没有可用的备份文件");
    });
    $("#fatalReset").addEventListener("click", async () => {
      if (Date.now() - resetArmed > 4000) {
        resetArmed = Date.now();
        toast("再点一次「重置本地数据」确认清空");
        return;
      }
      const ok = await Promise.resolve(Bridge.resetData ? Bridge.resetData() : false);
      if (ok) location.reload();
      else toast("重置失败，请重启应用后重试");
    });
  }
}

window.addEventListener("error", (event) => {
  showFatal(`${event.message || "脚本错误"}\n${event.filename || ""}:${event.lineno || 0}`);
});

window.addEventListener("unhandledrejection", (event) => {
  const reason = event.reason;
  showFatal("异步错误：" + ((reason && reason.message) || String(reason)));
});

setTimeout(() => {
  if (!window.__booted) {
    showFatal("启动超时：页面脚本没有完成初始化。可以点「重新加载」；仍失败请重启应用。");
  }
}, 10000);

async function boot() {
  if (!window.Bridge) {
    showFatal("原生桥接没有注入（Bridge 未定义），应用无法读写数据。请重新安装 APK。");
    return;
  }
  prepareProductVariant();
  bindStaticUI();
  try {
    await loadState();
  } catch (error) {
    console.error(error);
    showFatal((error && error.message) || String(error), { recover: true });
    return;
  }
  if (TEACHER_VARIANT && Object.keys(state.checkins).length) {
    // No check-in UI in this edition, so do not keep stale statistics around.
    state.checkins = {};
    persist();
  }
  ensureSessionId();
  applyCachedAvatar();
  refreshProfileFromCloud();
  renderHeader();
  renderProviderSelects();
  renderBookSelect();
  renderLibrary();
  setLibraryView("shelf");
  renderShelf();
  fillSettingsForm();
  Recite.showPos = Boolean(state.settings.reciteShowPos);
  setTranslateDirection(state.settings.translateDirection, false);
  loadDictMeta();
  $("#lookupResults").innerHTML = "";
  renderCandidates("translate");
  renderCandidates("ocr");
  switchTab("lookup");
  hideBootScreen();
  // The fuzzy index is only needed on a miss; load it while the UI is idle so
  // the first typo does not wait for the asset.
  const warmFuzzy = () => { void Fuzzy.ensure(); };
  if (typeof window.requestIdleCallback === "function") {
    window.requestIdleCallback(warmFuzzy, { timeout: 3000 });
  } else {
    setTimeout(warmFuzzy, 1800);
  }
  renderCloudDictInfo();
  if (CloudDict.available() && !CloudDict.isPreview()) {
    setTimeout(() => { void CloudDict.sync(); }, 1200);
  }
  updateSyncSummary();
  if (state.sync.token) startProfilePeriodic();
  if (syncReady()) {
    startSyncPeriodic();
    setTimeout(() => syncCycle(true), 1500);
  }
  if (state.sync.token && state.account) {
    // Upload/merge the check-in calendar shortly after launch.
    setTimeout(() => syncCheckins(), 2200);
  }
  window.addEventListener("pagehide", flushPersist);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      flushPersist();
      return;
    }
    if (syncReady()) syncCycle(true);
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) CloudDict.maybeSync();
  });
  setInterval(() => CloudDict.maybeSync(), 5 * 60 * 1000);
  window.addEventListener("online", () => {
    renderCloudDictInfo();
    if (!CloudDict.isPreview()) void CloudDict.sync(true);
  });
  window.addEventListener("offline", () => {
    renderCloudDictInfo();
  });
  hideFatal();
  window.__booted = true;
}

async function loadState() {
  let raw = "";
  try {
    raw = await Bridge.loadData();
  } catch (error) {
    // Reading failed.  Do NOT continue with empty state: persisting would
    // overwrite the user's file.  boot() offers restore/reset instead.
    throw new Error("读取本地数据失败：" + ((error && error.message) || error));
  }

  auxAvailable = typeof Bridge.loadAux === "function" && typeof Bridge.saveAux === "function";
  let auxSnapshot = "";
  let auxDict = "";
  if (auxAvailable) {
    try {
      auxSnapshot = String((await Bridge.loadAux(AUX_SNAPSHOT)) || "");
      auxDict = String((await Bridge.loadAux(AUX_DICT)) || "");
    } catch (error) {
      console.warn("aux state load failed", error);
      auxAvailable = false;
    }
  }

  if (raw) {
    let parsed = null;
    try {
      parsed = JSON.parse(raw);
    } catch (error) {
      console.warn("state json invalid", error);
      throw new Error("本地数据文件已损坏，应用已停止写入以避免覆盖。");
    }
    if (parsed && typeof parsed === "object") {
        migrateState(parsed);
        state.books = Array.isArray(parsed.books)
          ? parsed.books.filter((book) => book && typeof book === "object")
          : [];
        state.current = typeof parsed.current === "string" ? parsed.current : "";
        state.currentId = typeof parsed.currentId === "string" ? parsed.currentId : "";
        state.settings = mergeSettings(parsed.settings);
        state.account = parsed.account && (parsed.account.username || parsed.account.nickname)
          ? parsed.account : null;
        state.session = parsed.session && parsed.session.at ? { at: parsed.session.at } : null;
        state.sync = Object.assign(clone(DEFAULT_SYNC), parsed.sync && typeof parsed.sync === "object" ? parsed.sync : {});
        state.sync.server = cloudServer;
        state.dict = normalizeDictState(parsed.dict);
        state.checkins = normalizeCheckins(parsed.checkins);
        state.checkinSeen = normalizeCheckinSeen(parsed.checkinSeen);
        if (!state.account || !state.sync.token) state.session = null;
        else if (!state.session) state.session = { at: now() };
        if (state.account && !state.account.avatarUpdatedAt) {
          state.account.avatarUpdatedAt = state.account.updated_at || state.account.created_at || now();
        }
    }
  }
  if (!state.books.length) state.books.push(createBook("默认词库"));
  state.books = state.books.filter((book) => book && typeof book === "object");
  const seenBookIds = new Set();
  for (const book of state.books) {
    if (typeof book.name !== "string" || !book.name.trim()) book.name = "未命名词库";
    if (!Array.isArray(book.entries)) book.entries = [];
    book.entries = book.entries.filter((entry) => entry && typeof entry === "object");
    if (!book.id || seenBookIds.has(book.id)) book.id = randomId();
    seenBookIds.add(book.id);
    if (!book.created_at) book.created_at = now();
    if (!book.updated_at) book.updated_at = now();
    for (const entry of book.entries) {
      entry.word = String(entry.word == null ? "" : entry.word).trim();
      entry.added_at = normalizeStamp(entry.added_at) || now();
      entry.updated_at = normalizeStamp(entry.updated_at) || entry.added_at;
    }
    book.entries = dedupeBookEntries(book.entries);
  }
  if (!state.books.length) state.books.push(createBook("默认词库"));
  if (!state.sync.deviceId) state.sync.deviceId = randomId();

  // Snapshot and cloud-dictionary cache live in their own files; fall back to
  // the legacy copies inside the main state and let the next persist migrate.
  if (auxSnapshot) {
    try {
      const parsedSnapshot = JSON.parse(auxSnapshot);
      if (parsedSnapshot && typeof parsedSnapshot === "object") state.sync.snapshot = parsedSnapshot;
    } catch (error) {
      console.warn("aux snapshot invalid", error);
    }
  }
  if (!state.sync.snapshot || typeof state.sync.snapshot !== "object") state.sync.snapshot = {};
  if (auxDict) {
    try {
      const parsedDict = JSON.parse(auxDict);
      if (parsedDict && typeof parsedDict === "object") state.dict = normalizeDictState(parsedDict);
    } catch (error) {
      console.warn("aux dict invalid", error);
    }
  }

  const chosen = state.books.find((book) => book.id === state.currentId) ||
    state.books.find((book) => book.name === state.current) ||
    state.books[0];
  setCurrentBook(chosen);
  state.version = STATE_VERSION;
  persist();
}

/* v1 -> v2: the current wordbook is identified by id (``current`` was a name),
   entries are deduplicated by lower-case word, and the sync snapshot plus the
   cloud-dictionary cache move to auxiliary files. */
function migrateState(parsed) {
  const version = Number(parsed.version) || 1;
  if (version < 2) {
    parsed.currentId = "";
  }
  parsed.version = STATE_VERSION;
  return parsed;
}

function dedupeBookEntries(entries) {
  const byKey = new Map();
  for (const entry of entries) {
    if (!entry || typeof entry !== "object") continue;
    const key = String(entry.word || "").trim().toLowerCase();
    if (!key) continue;
    const previous = byKey.get(key);
    if (!previous) {
      byKey.set(key, entry);
      continue;
    }
    // Keep the newer copy; ties keep the first one so ordering stays stable.
    if (String(entry.updated_at || "") > String(previous.updated_at || "")) {
      byKey.set(key, entry);
    }
  }
  return Array.from(byKey.values());
}

let auxAvailable = true;
let auxBroken = false;
let lastSavedMain = null;
let lastSavedSnapshot = null;
let lastSavedDict = null;
let saveInFlight = false;
let saveAgain = false;
let saveFailureAt = 0;

function handleSaveFailure(error) {
  console.warn("save failed", error);
  if (Date.now() - saveFailureAt < 30000) return;
  saveFailureAt = Date.now();
  toast("保存失败：请检查手机存储空间，稍后会自动重试", 4000);
}

function mainStateJson() {
  if (!auxAvailable || auxBroken) return JSON.stringify(state);
  const payload = Object.assign({}, state, { dict: undefined });
  const sync = Object.assign({}, state.sync);
  delete sync.snapshot;
  payload.sync = sync;
  return JSON.stringify(payload);
}

async function saveAuxState() {
  if (!auxAvailable) return;
  const snapshot = JSON.stringify(state.sync.snapshot || {});
  if (snapshot !== lastSavedSnapshot) {
    const ok = await Bridge.saveAux(AUX_SNAPSHOT, snapshot);
    if (ok === false) throw new Error("saveAux(snapshot) returned false");
    lastSavedSnapshot = snapshot;
  }
  const dict = JSON.stringify(state.dict || {});
  if (dict !== lastSavedDict) {
    const ok = await Bridge.saveAux(AUX_DICT, dict);
    if (ok === false) throw new Error("saveAux(dict) returned false");
    lastSavedDict = dict;
  }
}

async function saveStateNow() {
  if (saveInFlight) {
    saveAgain = true;
    return;
  }
  saveInFlight = true;
  try {
    const main = mainStateJson();
    if (main !== lastSavedMain) {
      const ok = await Bridge.saveData(main);
      if (ok === false) throw new Error("saveData returned false");
      lastSavedMain = main;
    }
    if (!auxBroken) {
      try {
        await saveAuxState();
      } catch (error) {
        // Keep the snapshot/cache in the main file rather than silently losing
        // them when auxiliary writes are unavailable.
        auxBroken = true;
        lastSavedMain = null;
        saveAgain = true;
        handleSaveFailure(error);
      }
    }
  } catch (error) {
    handleSaveFailure(error);
  } finally {
    saveInFlight = false;
    if (saveAgain) {
      saveAgain = false;
      saveStateNow();
    }
  }
}

/* ``skipSyncUpload`` is for writes made by the sync engine itself: the pull
   just applied the server state and the push just uploaded it, so scheduling
   another upload here would make every cycle re-trigger the next one. */
function persist(skipSyncUpload = false) {
  if (!skipSyncUpload) scheduleSyncUpload();
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => { void saveStateNow(); }, 120);
}

/* Best-effort flush for pagehide/background.  The Android bridge writes
   synchronously, so call it directly instead of waiting on a microtask that
   the page may never run. */
function flushPersist() {
  clearTimeout(saveTimer);
  try {
    const main = mainStateJson();
    if (main !== lastSavedMain) {
      const result = Bridge.saveData(main);
      if (result && typeof result.then === "function") {
        result.then((ok) => {
          if (ok === false) handleSaveFailure(new Error("saveData returned false"));
          else lastSavedMain = main;
        });
      } else if (result === false) {
        handleSaveFailure(new Error("saveData returned false"));
      } else {
        lastSavedMain = main;
      }
    }
    if (auxAvailable && !auxBroken) {
      const snapshot = JSON.stringify(state.sync.snapshot || {});
      if (snapshot !== lastSavedSnapshot) {
        const result = Bridge.saveAux(AUX_SNAPSHOT, snapshot);
        if (result && typeof result.then === "function") {
          result.then((ok) => { if (ok !== false) lastSavedSnapshot = snapshot; });
        } else if (result === false) {
          auxBroken = true;
        } else {
          lastSavedSnapshot = snapshot;
        }
      }
      const dict = JSON.stringify(state.dict || {});
      if (dict !== lastSavedDict) {
        const result = Bridge.saveAux(AUX_DICT, dict);
        if (result && typeof result.then === "function") {
          result.then((ok) => { if (ok !== false) lastSavedDict = dict; });
        } else if (result === false) {
          auxBroken = true;
        } else {
          lastSavedDict = dict;
        }
      }
    }
  } catch (error) {
    handleSaveFailure(error);
  }
}

/* -------------------------------------------------------------- navigation */
function switchTab(name) {
  if (!sheetHidden()) closeSheet();
  if (name === currentTab) return;
  if (currentTab !== "settings") previousTab = currentTab;
  currentTab = name;
  document.body.classList.toggle("tab-library", name === "library");
  $$(".tab").forEach((tab) => tab.classList.toggle("active", tab.id === "tab-" + name));
  $$(".nav-btn").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === name));
  $("#main").scrollTop = 0;
  if (name === "ocr") renderOcrBookBar();
  if (name === "library") {
    setLibraryView(libraryView);
    renderShelf();
    if (libraryView === "detail") {
      renderLibrary();
      const list = $("#libList");
      if (list) list.scrollTop = 0;
    } else {
      const shelf = $("#shelfScroll");
      if (shelf) shelf.scrollTop = 0;
    }
  }
  if (name === "settings") {
    fillSettingsForm();
    showSettingsHome();
  }
}

window.__handleBack = function () {
  if (!$("#bookAttrs").classList.contains("hidden")) {
    closeBookAttrs();
    return true;
  }
  // A word detail card opened from the round review sits above the recite
  // overlay (sheet z-index 300 vs overlay 200); back must close the card and
  // leave the review page underneath untouched.
  if (!sheetHidden() && document.body.classList.contains("sheet-over-overlay")) {
    closeSheet();
    return true;
  }
  if (Recite.open) {
    if (!Recite.back()) Recite.close();
    return true;
  }
  if (avatarCropOpen()) {
    cancelAvatarCrop();
    return true;
  }
  if (!document.querySelector("#cropOverlay").classList.contains("hidden")) {
    cancelCrop();
    return true;
  }
  if (!sheetHidden()) {
    closeSheet();
    return true;
  }
  if (currentTab === "settings") {
    if (settingsDetailOpen()) {
      if (!adminBackIfNeeded()) showSettingsHome();
      return true;
    }
    switchTab(previousTab || "lookup");
    return true;
  }
  if (currentTab === "library") {
    if (libraryEditMode) {
      exitLibraryEditMode();
      return true;
    }
    if (libraryView === "detail") {
      showLibraryShelf();
      return true;
    }
    switchTab(previousTab || "lookup");
    return true;
  }
  if (currentTab !== "lookup") {
    switchTab("lookup");
    return true;
  }
  return false;
};

/* ----------------------------------------------------------------- header */
let brandRenderKey = "";

function renderLookupGreeting() {
  const el = $("#lookupGreeting");
  if (!el) return;
  const account = state.account;
  const logged = Boolean(account) && isLoggedIn();
  if (!logged) {
    el.innerHTML = `Hello, <span class="greeting-name">游客</span>`;
    return;
  }
  const username = esc(String(account.username || "游客"));
  if (account.isAdmin) {
    el.innerHTML = `Hello, <span class="greeting-admin">admin</span> <span class="greeting-name is-admin">${username}</span>`;
  } else {
    el.innerHTML = `Hello, <span class="greeting-name">${username}</span>`;
  }
}

function renderHeader() {
  renderLookupGreeting();
  const book = currentBook();
  $("#bookHint").textContent = book
    ? `当前词库：${book.name} · ${book.entries.length} 词`
    : "还没有单词库";
  // Keep the recognition page's wordbook bar in sync here: the brand block
  // below returns early when the account/avatar did not change.
  renderOcrBookBar();

  const logo = $("#brandAvatar");
  const name = $("#brandName");
  if (!logo || !name) return;
  const account = state.account;
  const logged = Boolean(account) && isLoggedIn();
  const guestName = TEACHER_VARIANT ? "EngHelper 教师版" : "EngHelper";
  name.textContent = logged ? String(account.username || guestName) : guestName;
  name.classList.toggle("is-user", logged);
  const brandKey = logged
    ? `${account.username || ""}|${account.avatar || ""}|${account.isAdmin ? 1 : 0}`
    : "guest";
  if (brandRenderKey === brandKey) return;
  brandRenderKey = brandKey;
  logo.classList.toggle("is-avatar", logged);
  logo.classList.toggle("is-admin", logged && !!account.isAdmin);
  if (logged) logo.innerHTML = avatarInner(account);
  else logo.textContent = "E";
}

/* --------------------------------------------------------- cloud dictionary */
const CloudDict = {
  syncing: null,
  syncTimer: null,
  cacheLimit: CLOUD_DICT_CACHE_LIMIT,

  base() {
    return String(cloudServer || "").replace(/\/+$/, "");
  },

  online() {
    return navigator.onLine !== false;
  },

  available() {
    return Boolean(this.base()) && this.online();
  },

  /* The Android build loads assets from file://; http(s) means the desktop
     browser preview, where automatic background sync is skipped so that a
     preview never hammers the production server. */
  isPreview() {
    return /^https?:$/.test(location.protocol);
  },

  cacheCount() {
    return Object.keys(state.dict.entries || {}).length;
  },

  isDeleted(word) {
    const key = String(word || "").toLowerCase();
    return Boolean(key && state.dict.deleted[key]);
  },

  cachedEntry(word) {
    const key = String(word || "").toLowerCase();
    if (!key || this.isDeleted(key)) return null;
    const row = state.dict.entries[key];
    if (!Array.isArray(row) || !row.length) return null;
    // LRU touch: move the hit to the end so the trimmer keeps hot words.
    delete state.dict.entries[key];
    state.dict.entries[key] = row;
    return {
      w: row[0], p: row[1] || "", t: row[2] || "",
      g: row[3] || "", e: row[4] || "", r: Number(row[5]) || 0,
    };
  },

  cachedRows() {
    const rows = [];
    for (const key of Object.keys(state.dict.entries || {})) {
      if (this.isDeleted(key)) continue;
      const row = state.dict.entries[key];
      if (!Array.isArray(row) || !row.length) continue;
      rows.push({
        w: row[0], p: row[1] || "", t: row[2] || "",
        g: row[3] || "", e: row[4] || "", r: Number(row[5]) || 0,
      });
    }
    return rows;
  },

  remember(entry) {
    const word = String((entry && entry.word) || "").trim();
    if (!word) return null;
    const key = word.toLowerCase();
    const row = [
      word,
      String(entry.phonetic || ""),
      String(entry.translation || ""),
      String(entry.tag || ""),
      String(entry.exchange || ""),
      Number(entry.rank) || 0,
    ];
    delete state.dict.entries[key];
    state.dict.entries[key] = row;
    delete state.dict.deleted[key];
    this.trim();
    return row;
  },

  markDeleted(word) {
    const key = String(word || "").toLowerCase();
    if (!key) return;
    delete state.dict.entries[key];
    state.dict.deleted[key] = 1;
  },

  trim() {
    const keys = Object.keys(state.dict.entries);
    if (keys.length <= this.cacheLimit) return;
    for (const key of keys.slice(0, keys.length - this.cacheLimit)) {
      delete state.dict.entries[key];
    }
  },

  applyChanges(changes) {
    for (const change of changes || []) {
      const key = String(change.word || (change.entry && change.entry.word) || "").toLowerCase();
      if (!key) continue;
      if (change.deleted) this.markDeleted(key);
      else if (change.entry) this.remember(change.entry);
    }
  },

  async request(path, options) {
    const opts = options || {};
    const base = this.base();
    if (!base) throw Object.assign(new Error("云端地址未配置"), { code: "offline" });
    const timeout = opts.timeout || 8000;
    let timer = null;
    const timeoutPromise = new Promise((_, reject) => {
      timer = setTimeout(() => {
        reject(Object.assign(new Error("云端响应超时，请检查网络"), { code: "timeout" }));
      }, timeout);
    });
    let response;
    try {
      response = await Promise.race([
        httpRequest(
          opts.method || "GET",
          base + path,
          Object.assign({ Accept: "application/json" }, opts.headers || {}),
          opts.body ? JSON.stringify(opts.body) : "",
          timeout + 1500
        ),
        timeoutPromise,
      ]);
    } catch (error) {
      if (error && error.code) throw error;
      throw Object.assign(new Error("无法连接云端词典，请检查网络"), { code: "network" });
    } finally {
      clearTimeout(timer);
    }
    let data = {};
    if (response.body) {
      try {
        data = JSON.parse(response.body);
      } catch (error) {
        if (response.status >= 400) {
          throw Object.assign(new Error(`云端词典返回 ${response.status}`), {
            status: response.status, code: "http_error",
          });
        }
        throw Object.assign(new Error("云端词典返回格式错误"), { code: "bad_response" });
      }
    }
    if (response.status === 429) {
      throw Object.assign(new Error(data.error || "云端请求过于频繁，请稍后再试"), {
        status: 429, code: "rate_limited",
      });
    }
    if (response.status >= 400) {
      const message = data.error || `云端词典返回 ${response.status}`;
      throw Object.assign(new Error(message), { status: response.status, code: data.code || "http_error" });
    }
    return data;
  },

  async meta() {
    return this.request("/api/v1/dict/meta", { timeout: 6000 });
  },

  async changes(since, limit) {
    const query = `since=${encodeURIComponent(Number(since) || 0)}&limit=${encodeURIComponent(limit || 500)}`;
    return this.request("/api/v1/dict/changes?" + query, { timeout: 12000 });
  },

  normalizeRemote(entry, matched, source) {
    const row = this.remember(entry);
    if (!row) return null;
    return normalize(
      { w: row[0], p: row[1], t: row[2], g: row[3], e: row[4], r: row[5] },
      matched,
      source || "cloud"
    );
  },

  async lookupRemote(word) {
    const query = cleanWord(word);
    if (!query || !/^[a-z]/.test(query.toLowerCase())) {
      return { ok: true, status: "invalid" };
    }
    try {
      const data = await this.request(
        "/api/v1/dict/lookup?word=" + encodeURIComponent(query),
        { timeout: 8000 }
      );
      if (Number(data.version) > Number(state.dict.version)) this.scheduleSync();
      if (data.found && data.entry) {
        const entry = this.normalizeRemote(data.entry, data.matched || query);
        persist();
        return { ok: true, status: "hit", entry };
      }
      if (data.deleted) {
        this.markDeleted(query);
        persist();
        return { ok: true, status: "deleted" };
      }
      return { ok: true, status: "miss" };
    } catch (error) {
      return { ok: false, status: error.code || "error", error };
    }
  },

  async lookupMany(words, exact = false) {
    const unique = [];
    const seen = new Set();
    for (const raw of words || []) {
      const word = cleanWord(raw);
      const key = word.toLowerCase();
      if (!word || seen.has(key)) continue;
      seen.add(key);
      unique.push(word);
    }
    if (!unique.length) return { ok: true, results: {}, deleted: [], missing: [] };
    const results = {};
    const deleted = [];
    const missing = [];
    for (let start = 0; start < unique.length; start += 100) {
      const chunk = unique.slice(start, start + 100);
      try {
        const data = await this.request("/api/v1/dict/lookup", {
          method: "POST",
          body: { words: chunk, exact: Boolean(exact) },
          timeout: 15000,
        });
        if (Number(data.version) > Number(state.dict.version)) this.scheduleSync();
        for (const [key, entry] of Object.entries(data.results || {})) {
          const normalized = this.normalizeRemote(entry, key);
          if (!normalized) continue;
          if (exact && normalized.word.toLowerCase() !== key.toLowerCase()) continue;
          results[key] = normalized;
        }
        for (const key of data.deleted || []) {
          this.markDeleted(key);
          deleted.push(key);
        }
        missing.push(...(data.missing || []));
      } catch (error) {
        persist();
        return {
          ok: false, status: error.code || "error", error,
          results, deleted, missing,
        };
      }
    }
    persist();
    return { ok: true, results, deleted, missing };
  },

  async searchRemote(query, mode) {
    const text = String(query || "").trim();
    if (!text) return { ok: true, entries: [] };
    const remoteMode = /[\u4e00-\u9fff]/.test(text)
      ? "zh"
      : (mode === "exact" || mode === "contains" ? mode : "prefix");
    try {
      const data = await this.request(
        "/api/v1/dict/search?q=" + encodeURIComponent(text) +
          "&mode=" + encodeURIComponent(remoteMode) + "&limit=80",
        { timeout: 15000 }
      );
      if (Number(data.version) > Number(state.dict.version)) this.scheduleSync();
      const entries = [];
      for (const remote of data.results || []) {
        const normalized = this.normalizeRemote(remote, remote.word);
        if (normalized) entries.push(normalized);
      }
      if (entries.length) persist();
      return {
        ok: true, entries, truncated: Boolean(data.truncated),
        mode: data.mode || remoteMode, version: Number(data.version) || 0,
      };
    } catch (error) {
      return { ok: false, status: error.code || "error", error };
    }
  },

  scheduleSync() {
    if (this.syncTimer) return;
    this.syncTimer = setTimeout(() => {
      this.syncTimer = null;
      void this.sync(true);
    }, 500);
  },

  async sync(force) {
    if (this.syncing) return this.syncing;
    if (!this.available()) return { ok: false, status: "offline" };
    this.syncing = (async () => {
      try {
        const meta = await this.meta();
        let head = Number(meta.version) || 0;
        let since = Number(state.dict.version) || 0;
        const previousVersion = since;
        if (head < since) {
          // The server was reset/replaced: drop stale overrides and rebuild.
          state.dict.entries = {};
          state.dict.deleted = {};
          since = 0;
        }
        if (!force && head === since) {
          state.dict.syncedAt = now();
          return { ok: true, applied: 0, version: head, unchanged: true };
        }
        let applied = 0;
        let pages = 0;
        while (pages < 40) {
          const page = await this.changes(since, 500);
          this.applyChanges(page.changes);
          applied += (page.changes || []).length;
          since = Number(page.cursor) || since;
          head = Number(page.version) || head;
          if (!page.has_more) break;
          pages += 1;
        }
        // When the page cap stopped us early, keep `since` so the next run
        // continues instead of silently jumping past the missing range.
        const reachedLimit = pages >= 40 && since < head;
        state.dict.version = reachedLimit ? since : head;
        state.dict.syncedAt = now();
        if (applied || force || state.dict.version !== previousVersion) persist();
        renderCloudDictInfo();
        return { ok: true, applied, version: head };
      } catch (error) {
        return { ok: false, status: error.code || "error", error };
      } finally {
        this.syncing = null;
      }
    })();
    return this.syncing;
  },

  maybeSync() {
    if (!this.available() || this.isPreview()) return;
    const stamp = Date.parse(String(state.dict.syncedAt || "").replace(" ", "T"));
    if (stamp && Date.now() - stamp < 5 * 60 * 1000) return;
    void this.sync();
  },
};

function renderCloudDictInfo() {
  const node = $("#cloudDictInfo");
  if (!node) return;
  const cached = CloudDict.cacheCount();
  const deleted = Object.keys(state.dict.deleted || {}).length;
  const parts = [`本机缓存 ${cached} 条`];
  if (state.dict.version) parts.push(`云端版本 v${state.dict.version}`);
  if (deleted) parts.push(`远端删除 ${deleted}`);
  parts.push(CloudDict.available() ? "已联网" : "离线");
  node.textContent = "云端词典：" + parts.join(" · ") +
    (state.dict.syncedAt ? ` · 同步于 ${state.dict.syncedAt}` : " · 尚未同步");
}

async function syncCloudDictNow() {
  const button = $("#syncCloudDict");
  const status = $("#cloudDictStatus");
  if (!CloudDict.available()) {
    if (status) status.textContent = "当前离线，联网后再试";
    return;
  }
  if (button) button.disabled = true;
  if (status) status.textContent = "正在同步…";
  const result = await CloudDict.sync(true);
  if (status) {
    status.textContent = result.ok
      ? `同步完成：${result.applied} 条变更 · v${result.version}`
      : `同步失败：${result.error ? result.error.message : "网络错误"}`;
  }
  if (button) button.disabled = false;
  renderCloudDictInfo();
}


/* --------------------------------------------------------------- dictionary */
function mergeDictRows(localRows, cloudRows, isDeleted) {
  const merged = [];
  const seen = new Set();
  for (const row of cloudRows) {
    const key = row.w.toLowerCase();
    if (isDeleted(key) || seen.has(key)) continue;
    seen.add(key);
    merged.push(Object.assign({}, row, { cloud: true }));
  }
  for (const row of localRows) {
    const key = row.w.toLowerCase();
    if (isDeleted(key) || seen.has(key)) continue;
    seen.add(key);
    merged.push(row);
  }
  return merged;
}

const Dict = {

  promises: new Map(),
  all: null,

  loadLetter(letter) {
    if (!this.promises.has(letter)) {
      this.promises.set(
        letter,
        (async () => {
          const text = await Bridge.readAsset("dict/" + letter + ".json");
          const rows = JSON.parse(text);
          const arr = rows.map((row) => ({
            w: row[0], p: row[1] || "", t: row[2] || "", g: row[3] || "",
            e: row[4] || "", r: Number(row[5]) || 0,
          }));
          const map = new Map();
          for (const item of arr) {
            const key = item.w.toLowerCase();
            if (!map.has(key)) map.set(key, item);
          }
          return { arr, map };
        })().catch((error) => {
          this.promises.delete(letter);
          throw error;
        })
      );
    }
    return this.promises.get(letter);
  },

  async allLetters() {
    if (this.all) return this.all;
    const rows = [];
    for (const letter of LETTERS) {
      const { arr } = await this.loadLetter(letter);
      rows.push(...arr);
    }
    this.all = rows;
    return rows;
  },

  async lookup(raw, options = {}) {
    const allowLemma = options.allowLemma !== false;
    const query = cleanWord(raw);
    if (!query) return null;
    const lower = query.toLowerCase();
    if (!/^[a-z]/.test(lower)) return null;
    if (CloudDict.isDeleted(lower)) return null;
    const cached = CloudDict.cachedEntry(lower);
    if (cached) return normalize(cached, lower, "cloud");
    const first = lower[0];
    let bucket = await this.loadLetter(first);
    let hit = bucket.map.get(lower);
    if (hit) return normalize(hit, lower);
    if (!allowLemma) return null;
    for (const candidate of lemmaCandidates(lower)) {
      if (!candidate || !/^[a-z]/.test(candidate)) continue;
      if (CloudDict.isDeleted(candidate)) continue;
      const cachedLemma = CloudDict.cachedEntry(candidate);
      if (cachedLemma) return normalize(cachedLemma, lower, "cloud");
      bucket = candidate[0] === first ? bucket : await this.loadLetter(candidate[0]);
      hit = bucket.map.get(candidate);
      if (hit) return normalize(hit, candidate);
    }
    return null;
  },

  /* Resolve a list of words locally; if some are missing and we are online,
     ask the cloud once for the whole batch and keep the hits in the cache. */
  async resolveMany(words) {
    const order = [];
    const seen = new Set();
    for (const raw of words || []) {
      const word = cleanWord(raw);
      const key = word.toLowerCase();
      if (!word || seen.has(key)) continue;
      seen.add(key);
      order.push({ word, key });
    }
    const map = new Map();
    const pending = [];
    // Local exact head words first; inflected forms are left for either the
    // cloud's exact head word or, when offline/absent there, the local lemma
    // fallback below.
    for (const item of order) {
      const entry = await this.lookup(item.word, { allowLemma: false });
      if (entry) map.set(item.key, entry);
      else pending.push(item.word);
    }
    let cloudTried = false;
    if (pending.length && CloudDict.available()) {
      cloudTried = true;
      const batch = await CloudDict.lookupMany(pending, true);
      for (const [key, entry] of Object.entries(batch.results || {})) {
        // The cloud lookup is exact-only: accept a result only when the
        // returned head word matches the requested spelling exactly.  Older
        // servers may still answer with a lemma; those replies are ignored.
        if (entry && String(entry.word || "").toLowerCase() === key.toLowerCase()) {
          map.set(key, entry);
        }
      }
    }
    for (const item of order) {
      if (map.has(item.key)) continue;
      const entry = await this.lookup(item.word);
      if (entry) map.set(item.key, entry);
    }
    return { map, order, cloudTried };
  },

  async search(raw, mode) {
    const query = (raw || "").trim();
    if (!query) return [];
    const cloudRows = CloudDict.cachedRows();
    const isDeleted = (word) => CloudDict.isDeleted(String(word).toLowerCase());
    const fromItem = (item) => normalize(item, item.w, item.cloud ? "cloud" : "");
    if (/[\u4e00-\u9fff]/.test(query)) {
      const all = mergeDictRows(await this.allLetters(), cloudRows, isDeleted);
      const matches = all.filter((item) => (item.t || "").includes(query));
      matches.sort(
        (a, b) =>
          chineseScore(b, query) - chineseScore(a, query) ||
          rankOf(a) - rankOf(b) ||
          a.w.length - b.w.length ||
          a.w.localeCompare(b.w)
      );
      const results = matches.slice(0, 60).map(fromItem);
      results.total = matches.length;
      results.ranked = true;
      return results;
    }
    if (mode === "exact") {
      const entry = await this.lookup(query);
      return entry ? [entry] : [];
    }
    const key = cleanWord(query).toLowerCase();
    if (!key) return [];
    if (mode === "contains") {
      const all = mergeDictRows(await this.allLetters(), cloudRows, isDeleted);
      const matches = all.filter((item) => item.w.toLowerCase().includes(key));
      matches.sort((a, b) => rankOf(a) - rankOf(b) || a.w.length - b.w.length || a.w.localeCompare(b.w));
      const results = matches.slice(0, 80).map(fromItem);
      results.total = matches.length;
      return results;
    }
    const letter = key[0];
    if (!/^[a-z]$/.test(letter)) return [];
    const { arr } = await this.loadLetter(letter);
    const merged = mergeDictRows(arr, cloudRows, isDeleted);
    const matches = merged.filter((item) => item.w.toLowerCase().startsWith(key));
    const exact = matches.find((item) => item.w.toLowerCase() === key);
    matches.sort((a, b) => {
      if (exact) {
        if (a === exact) return -1;
        if (b === exact) return 1;
      }
      return rankOf(a) - rankOf(b) || a.w.length - b.w.length || a.w.localeCompare(b.w);
    });
    const results = matches.slice(0, 80).map(fromItem);
    results.total = matches.length;
    return results;
  },
};

/* ------------------------------------------------------------- fuzzy lookup */
/* BK-tree over the shipped headwords, built by mobile/scripts/build_fuzzy_index.py
   and loaded lazily from fuzzy.bin on the first miss.  Radius 2 catches common
   typos; a frequency + prefix boost keeps "receive" above rare near-misses. */
function commonPrefixLength(a, b) {
  let index = 0;
  const max = Math.min(a.length, b.length, 8);
  while (index < max && a.charCodeAt(index) === b.charCodeAt(index)) index += 1;
  return index;
}

const Fuzzy = {
  words: null,
  edgeStart: null,
  edgeCount: null,
  edgeChild: null,
  edgeDist: null,
  maxRadius: 2,
  loading: null,
  failed: false,
  stack: null,
  levA: null,
  levB: null,

  async ensure() {
    if (this.words) return true;
    if (this.failed) return false;
    if (this.loading) return this.loading;
    this.loading = this.load()
      .catch((error) => {
        this.failed = true;
        console.warn("fuzzy index unavailable:", (error && error.message) || error);
        return false;
      })
      .finally(() => { this.loading = null; });
    return this.loading;
  },

  async load() {
    if (!Bridge.readAssetBase64) return false;
    const base64 = await Bridge.readAssetBase64("fuzzy.bin");
    if (!base64) return false;
    const binary = atob(base64);
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) {
      bytes[index] = binary.charCodeAt(index);
    }
    if (bytes.length < 16 || String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]) !== "EFZ1") {
      return false;
    }
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const version = bytes[4];
    if (version !== 1) return false;
    this.maxRadius = bytes[5] || 2;
    const count = view.getUint32(8, true);
    const wordBytes = view.getUint32(12, true);
    if (count < 2 || 16 + wordBytes > bytes.length) return false;

    let pos = 16;
    const blob = bytes.subarray(pos, pos + wordBytes);
    pos += wordBytes;
    const words = new TextDecoder("utf-8").decode(blob).split("\0");
    if (words.length && words[words.length - 1] === "") words.pop();
    if (words.length !== count) return false;

    const edgeStart = new Uint32Array(count);
    for (let index = 0; index < count; index += 1) {
      edgeStart[index] = bytes[pos] | (bytes[pos + 1] << 8) | (bytes[pos + 2] << 16);
      pos += 3;
    }
    const edgeCount = new Uint16Array(count);
    for (let index = 0; index < count; index += 1) {
      edgeCount[index] = view.getUint16(pos, true);
      pos += 2;
    }
    const edges = count - 1;
    if (pos + edges * 4 > bytes.length) return false;
    const edgeChild = new Uint32Array(edges);
    for (let index = 0; index < edges; index += 1) {
      edgeChild[index] = bytes[pos] | (bytes[pos + 1] << 8) | (bytes[pos + 2] << 16);
      pos += 3;
    }
    const edgeDist = new Uint8Array(edges);
    for (let index = 0; index < edges; index += 1) {
      edgeDist[index] = bytes[pos];
      pos += 1;
    }

    this.words = words;
    this.edgeStart = edgeStart;
    this.edgeCount = edgeCount;
    this.edgeChild = edgeChild;
    this.edgeDist = edgeDist;
    this.stack = new Uint32Array(count);
    return true;
  },

  distance(a, b) {
    const la = a.length;
    const lb = b.length;
    if (!la) return lb;
    if (!lb) return la;
    const size = lb + 1;
    if (!this.levA || this.levA.length < size) {
      this.levA = new Int32Array(Math.max(size, 64));
      this.levB = new Int32Array(Math.max(size, 64));
    }
    let prev = this.levA;
    let cur = this.levB;
    for (let j = 0; j <= lb; j += 1) prev[j] = j;
    for (let i = 1; i <= la; i += 1) {
      cur[0] = i;
      const ca = a.charCodeAt(i - 1);
      for (let j = 1; j <= lb; j += 1) {
        const cost = ca === b.charCodeAt(j - 1) ? 0 : 1;
        const replace = prev[j - 1] + cost;
        const remove = prev[j] + 1;
        const insert = cur[j - 1] + 1;
        let best = replace < remove ? replace : remove;
        if (insert < best) best = insert;
        cur[j] = best;
      }
      const swap = prev; prev = cur; cur = swap;
    }
    this.levA = prev;
    this.levB = cur;
    return prev[lb];
  },

  /* Raw candidates: {word, distance} within maxRadius of the query. */
  search(query, maxRadius) {
    if (!this.words) return [];
    const q = String(query || "").toLowerCase();
    if (q.length < 3 || q.length > 32) return [];
    const radius = Math.min(Math.max(Number(maxRadius) || this.maxRadius, 1), this.maxRadius);
    const stack = this.stack;
    let top = 0;
    stack[top++] = 0;
    const hits = [];
    while (top) {
      const node = stack[--top];
      const d = this.distance(q, this.words[node]);
      if (d <= radius) hits.push({ word: this.words[node], distance: d });
      if (hits.length >= 400) break;
      const low = d - radius;
      const high = d + radius;
      const start = this.edgeStart[node];
      const end = start + this.edgeCount[node];
      for (let edge = start; edge < end; edge += 1) {
        const edgeDistance = this.edgeDist[edge];
        if (edgeDistance >= low && edgeDistance <= high && top < stack.length) {
          stack[top++] = this.edgeChild[edge];
        }
      }
    }
    return hits;
  },

  /* Ranked candidates with both the dictionary entry and the edit distance. */
  async matches(raw, limit = 30, options = {}) {
    const includeExact = options.includeExact === true;
    if (!(await this.ensure())) return [];
    const query = cleanWord(raw).toLowerCase();
    if (!/^[a-z][a-z' \-]*$/.test(query) || query.length < 3 || query.length > 32) return [];
    // Two edits over a 3-4 letter word covers most of the dictionary; keep
    // short lookup suggestions at one edit.  OCR recovery passes radius: 2
    // explicitly because the spec is "r=2 or nothing".
    const defaultRadius = query.length <= 4 ? 1 : this.maxRadius;
    const radius = Math.min(Math.max(Number(options.radius) || defaultRadius, 1), this.maxRadius);
    const hits = this.search(query, radius);
    if (!hits.length) return [];
    hits.sort((a, b) => a.distance - b.distance || a.word.localeCompare(b.word));
    const candidates = limit > 80 ? hits : hits.slice(0, 80);
    const entries = await Promise.all(candidates.map((hit) => Dict.lookup(hit.word)));
    const scored = [];
    candidates.forEach((hit, index) => {
      const entry = entries[index];
      if (!entry) return;
      const word = String(entry.word || "");
      if (!word) return;
      if (!includeExact && word.toLowerCase() === query) return;
      const rank = Number(entry.rank) || 0;
      // A common word two edits away usually beats a rare word one edit away:
      // "recieve" should offer "receive" before "relieve".
      const rankBoost = rank > 0
        ? (rank <= 1000 ? 1.2 : rank <= 3000 ? 0.5 : rank <= 8000 ? 0.2 : 0)
        : 0;
      const common = commonPrefixLength(query, word.toLowerCase());
      const prefixBoost = common >= 4 ? 0.6 : common >= 3 ? 0.3 : 0;
      scored.push({
        entry,
        distance: hit.distance,
        score: hit.distance - rankBoost - prefixBoost,
        rank: rank || Number.MAX_SAFE_INTEGER,
      });
    });
    scored.sort((a, b) =>
      a.score - b.score ||
      a.rank - b.rank ||
      a.entry.word.length - b.entry.word.length ||
      a.entry.word.localeCompare(b.entry.word));
    const seen = new Set();
    const result = [];
    for (const item of scored) {
      const key = item.entry.word.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      result.push(item);
      if (result.length >= limit) break;
    }
    return result;
  },

  async suggest(raw, limit = 6, options = {}) {
    const matches = await this.matches(raw, limit, options);
    return matches.map((item) => item.entry);
  },
};

function normalize(item, matched, source) {
  const exchange = item.e || "";
  const lemmaMatch = /(?:^|\/)0:([^/]+)/.exec(exchange);
  return {
    word: item.w,
    phonetic: item.p || "",
    translation: item.t || "",
    tag: item.g || "",
    exchange,
    rank: Number(item.r) || 0,
    lemma: lemmaMatch ? lemmaMatch[1] : "",
    matched: matched || item.w,
    source: source || "",
  };
}

function rankOf(item) {
  const rank = Number(item.r) || 0;
  return rank > 0 ? rank : Number.MAX_SAFE_INTEGER;
}

/* Relevance for Chinese->English lookup: a core sense ("n. 历史") beats a
   passing mention, and a common word (low COCA/BNC rank) beats a rare one. */
function chineseScore(item, query) {
  const text = item.t || "";
  const index = text.indexOf(query);
  if (index < 0) return 0;
  let score = 0;
  const before = text.slice(Math.max(0, index - 6), index);
  const after = text.charAt(index + query.length);
  if (/(?:^|[;；,，、。\s])\s*[a-z]{1,6}\.\s*$/i.test(before)) {
    score += 12; // right after a part-of-speech marker
  } else if (index === 0 || /[;；,，、。\s（(【\[]$/.test(before)) {
    score += 6;
  }
  if (!after || /[\s,，;；、。：:）)\]】]/.test(after)) score += 3;
  score += Math.max(0, 9 - Math.floor(text.length / 18));
  if (item.g) score += 3;
  const rank = Number(item.r) || 0;
  if (rank > 0) score += Math.max(0, 22 - Math.log10(rank) * 4.5);
  return score;
}

function cleanWord(raw) {
  let text = String(raw == null ? "" : raw).trim().replace(/[’‘]/g, "'");
  text = text.replace(/\s+/g, " ");
  return text.replace(/^[.\s,;:!?"“”]+|[.\s,;:!?"“”]+$/g, "");
}

function lemmaCandidates(word) {
  const result = [];
  const seen = new Set();
  const push = (value) => {
    if (value && value.length >= 2 && !seen.has(value)) {
      seen.add(value);
      result.push(value);
    }
  };
  for (const [suffix, replacement] of SUFFIX_RULES) {
    if (!word.endsWith(suffix)) continue;
    if (suffix === "s" && word.endsWith("ss")) continue;
    const stem = word.slice(0, -suffix.length) + replacement;
    push(stem);
    if (stem.length >= 3 && stem[stem.length - 1] === stem[stem.length - 2] &&
        !"aeiou".includes(stem[stem.length - 1])) {
      push(stem.slice(0, -1));
    }
    if ((suffix === "ing" || suffix === "ed") && stem && !"aeiouy".includes(stem[stem.length - 1])) {
      push(stem + "e");
    }
  }
  return result;
}

function parseForms(exchange) {
  if (!exchange) return "";
  const labels = {
    p: "过去式", d: "过去分词", i: "现在分词", "3": "第三人称单数",
    r: "比较级", t: "最高级", s: "复数",
  };
  const groups = new Map();
  for (const chunk of exchange.split("/")) {
    const index = chunk.indexOf(":");
    if (index < 0) continue;
    const key = chunk.slice(0, index);
    const value = chunk.slice(index + 1);
    if (!labels[key] || !value) continue;
    if (!groups.has(value)) groups.set(value, []);
    const group = groups.get(value);
    if (!group.includes(labels[key])) group.push(labels[key]);
  }
  return Array.from(groups.entries())
    .map(([value, group]) => `${group.join("/")}：${value}`)
    .join(" · ");
}

function tagsHtml(tag, extra) {
  const items = String(tag || "").split(/\s+/).filter(Boolean);
  const extraTag = extra ? `<span class="tag cloud">${esc(extra)}</span>` : "";
  if (!items.length && !extraTag) return "";
  return `<div class="tags">${items
    .map((item) => `<span class="tag">${esc(TAG_LABELS[item] || item)}</span>`)
    .join("")}${extraTag}</div>`;
}

async function loadDictMeta() {
  try {
    dictMeta = JSON.parse(await Bridge.readAsset("dict/meta.json"));
    $("#dictInfo").textContent =
      `离线词典 ${dictMeta.entries.toLocaleString()} 词 · 覆盖中高考/四六级/考研/托福/雅思/GRE 与高频词`;
    const badge = $("#dictBadge");
    if (badge) badge.textContent = `离线词典 ${dictMeta.entries.toLocaleString()} 词`;
    const aboutDict = $("#aboutDict");
    if (aboutDict) aboutDict.textContent = `${dictMeta.entries.toLocaleString()} 词`;
  } catch (error) {
    $("#dictInfo").textContent = "离线词典未加载";
  }
}

/* --------------------------------------------------------------- wordbook */
function createBook(name) {
  return { id: randomId(), name, created_at: now(), updated_at: now(), entries: [] };
}

function currentBook() {
  if (state.currentId) {
    const byId = state.books.find((book) => book.id === state.currentId);
    if (byId) return byId;
  }
  return state.books.find((book) => book.name === state.current) || state.books[0] || null;
}

function setCurrentBook(book) {
  state.currentId = book ? String(book.id || "") : "";
  state.current = book ? String(book.name || "") : "";
}

function isCurrentBook(book) {
  if (!book) return false;
  const current = currentBook();
  return Boolean(current && current.id === book.id);
}

/* Word lookup used to scan every entry, which is O(n) on the OCR candidate
   screen and while adding a list.  The index is a WeakMap keyed by the book
   object, so it never reaches JSON and is dropped with the book.  It is
   rebuilt lazily and only when the entry count changes; structural edits
   invalidate it explicitly. */
const bookIndexCache = new WeakMap();

function wordIndexFor(book) {
  if (!book) return new Map();
  const cached = bookIndexCache.get(book);
  if (cached && cached.length === book.entries.length) return cached.map;
  const map = new Map();
  for (const entry of book.entries) {
    const key = String(entry.word || "").trim().toLowerCase();
    if (key && !map.has(key)) map.set(key, entry);
  }
  bookIndexCache.set(book, { length: book.entries.length, map });
  return map;
}

function invalidateBookIndex(book) {
  if (book) bookIndexCache.delete(book);
}

function updateBookIndex(book, map) {
  if (book) bookIndexCache.set(book, { length: book.entries.length, map });
}

function bookHasWord(book, word) {
  if (!book) return false;
  const key = String(word || "").trim().toLowerCase();
  return Boolean(key) && wordIndexFor(book).has(key);
}

function addEntries(rows, source) {
  const book = currentBook();
  if (!book) return { added: [], skipped: [] };
  const index = wordIndexFor(book);
  const added = [];
  const skipped = [];
  for (const row of rows) {
    const word = String(row.word || "").trim();
    if (!word) continue;
    const key = word.toLowerCase();
    if (index.has(key)) {
      skipped.push(word);
      continue;
    }
    const entry = {
      word,
      phonetic: row.phonetic || "",
      translation: row.translation || "",
      definition: row.definition || "",
      tag: row.tag || "",
      source: row.source || source || "手动",
      note: "",
      added_at: now(),
      updated_at: now(),
      mastered: false,
    };
    book.entries.push(entry);
    index.set(key, entry);
    added.push(word);
  }
  if (added.length) {
    updateBookIndex(book, index);
    book.updated_at = now();
    persist();
    renderHeader();
    renderBookSelect();
    renderLibrary();
  }
  return { added, skipped };
}

/* ----------------------------------------------------------------- picker */
function renderProviderSelects() {
  syncTranslateProviderFields();
}

function activeProvider() {
  const key = state.settings.ai.active;
  return state.settings.ai.providers[key] || state.settings.ai.providers.deepseek;
}

function syncTranslateProviderFields() {
  updateAiSummary();
}

function updateAiSummary() {
  const provider = activeProvider();
  const name = $("#aiSummaryName");
  if (!name) return;
  name.textContent = provider.label || state.settings.ai.active;
  const model = String(provider.model || "未选择模型").trim();
  const local = /^https?:\/\/(127\.0\.0\.1|localhost)([:/]|$)/i.test(String(provider.chat || ""));
  const ready = Boolean(provider.key) || local;
  $("#aiSummaryModel").textContent = ready ? model : `${model} · 未配置 Key`;
  const logo = $("#aiLogo");
  if (logo) {
    logo.textContent = String(provider.label || state.settings.ai.active).trim().slice(0, 1);
    logo.className = "ai-logo " + state.settings.ai.active;
  }
  renderSettingsHome();
}

function providerHost(provider) {
  const match = /^https?:\/\/([^/]+)/.exec(String((provider && provider.chat) || ""));
  return match ? match[1] : "自定义地址";
}

function selectProvider(key) {
  if (!state.settings.ai.providers[key]) return;
  state.settings.ai.active = key;
  persist();
  updateAiSummary();
  renderSettingsAiPage();
}

function setTranslateModel(model) {
  const provider = activeProvider();
  provider.model = String(model || "").trim();
  persist();
  updateAiSummary();
  renderSettingsAiPage();
}

function openAiSheet() {
  pendingSheet = null;
  openSheet();
  renderAiSheet();
}

function modelPickerHtml() {
  const provider = activeProvider();
  const models = Array.isArray(provider.modelList) ? provider.modelList.slice() : [];
  const current = String(provider.model || "").trim();
  return `
    <div class="sheet-section row between" style="align-items:flex-end">
      <div>
        <div class="sheet-label" style="margin-bottom:2px">模型</div>
        <div class="hint" id="modelSheetStatus">${models.length ? `${models.length} 个可选` : "还没有模型列表"}</div>
      </div>
      <button class="btn tiny ghost" id="modelRefresh">刷新列表</button>
    </div>
    <div class="model-list">
      ${models.length ? models.map((id) => `
        <button class="model-option ${id === current ? "active" : ""}" data-model="${escAttr(id)}">
          <span>${esc(id)}</span>${id === current ? '<span class="check">✓</span>' : ""}
        </button>`).join("") : '<div class="model-empty">点「刷新列表」拉取可用模型，或在下面手动输入</div>'}
    </div>
    <div class="row" style="margin-top:10px">
      <input id="modelManual" class="input grow" placeholder="手动输入模型名"
        value="${escAttr(current)}" autocapitalize="off" spellcheck="false">
      <button id="modelApply" class="btn small">使用</button>
    </div>`;
}

function bindModelPicker(rerender) {
  $$("#sheetContent [data-model]").forEach((button) => {
    button.addEventListener("click", () => {
      setTranslateModel(button.dataset.model);
      rerender();
    });
  });
  $("#modelRefresh").addEventListener("click", async () => {
    const button = $("#modelRefresh");
    const status = $("#modelSheetStatus");
    button.disabled = true;
    status.textContent = "正在拉取模型…";
    try {
      const result = await fetchModels(activeProvider());
      const provider = activeProvider();
      provider.modelList = result.list;
      if (Object.keys(result.bases).length) provider.bases = result.bases;
      if (!provider.model && result.list.length) provider.model = result.list[0];
      persist();
      updateAiSummary();
      renderSettingsAiPage();
      rerender();
    } catch (error) {
      status.textContent = "拉取失败：" + aiErrorText(error);
      button.disabled = false;
    }
  });
  $("#modelApply").addEventListener("click", () => {
    const value = $("#modelManual").value.trim();
    if (!value) return toast("模型名不能为空");
    setTranslateModel(value);
    rerender();
  });
}

function renderAiSheet() {
  const providers = state.settings.ai.providers;
  const activeKey = state.settings.ai.active;
  const provider = activeProvider();
  const local = /^https?:\/\/(127\.0\.0\.1|localhost)([:/]|$)/i.test(String(provider.chat || ""));
  const needKey = !provider.key && !local;
  $("#sheetContent").innerHTML = `
    <h2>AI 服务</h2>
    <p class="hint" style="margin-top:8px">选择翻译使用的服务商与模型</p>
    ${needKey ? '<p class="hint sheet-warn">还没有配置 API Key，可在「设置 → AI 翻译」里填写。</p>' : ""}
    <div class="sheet-section">
      <div class="sheet-label">服务商</div>
      <div class="provider-list">
        ${Object.entries(providers).map(([key, item]) => `
          <button class="provider-option ${key === activeKey ? "active" : ""}" data-provider="${escAttr(key)}">
            <span class="provider-logo ${escAttr(key)}">${esc(String(item.label || key).trim().slice(0, 1))}</span>
            <span class="provider-main">
              <b>${esc(item.label || key)}</b>
              <small>${esc(providerHost(item))}</small>
            </span>
            <span class="provider-check">✓</span>
          </button>`).join("")}
      </div>
    </div>
    ${modelPickerHtml()}
    <div class="row" style="margin-top:14px">
      <button id="aiSheetClose" class="btn grow">完成</button>
    </div>`;
  $$("#sheetContent [data-provider]").forEach((button) => {
    button.addEventListener("click", () => {
      selectProvider(button.dataset.provider);
      renderAiSheet();
    });
  });
  bindModelPicker(renderAiSheet);
  $("#aiSheetClose").addEventListener("click", closeSheet);
}

function openModelSheet() {
  pendingSheet = null;
  openSheet();
  renderModelSheet();
}

function renderModelSheet() {
  const provider = activeProvider();
  $("#sheetContent").innerHTML = `
    <h2>选择模型</h2>
    <p class="hint" style="margin-top:8px">${esc(provider.label || state.settings.ai.active)} · ${esc(providerHost(provider))}</p>
    ${modelPickerHtml()}
    <div class="row" style="margin-top:14px">
      <button id="modelSheetClose" class="btn grow">完成</button>
    </div>`;
  bindModelPicker(renderModelSheet);
  $("#modelSheetClose").addEventListener("click", () => {
    closeSheet();
    renderSettingsAiPage();
  });
}

function renderSettingsAiPage() {
  const grid = $("#settingsProviderGrid");
  if (!grid) return;
  const providers = state.settings.ai.providers;
  const activeKey = state.settings.ai.active;
  grid.innerHTML = Object.entries(providers).map(([key, item]) => `
    <button class="provider-option ${key === activeKey ? "active" : ""}" data-settings-provider="${escAttr(key)}">
      <span class="provider-logo ${escAttr(key)}">${esc(String(item.label || key).trim().slice(0, 1))}</span>
      <span class="provider-main">
        <b>${esc(item.label || key)}</b>
        <small>${esc(providerHost(item))}</small>
      </span>
      <span class="provider-check">✓</span>
    </button>`).join("");
  $$("#settingsProviderGrid [data-settings-provider]").forEach((button) => {
    button.addEventListener("click", () => selectSettingsProvider(button.dataset.settingsProvider));
  });
  const provider = activeProvider();
  const modelName = $("#settingsModelName");
  if (modelName) modelName.textContent = provider.model || "未选择模型";
  const hint = $("#settingsModelHint");
  if (hint) {
    const count = (provider.modelList || []).length;
    hint.textContent = count ? `${count} 个可选` : "还没有模型列表";
  }
}

function selectSettingsProvider(key) {
  if (!state.settings.ai.providers[key] || key === state.settings.ai.active) return;
  commitProviderFields();
  state.settings.ai.active = key;
  fillSettingsForm();
  persist();
  updateAiSummary();
}

async function refreshSettingsModels() {
  const button = $("#settingsModelRefresh");
  const status = $("#settingsModelStatus");
  if (!button || !status) return;
  commitProviderFields();
  const provider = activeProvider();
  button.disabled = true;
  status.textContent = "正在拉取…";
  try {
    const result = await fetchModels(provider);
    provider.modelList = result.list;
    if (Object.keys(result.bases).length) provider.bases = result.bases;
    if (!provider.model && result.list.length) provider.model = result.list[0];
    persist();
    updateAiSummary();
    renderSettingsAiPage();
    status.textContent = `已获取 ${result.list.length} 个模型`;
  } catch (error) {
    status.textContent = "失败：" + aiErrorText(error);
  } finally {
    button.disabled = false;
  }
}

/* --------------------------------------------------------------- lookup UI */
function lookupMissMessage(query, info) {
  if (info.fuzzy) {
    return `词典里没有找到「${esc(query)}」`;
  }
  if (info.cloudDeleted) {
    return `「${esc(query)}」已从云端词典移除<br>本机缓存也已同步删除，可以换个词再试`;
  }
  if (!CloudDict.available()) {
    return `本地词典没有「${esc(query)}」<br>当前离线，联网后会先比对云端 77 万词条`;
  }
  if (info.cloudError) {
    const detail = info.cloudError.message || String(info.cloudError);
    return `本地词典没有「${esc(query)}」<br>云端比对失败：${esc(detail)}<br>请检查网络后重试`;
  }
  if (info.cloudMiss) {
    return `本地和云端词典都没有收录「${esc(query)}」<br>可以试试缩短词形或切换匹配方式`;
  }
  return `词典里没有找到「${esc(query)}」<br>试试缩短词形或切换匹配方式`;
}

/* The lookup tab has two layouts: a centered "hero" search while the page is
   idle, and a compact top bar with a result card once a query is running.
   Layout changes are FLIP-animated so the search card glides between them. */
const lookupUi = { mode: "idle", hideTimer: 0, showTimer: 0, moveAnim: null };

function lookupPanelEl() {
  return $("#searchPanel");
}

function lookupContentEl() {
  return $("#lookupContent");
}

function moveLookupPanel(delta) {
  const panel = lookupPanelEl();
  if (!panel || !delta) return;
  if (lookupUi.moveAnim) {
    lookupUi.moveAnim.cancel();
    lookupUi.moveAnim = null;
  }
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const anim = panel.animate(
    [{ transform: `translate3d(0, ${delta}px, 0)` }, { transform: "translate3d(0, 0, 0)" }],
    { duration: 380, easing: "cubic-bezier(0.22, 0.8, 0.2, 1)" }
  );
  lookupUi.moveAnim = anim;
  anim.addEventListener("finish", () => {
    if (lookupUi.moveAnim === anim) lookupUi.moveAnim = null;
  });
}

function showLookupResultsCard() {
  const content = lookupContentEl();
  if (!content) return;
  clearTimeout(lookupUi.hideTimer);
  clearTimeout(lookupUi.showTimer);
  content.classList.add("is-open");
  content.classList.remove("is-leaving");
  // Flush the display change before enabling the opacity transition.
  void content.offsetWidth;
  content.classList.add("is-shown");
}

function hideLookupResultsCard(done) {
  const content = lookupContentEl();
  clearTimeout(lookupUi.showTimer);
  if (!content || !content.classList.contains("is-open")) {
    if (done) done();
    return;
  }
  clearTimeout(lookupUi.hideTimer);
  content.classList.remove("is-shown");
  content.classList.add("is-leaving");
  lookupUi.hideTimer = setTimeout(() => {
    content.classList.remove("is-open", "is-leaving");
    if (done) done();
  }, 200);
}

function setLookupActive() {
  if (lookupUi.mode === "active") {
    showLookupResultsCard();
    return;
  }
  const tab = $("#tab-lookup");
  const main = $("#main");
  const panel = lookupPanelEl();
  clearTimeout(lookupUi.hideTimer);
  lookupUi.mode = "active";
  main.scrollTop = 0;
  const before = panel.getBoundingClientRect().top;
  tab.dataset.lookup = "active";
  const after = panel.getBoundingClientRect().top;
  moveLookupPanel(before - after);
  // Let the search bar reach the top before the result card fades in.
  clearTimeout(lookupUi.showTimer);
  lookupUi.showTimer = setTimeout(showLookupResultsCard, 200);
}

function setLookupIdle(options = {}) {
  const focus = options.focus === true;
  if (lookupUi.mode !== "active") {
    if (focus && document.activeElement !== $("#searchInput")) {
      $("#searchInput").focus({ preventScroll: true });
    }
    return;
  }
  lookupUi.mode = "leaving";
  hideLookupResultsCard(() => {
    lookupUi.mode = "idle";
    const tab = $("#tab-lookup");
    const main = $("#main");
    const panel = lookupPanelEl();
    main.scrollTop = 0;
    const before = panel.getBoundingClientRect().top;
    tab.dataset.lookup = "idle";
    const after = panel.getBoundingClientRect().top;
    if (currentTab === "lookup") moveLookupPanel(before - after);
  });
  if (focus && document.activeElement !== $("#searchInput")) {
    $("#searchInput").focus({ preventScroll: true });
  }
}

function lookupEntryHtml(entry) {
  const inBook = bookHasWord(currentBook(), entry.word);
  return `<div class="word-item">
    <div class="main" data-open-word="${escAttr(entry.word)}">
      <div class="word">${esc(entry.word)}${entry.phonetic ? `<span class="phon">[${esc(entry.phonetic)}]</span>` : ""}</div>
      <div class="translation">${esc(entry.translation).replace(/\n/g, " ")}</div>
      ${tagsHtml(entry.tag, entry.source === "cloud" ? "云端" : "")}
    </div>
    <button class="add-btn ${inBook ? "added" : ""}" data-add-word="${escAttr(entry.word)}" ${inBook ? "disabled" : ""}
            aria-label="加入词库">${inBook ? "✓" : "+"}</button>
  </div>`;
}

async function doSearch() {
  const query = $("#searchInput").value.trim();
  const status = $("#searchStatus");
  const results = $("#lookupResults");
  if (!query) {
    setLookupIdle({ focus: true });
    return;
  }
  $("#searchInput").blur();
  setLookupActive();
  status.textContent = "";
  results.innerHTML = `<div class="empty-block"><span class="spinner"></span>查询中…</div>`;
  try {
    if (searchMode === "fuzzy") {
      const latin = /^[a-z][a-z' \-]*$/i.test(cleanWord(query));
      if (!latin) {
        status.textContent = "";
        results.innerHTML = `<div class="empty-block">模糊匹配只支持英文单词<br>中文请用前缀或包含匹配</div>`;
        return;
      }
      const ok = await Fuzzy.ensure();
      if (!ok) {
        status.textContent = "";
        results.innerHTML = `<div class="empty-block">模糊匹配索引不可用<br>请重新安装应用后再试</div>`;
        return;
      }
      const nearby = await Fuzzy.suggest(query, 40, { includeExact: true });
      if (!nearby.length) {
        status.textContent = "没有相近词";
        results.innerHTML = `<div class="empty-block">没有找到与「${esc(query)}」拼写相近的词<br>试试前缀或包含匹配</div>`;
        return;
      }
      status.textContent = `找到 ${nearby.length} 个拼写相近的词`;
      results.innerHTML = nearby.map(lookupEntryHtml).join("");
      return;
    }
    let entries = await Dict.search(query, searchMode);
    let cloudError = null;
    let cloudMiss = false;
    let cloudUsed = false;
    let cloudDeleted = false;
    if (!entries.length && CloudDict.available()) {
      if (searchMode === "exact" && !/[\u4e00-\u9fff]/.test(query)) {
        const remote = await CloudDict.lookupRemote(query);
        if (remote.ok && remote.status === "hit") {
          entries = [remote.entry];
          cloudUsed = true;
        } else if (remote.ok && remote.status === "deleted") {
          cloudDeleted = true;
        } else if (!remote.ok) {
          cloudError = remote.error;
        } else {
          cloudMiss = true;
        }
      } else {
        const remote = await CloudDict.searchRemote(query, searchMode);
        if (remote.ok && remote.entries.length) {
          entries = remote.entries;
          cloudUsed = true;
        } else if (!remote.ok) {
          cloudError = remote.error;
        } else {
          cloudMiss = true;
        }
      }
    }
    if (!entries.length) {
      let fuzzy = [];
      try {
        fuzzy = await Fuzzy.suggest(query, 6);
      } catch (error) {
        console.warn("fuzzy suggestions failed", error);
      }
      let suggestions = [];
      if (!fuzzy.length) {
        try {
          suggestions = await Dict.search(query.slice(0, 4), "prefix");
        } catch (error) {
          console.warn("suggestions failed", error);
        }
      }
      const shown = fuzzy.length ? fuzzy : suggestions.slice(0, 6);
      const title = fuzzy.length ? "猜你想找" : "相近词";
      results.innerHTML = `<div class="empty-block${fuzzy.length ? " is-compact" : ""}">${lookupMissMessage(query, { cloudError, cloudMiss, cloudDeleted, fuzzy: fuzzy.length })}</div>` +
        (shown.length
          ? `<div class="suggest-title">${title}</div><div class="list">${shown.map(lookupEntryHtml).join("")}</div>`
          : "");
      status.textContent = CloudDict.available()
        ? (cloudDeleted ? "该词已从云端词典移除" : (cloudError ? "云端比对失败" : (cloudMiss ? "云端词典也未收录" : "")))
        : "当前离线";
      return;
    }
    const total = entries.total || entries.length;
    status.textContent = `找到 ${total} 条` +
      (entries.ranked ? " · 按常用度排序" : "") +
      (total > entries.length ? `（显示前 ${entries.length} 条）` : "") +
      (cloudUsed ? " · 云端词典" : "");
    results.innerHTML = entries.map(lookupEntryHtml).join("");
    if (searchMode === "exact" && entries.length === 1) openWordSheet(entries[0]);
  } catch (error) {
    console.error(error);
    results.innerHTML = `<div class="empty-block">查询失败：${esc(error.message || error)}</div>`;
  }
}

function findEntryByWord(word) {
  return Dict.lookup(word);
}

/* ------------------------------------------------------------------- sheet */
let pendingSheet = null;

function sheetHidden() {
  return $("#sheet").classList.contains("hidden");
}

function openSheet() {
  $("#sheet").classList.remove("hidden");
  $("#backdrop").classList.remove("hidden");
}

let wordDetailBack = null;

function closeSheet() {
  // The word detail card can sit on top of another sheet (a check-in day, for
  // example); closing it returns to that sheet instead of emptying the screen.
  if (wordDetailBack) return closeWordDetail();
  document.body.classList.remove("sheet-over-overlay");
  $("#sheet").classList.add("hidden");
  $("#backdrop").classList.add("hidden");
  if (pendingSheet && pendingSheet.resolve) {
    const resolve = pendingSheet.resolve;
    pendingSheet = null;
    resolve(null);
  } else {
    pendingSheet = null;
  }
}

function askText(title, initial) {
  return new Promise((resolve) => {
    pendingSheet = { resolve };
    $("#sheetContent").innerHTML = `
      <h2>${esc(title)}</h2>
      <div class="field" style="margin-top:14px">
        <input id="askInput" class="input" value="${escAttr(initial || "")}" autocapitalize="off" spellcheck="false">
      </div>
      <div class="sheet-actions">
        <button class="btn primary grow" id="askOk">确定</button>
        <button class="btn" id="askCancel">取消</button>
      </div>`;
    openSheet();
    const input = $("#askInput");
    input.focus();
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") $("#askOk").click();
    });
    $("#askOk").addEventListener("click", () => {
      const value = input.value.trim();
      if (!value) return toast("名称不能为空");
      pendingSheet = null;
      closeSheet();
      resolve(value);
    });
    $("#askCancel").addEventListener("click", () => {
      pendingSheet = null;
      closeSheet();
      resolve(null);
    });
  });
}

function confirmAction(title, message) {
  return new Promise((resolve) => {
    pendingSheet = { resolve };
    $("#sheetContent").innerHTML = `
      <h2>${esc(title)}</h2>
      <p class="hint" style="margin-top:10px">${esc(message)}</p>
      <div class="sheet-actions">
        <button class="btn danger grow" id="confirmOk">确定</button>
        <button class="btn grow" id="confirmCancel">取消</button>
      </div>`;
    openSheet();
    $("#confirmOk").addEventListener("click", () => {
      pendingSheet = null;
      closeSheet();
      resolve(true);
    });
    $("#confirmCancel").addEventListener("click", () => {
      pendingSheet = null;
      closeSheet();
      resolve(false);
    });
  });
}

async function openWordSheet(entry) {
  const book = currentBook();
  const inBook = bookHasWord(book, entry.word);
  const forms = parseForms(entry.exchange);
  pendingSheet = null;
  $("#sheetContent").innerHTML = `
    <div class="sheet-word">
      <h2>${esc(entry.word)}</h2>
      ${entry.phonetic ? `<span class="phon">[${esc(entry.phonetic)}]</span>` : ""}
    </div>
    ${tagsHtml(entry.tag, entry.source === "cloud" ? "云端" : "")}
    <div class="sheet-translation">${esc(entry.translation) || "（暂无释义）"}</div>
    ${forms ? `<div class="sheet-meta">词形变化：${esc(forms)}</div>` : ""}
    ${entry.lemma && entry.lemma.toLowerCase() !== entry.word.toLowerCase()
      ? `<div class="sheet-meta">原形：${esc(entry.lemma)}</div>` : ""}
    ${entry.matched && entry.matched !== entry.word.toLowerCase()
      ? `<div class="sheet-meta">由 ${esc(entry.matched)} 匹配而来</div>` : ""}
    ${entry.source === "cloud" ? `<div class="sheet-meta">来自云端词典，已缓存到本机</div>` : ""}
    <div class="sheet-actions">
      <button class="btn primary grow" id="sheetAdd" ${inBook ? "disabled" : ""}>
        ${inBook ? "已在当前词库" : "加入当前词库"}
      </button>
      <button class="btn" id="sheetClose">关闭</button>
    </div>`;
  openSheet();
  $("#sheetClose").addEventListener("click", closeSheet);
  $("#sheetAdd").addEventListener("click", () => {
    const result = addEntries([entry], "查词");
    $("#sheetAdd").disabled = true;
    $("#sheetAdd").textContent = "已在当前词库";
    toast(result.added.length ? `已加入「${currentBook().name}」` : "词库里已有这个单词");
  });
}

/* A wrong word opens a read-only detail card on top of whatever list it came
   from: the round review page (inside the recite overlay) or a day sheet. */
function bookEntryForWord(word) {
  const key = String(word || "").toLowerCase();
  const books = [];
  if (typeof Recite !== "undefined" && Recite.book()) books.push(Recite.book());
  books.push(currentBook());
  for (const book of state.books) books.push(book);
  for (const book of books) {
    if (!book || !Array.isArray(book.entries)) continue;
    const entry = book.entries.find((item) => item && String(item.word || "").toLowerCase() === key);
    if (entry) return { book, entry };
  }
  return { book: null, entry: null };
}

function openWrongWordDetail(word, options = {}) {
  const { book, entry } = bookEntryForWord(word);
  const display = entry ? entry.word : String(word || "");
  const translation = entry ? String(entry.translation || "") : "";
  const phonetic = entry ? String(entry.phonetic || "") : "";
  const tag = entry ? String(entry.tag || "") : "";
  const source = entry ? String(entry.source || "") : "";
  const added = entry ? String(entry.added_at || "") : "";
  wordDetailBack = typeof options.back === "function" ? options.back : null;
  document.body.classList.add("sheet-over-overlay");
  $("#sheetContent").innerHTML = `
    <div class="sheet-word">
      <h2>${esc(display)}</h2>
      ${phonetic ? `<span class="phon">[${esc(phonetic)}]</span>` : ""}
    </div>
    ${tagsHtml(tag, "")}
    <div class="sheet-translation">${translation ? esc(translation) : "词库里已经没有这个单词了"}</div>
    <div class="sheet-meta">状态：${entry ? (entry.mastered ? "已掌握" : "未掌握") : "未收录"}${book ? ` · ${esc(book.name)}` : ""}</div>
    ${source ? `<div class="sheet-meta">来源：${esc(source)}</div>` : ""}
    ${added ? `<div class="sheet-meta">加入时间：${esc(added)}</div>` : ""}
    <div class="sheet-actions">
      <button class="btn primary grow" id="wordDetailClose">${wordDetailBack ? "返回列表" : "关闭"}</button>
    </div>`;
  openSheet();
  $("#wordDetailClose").addEventListener("click", closeWordDetail);
}

function closeWordDetail() {
  const back = wordDetailBack;
  wordDetailBack = null;
  document.body.classList.remove("sheet-over-overlay");
  if (back) {
    back();
    return;
  }
  closeSheet();
}

/* ------------------------------------------------------------------- OCR */
const MIN_CROP = 48;
let cropQueue = [];
let cropBusy = false;
const cropState = {
  resolve: null,
  source: "",
  displayed: null,
  rect: null,
  drag: null,
  loaded: false,
};

function clamp(value, min, max) {
  return Math.min(Math.max(value, min), max);
}

function enqueueCrops(items) {
  if (!items || !items.length) return;
  cropQueue.push(...items);
  void processCropQueue();
}

async function processCropQueue() {
  if (cropBusy) return;
  cropBusy = true;
  const total = cropQueue.length;
  try {
    while (cropQueue.length) {
      const item = cropQueue.shift();
      const index = total - cropQueue.length;
      let source = item.dataUrl;
      if (!source && item.file) {
        try {
          source = (await prepareImage(item.file)).dataUrl;
        } catch (error) {
          toast(`无法读取 ${item.name || "图片"}`);
          continue;
        }
      }
      if (!source) continue;
      const cropped = await openCrop(source, { index, total });
      if (!cropped) continue;
      const base64 = cropped.slice(cropped.indexOf(",") + 1);
      if (item.existingId) {
        const target = ocrImages.find((image) => image.id === item.existingId);
        if (target) {
          target.dataUrl = cropped;
          target.base64 = base64;
        }
      } else {
        ocrImages.push({
          id: "img-" + Date.now() + "-" + Math.random().toString(36).slice(2, 6),
          name: item.name || "图片",
          dataUrl: cropped,
          base64,
        });
      }
      ocrImagesRev += 1;
      renderThumbs();
      refreshOcrStats();
    }
  } finally {
    cropBusy = false;
    renderThumbs();
  }
}

function openCrop(source, options) {
  return new Promise((resolve) => {
    if (cropState.resolve) {
      resolve(null);
      return;
    }
    cropState.resolve = resolve;
    cropState.source = source;
    cropState.loaded = false;
    cropState.drag = null;
    cropState.rect = null;
    const overlay = $("#cropOverlay");
    const title = $("#cropTitle");
    const total = options && options.total ? options.total : 1;
    const index = options && options.index ? options.index : 1;
    if (title) title.textContent = total > 1 ? `裁剪识别区域 ${index}/${total}` : "裁剪识别区域";
    overlay.classList.remove("hidden");
    if (Bridge.setDarkNavigationBar) Bridge.setDarkNavigationBar(true);
    const applyButton = $("#cropApply");
    const originalButton = $("#cropOriginal");
    if (applyButton) applyButton.disabled = true;
    if (originalButton) originalButton.disabled = true;
    const image = $("#cropImage");
    image.onload = () => {
      cropState.loaded = true;
      if (applyButton) applyButton.disabled = false;
      if (originalButton) originalButton.disabled = false;
      initCropBox();
    };
    image.src = source;
  });
}

function initCropBox() {
  const stage = $("#cropStage");
  const image = $("#cropImage");
  if (!stage || !image) return;
  const stageRect = stage.getBoundingClientRect();
  const imageRect = image.getBoundingClientRect();
  if (!imageRect.width || !imageRect.height) return;
  const displayed = {
    x: imageRect.left - stageRect.left,
    y: imageRect.top - stageRect.top,
    w: imageRect.width,
    h: imageRect.height,
  };
  const inset = Math.max(6, Math.round(Math.min(displayed.w, displayed.h) * 0.05));
  cropState.displayed = displayed;
  cropState.rect = {
    x: displayed.x + inset,
    y: displayed.y + inset,
    w: displayed.w - inset * 2,
    h: displayed.h - inset * 2,
  };
  paintCropBox();
}

function paintCropBox() {
  const box = $("#cropBox");
  if (!box || !cropState.rect) return;
  const rect = cropState.rect;
  box.style.left = rect.x + "px";
  box.style.top = rect.y + "px";
  box.style.width = rect.w + "px";
  box.style.height = rect.h + "px";
}

function cropPointerDown(event) {
  if (!cropState.loaded) return;
  const target = event.target;
  const handle = target.dataset ? target.dataset.handle : "";
  if (!handle && !target.closest("#cropBox")) return;
  event.preventDefault();
  cropState.drag = {
    mode: handle || "move",
    startX: event.clientX,
    startY: event.clientY,
    rect: { ...cropState.rect },
  };
  try {
    target.setPointerCapture(event.pointerId);
  } catch (error) {
    /* older WebView ignores pointer capture */
  }
}

function cropPointerMove(event) {
  const drag = cropState.drag;
  if (!drag || !cropState.displayed) return;
  event.preventDefault();
  const displayed = cropState.displayed;
  const dx = event.clientX - drag.startX;
  const dy = event.clientY - drag.startY;
  const minSize = Math.min(MIN_CROP, displayed.w * 0.4, displayed.h * 0.4);
  if (drag.mode === "move") {
    cropState.rect = {
      x: clamp(drag.rect.x + dx, displayed.x, displayed.x + displayed.w - drag.rect.w),
      y: clamp(drag.rect.y + dy, displayed.y, displayed.y + displayed.h - drag.rect.h),
      w: drag.rect.w,
      h: drag.rect.h,
    };
  } else {
    let left = drag.rect.x;
    let top = drag.rect.y;
    let right = drag.rect.x + drag.rect.w;
    let bottom = drag.rect.y + drag.rect.h;
    if (drag.mode.includes("w")) left = clamp(drag.rect.x + dx, displayed.x, right - minSize);
    if (drag.mode.includes("e")) right = clamp(right + dx, left + minSize, displayed.x + displayed.w);
    if (drag.mode.includes("n")) top = clamp(drag.rect.y + dy, displayed.y, bottom - minSize);
    if (drag.mode.includes("s")) bottom = clamp(bottom + dy, top + minSize, displayed.y + displayed.h);
    cropState.rect = { x: left, y: top, w: right - left, h: bottom - top };
  }
  paintCropBox();
}

function cropPointerUp() {
  cropState.drag = null;
}

function cropRotate() {
  const image = $("#cropImage");
  if (!cropState.loaded || !image) return;
  const canvas = document.createElement("canvas");
  canvas.width = image.naturalHeight;
  canvas.height = image.naturalWidth;
  const ctx = canvas.getContext("2d");
  ctx.translate(canvas.width, 0);
  ctx.rotate(Math.PI / 2);
  ctx.drawImage(image, 0, 0);
  const source = canvas.toDataURL("image/jpeg", 0.9);
  cropState.source = source;
  cropState.loaded = false;
  image.onload = () => {
    cropState.loaded = true;
    initCropBox();
  };
  image.src = source;
}

function cropApply() {
  const image = $("#cropImage");
  if (!cropState.loaded || !cropState.displayed || !cropState.rect) return;
  const displayed = cropState.displayed;
  const rect = cropState.rect;
  const scaleX = image.naturalWidth / displayed.w;
  const scaleY = image.naturalHeight / displayed.h;
  const sx = clamp((rect.x - displayed.x) * scaleX, 0, image.naturalWidth - 1);
  const sy = clamp((rect.y - displayed.y) * scaleY, 0, image.naturalHeight - 1);
  const sw = clamp(rect.w * scaleX, 1, image.naturalWidth - sx);
  const sh = clamp(rect.h * scaleY, 1, image.naturalHeight - sy);
  const outScale = Math.min(1, 1600 / Math.max(sw, sh));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(sw * outScale));
  canvas.height = Math.max(1, Math.round(sh * outScale));
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(image, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height);
  finishCrop(canvas.toDataURL("image/jpeg", 0.9));
}

function cropUseOriginal() {
  finishCrop(cropState.source);
}

function cancelCrop() {
  cropQueue.length = 0;
  finishCrop(null);
}

function finishCrop(value) {
  const resolve = cropState.resolve;
  cropState.resolve = null;
  cropState.drag = null;
  cropState.loaded = false;
  cropState.displayed = null;
  cropState.rect = null;
  const overlay = $("#cropOverlay");
  if (overlay) overlay.classList.add("hidden");
  if (Bridge.setDarkNavigationBar) Bridge.setDarkNavigationBar(false);
  const image = $("#cropImage");
  if (image) {
    image.onload = null;
    image.removeAttribute("src");
  }
  if (resolve) resolve(value || null);
}

async function addPickedImages(files) {
  const accepted = Array.from(files || []).filter((file) => /^image\//.test(file.type || ""));
  const list = accepted.slice(0, 6);
  if (!list.length) return;
  if (accepted.length > list.length) {
    toast(`一次最多处理 6 张，已保留前 ${list.length} 张`);
  }
  enqueueCrops(list.map((file) => ({ file, name: file.name || "图片" })));
}

async function prepareImage(file) {
  let bitmap;
  if (typeof createImageBitmap === "function") {
    bitmap = await createImageBitmap(file);
  } else {
    bitmap = await new Promise((resolve, reject) => {
      const image = new Image();
      image.onload = () => resolve(image);
      image.onerror = reject;
      image.src = URL.createObjectURL(file);
    });
  }
  const max = 2000;
  const scale = Math.min(1, max / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  let quality = 0.86;
  let dataUrl = canvas.toDataURL("image/jpeg", quality);
  while (dataUrl.length > 4_200_000 && quality > 0.45) {
    quality -= 0.12;
    dataUrl = canvas.toDataURL("image/jpeg", quality);
  }
  return { dataUrl, base64: dataUrl.slice(dataUrl.indexOf(",") + 1) };
}

function renderThumbs() {
  const container = $("#thumbs");
  container.innerHTML = ocrImages.map((image) => `
    <div class="thumb">
      <img src="${image.dataUrl}" alt="" data-recrop-image="${image.id}">
      <button data-remove-image="${image.id}" aria-label="移除">×</button>
    </div>`).join("") +
    `<button class="thumb-add" id="thumbAdd">＋<br>添加</button>`;
  $("#imageCount").textContent = `${ocrImages.length} 张`;
  const hint = $("#thumbHint");
  if (hint) hint.textContent = ocrImages.length ? "点击缩略图可重新裁剪识别区域" : "";
  const add = $("#thumbAdd");
  if (add) add.addEventListener("click", () => $("#imagePicker").click());
}

/* The summary under the images describes one recognition run, so it is only
   shown while neither the images nor the current wordbook have changed. */
function refreshOcrStats() {
  const count = $("#ocrCount");
  const addable = (row) => row.status === "new" || row.status === "missing";
  const newCount = ocrCandidates.filter(addable).length;
  const fuzzyNew = ocrFuzzy.filter(addable).length;
  if (count) count.textContent = ocrCandidates.length ? `${newCount} 个待加入` : "";
  const status = $("#ocrStatus");
  if (!status) return;
  if (!ocrImages.length) {
    status.textContent = "";
    return;
  }
  if (ocrResultStats.rev === ocrImagesRev) {
    status.textContent = `识别 ${ocrResultStats.images} 张图片，得到 ${ocrResultStats.words} 个单词，` +
      `${newCount + fuzzyNew} 个可加入词库`;
    return;
  }
  status.textContent = ocrResultStats.rev >= 0 ? "图片已变更，重新识别后更新统计" : "";
}

function rememberOcrStats(images, words) {
  ocrResultStats.rev = ocrImagesRev;
  ocrResultStats.images = images;
  ocrResultStats.words = words;
  refreshOcrStats();
}

async function takePhoto() {
  try {
    const base64 = await capturePhoto();
    if (!base64) return;
    enqueueCrops([{ dataUrl: "data:image/jpeg;base64," + base64, name: "拍照" }]);
  } catch (error) {
    const message = String(error.message || error);
    if (!message.includes("取消")) toast(message);
  }
}

/* Camera shortcut on the translate page: same camera + crop flow as the OCR
   tab, but the recognised lines go straight into the translation input. */
async function translateFromCamera() {
  const button = $("#translateCamera");
  const input = $("#translateInput");
  if (!button || !input || button.disabled) return;
  let photo;
  try {
    photo = await capturePhoto();
  } catch (error) {
    const message = String(error.message || error);
    if (!message.includes("取消")) toast(message);
    return;
  }
  if (!photo) return;
  const cropped = await openCrop("data:image/jpeg;base64," + photo, { index: 1, total: 1 });
  if (!cropped) return;
  const base64 = cropped.slice(cropped.indexOf(",") + 1);
  const count = $("#translateCount");
  const previousCount = count.textContent;
  button.disabled = true;
  count.textContent = "识别中…";
  try {
    const lines = await recognizeWithEngine(base64);
    const text = lines.join("\n").trim();
    if (!text) throw new Error("没有识别到文字");
    const current = input.value.replace(/\s+$/, "");
    input.value = current ? current + "\n" + text : text;
    updateTranslateCount();
    input.focus();
    toast("已识别并填入输入框");
  } catch (error) {
    count.textContent = previousCount;
    toast("识别失败：" + (error.message || error));
  } finally {
    button.disabled = false;
  }
}

/* --------------------------------------------------------------- HTTP glue */
let httpSeq = 0;
const httpPending = new Map();

function primaryCloudBase() {
  return String(cloudServer || "").replace(/\/+$/, "");
}

/* Only the packaged Android build falls back; the desktop browser preview must
   never reach out to the production IP on its own. */
function legacyCloudUrl(url) {
  if (typeof location !== "undefined" && location.protocol !== "file:") return "";
  const base = primaryCloudBase();
  const text = String(url || "");
  if (!base || base === LEGACY_CLOUD_SERVER || !text.startsWith(base)) return "";
  return LEGACY_CLOUD_SERVER + text.slice(base.length);
}

function isNetworkFailure(error) {
  const text = String((error && error.message) || error || "");
  return /SocketException|Connection reset|ECONNRESET|ECONNREFUSED|ETIMEDOUT|ENETUNREACH|Network is unreachable|No route to host|SSL|handshake|超时|网络/i.test(text);
}

/* Retry once against the legacy IP when the primary host dies at the network
   layer (the sync/check-in data is identical on both hosts), then keep using
   the working host for the rest of the session. */
function httpRequest(method, url, headers, body, timeoutMs) {
  const base = primaryCloudBase();
  let target = String(url || "");
  if (cloudFallback && base && target.startsWith(base)) {
    target = cloudFallback + target.slice(base.length);
  }
  return httpRequestOnce(method, target, headers, body, timeoutMs).catch((error) => {
    const alt = cloudFallback ? "" : legacyCloudUrl(url);
    if (!alt || !isNetworkFailure(error)) throw error;
    cloudFallback = LEGACY_CLOUD_SERVER;
    console.warn("primary sync host unreachable; retrying on " + LEGACY_CLOUD_SERVER, error.message || error);
    return httpRequestOnce(method, alt, headers, body, timeoutMs);
  });
}

function httpRequestOnce(method, url, headers, body, timeoutMs) {
  return new Promise((resolve, reject) => {
    if (!url) {
      reject(new Error("请求地址为空"));
      return;
    }
    const id = "req-" + (++httpSeq);
    const limit = Number(timeoutMs) > 0 ? Number(timeoutMs) : 130000;
    const timer = setTimeout(() => {
      if (httpPending.has(id)) {
        httpPending.delete(id);
        reject(new Error("请求超时，请检查网络"));
      }
    }, limit);
    httpPending.set(id, { resolve, reject, timer });
    try {
      Bridge.httpRequestAsync(id, method, url, JSON.stringify(headers || {}), body || "");
    } catch (error) {
      clearTimeout(timer);
      httpPending.delete(id);
      reject(error);
    }
  });
}

window.__httpDone = function (id, status, body, error) {
  const pending = httpPending.get(id);
  if (!pending) return;
  httpPending.delete(id);
  clearTimeout(pending.timer);
  if (error) pending.reject(new Error(error));
  else pending.resolve({ status, body: body || "" });
};

const EXPORT_TIMEOUT_MS = 300000;
const exportPending = [];
let exportBusy = false;

function exportFile(name, mime, content, binary) {
  return new Promise((resolve) => {
    if (exportBusy) {
      resolve({ ok: false, name, error: "正在导出上一个文件，请稍候" });
      return;
    }
    exportBusy = true;
    const timer = setTimeout(() => {
      const index = exportPending.findIndex((item) => item.timer === timer);
      if (index >= 0) exportPending.splice(index, 1);
      exportBusy = false;
      resolve({ ok: false, name, error: "导出超时，请重试" });
    }, EXPORT_TIMEOUT_MS);
    exportPending.push({ resolve, timer });
    try {
      if (binary && Bridge.exportFileBase64) Bridge.exportFileBase64(name, mime, content);
      else Bridge.exportFile(name, mime, content);
    } catch (error) {
      const index = exportPending.findIndex((item) => item.timer === timer);
      if (index >= 0) exportPending.splice(index, 1);
      clearTimeout(timer);
      exportBusy = false;
      resolve({ ok: false, name, error: String(error.message || error) });
    }
  });
}

window.__exportDone = function (ok, name, error) {
  const pending = exportPending.shift();
  exportBusy = false;
  if (!pending) return;
  clearTimeout(pending.timer);
  pending.resolve({ ok, name, error });
};

const photoPending = new Map();
const PHOTO_TIMEOUT_MS = 90000;

function capturePhoto() {
  return new Promise((resolve, reject) => {
    const id = "photo-" + Date.now() + "-" + Math.random().toString(36).slice(2, 6);
    const timer = setTimeout(() => {
      if (!photoPending.has(id)) return;
      photoPending.delete(id);
      reject(new Error("拍照超时，请重试"));
    }, PHOTO_TIMEOUT_MS);
    photoPending.set(id, { resolve, reject, timer });
    try {
      Bridge.capturePhoto(id);
    } catch (error) {
      clearTimeout(timer);
      photoPending.delete(id);
      reject(error);
    }
  });
}

window.__photoDone = function (id, base64, error) {
  const pending = photoPending.get(id);
  if (!pending) return;
  photoPending.delete(id);
  clearTimeout(pending.timer);
  if (error || !base64) pending.reject(new Error(error || "拍照失败"));
  else pending.resolve(base64);
};

async function copyText(text) {
  if (!text) return;
  try {
    if (window.Bridge && Bridge.copy) {
      const ok = await Promise.resolve(Bridge.copy(text));
      if (ok === false) {
        toast("复制失败");
        return;
      }
    } else if (navigator.clipboard) {
      await navigator.clipboard.writeText(text);
    }
    toast("已复制");
  } catch (error) {
    toast("复制失败");
  }
}

/* --------------------------------------------------------------- local OCR */
const ocrPending = new Map();

const OCR_TIMEOUT_MS = 120000;

function localOcr(base64) {
  return new Promise((resolve, reject) => {
    if (!window.Bridge || !Bridge.ocrRecognizeAsync) {
      reject(new Error("当前设备不支持本地识别"));
      return;
    }
    const id = "ocr-" + Date.now() + "-" + Math.random().toString(36).slice(2, 6);
    const timer = setTimeout(() => {
      if (!ocrPending.has(id)) return;
      ocrPending.delete(id);
      reject(new Error("本地识别超时，请重试或换一张更小的图片"));
    }, OCR_TIMEOUT_MS);
    ocrPending.set(id, { resolve, reject, timer });
    try {
      Bridge.ocrRecognizeAsync(id, base64);
    } catch (error) {
      clearTimeout(timer);
      ocrPending.delete(id);
      reject(error);
    }
  });
}

window.__ocrDone = function (id, json, error) {
  const pending = ocrPending.get(id);
  if (!pending) return;
  ocrPending.delete(id);
  clearTimeout(pending.timer);
  if (error) {
    pending.reject(new Error(error));
    return;
  }
  try {
    const data = JSON.parse(json || "{}");
    pending.resolve((data.lines || [])
      .map((line) => ({
        text: String(line.text || "").trim(),
        box: Array.isArray(line.box) ? line.box.map(Number) : null,
      }))
      .filter((line) => line.text));
  } catch (parseError) {
    pending.reject(new Error("识别结果解析失败"));
  }
};

/* One switch: local PP-OCRv6_tiny on, or Baidu cloud when it is off and
   configured/reachable. */
function useLocalOcr() {
  return state.settings.ocr.localEnabled !== false;
}

function renderOcrEngineLabel() {
  const link = $("#ocrEngineLink");
  if (!link) return;
  if (useLocalOcr()) {
    link.textContent = "识别引擎 · 本地";
    link.title = "本地 PP-OCRv6_tiny · 离线识别（点按去设置里更换）";
    return;
  }
  link.textContent = baiduReady() ? "识别引擎 · 百度" : "识别引擎 · 未配置";
  link.title = baiduReady()
    ? "百度云端 OCR · 已配置（点按去设置里更换）"
    : "百度云端 OCR 还没有填写 Key（点按去设置）";
}

/* The recognition page shows which wordbook the words will be added to; the
   engine switch moved into the settings sheet. */
function renderOcrBookBar() {
  const title = $("#ocrBookTitle");
  if (!title) return;
  const book = currentBook();
  if (!book) {
    title.textContent = "还没有词库";
    const label = $("#ocrBookLabel");
    if (label) label.textContent = "去「词库」页新建一个";
    return;
  }
  title.textContent = book.name;
  const label = $("#ocrBookLabel");
  if (label) label.textContent = `${book.entries.length} 词 · 识别结果加入这里`;
}

function openOcrBookSheet() {
  if (!state.books.length) return toast("还没有词库");
  const current = currentBook();
  $("#sheetContent").innerHTML = `
    <h2>切换词库</h2>
    <p class="hint" style="margin-top:8px">识别出的单词会加入这里选中的词库</p>
    <div class="book-pick-list">
      ${state.books.map((book) => {
        const active = Boolean(current) && book.name === current.name;
        return `<button type="button" class="book-pick${active ? " is-current" : ""}"
            data-pick-book="${escAttr(bookKey(book))}">
          <span class="book-pick-main">
            <b>${esc(book.name)}</b>
            <small>${book.entries.length} 词</small>
          </span>
          ${active ? `<svg viewBox="0 0 24 24" width="18" height="18" fill="none"
            stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">
            <path d="m5 12 5 5 9-10"></path></svg>` : ""}
        </button>`;
      }).join("")}
    </div>`;
  openSheet();
}

function switchOcrBook(key) {
  const book = findBook(key);
  if (!book) return;
  const changed = !isCurrentBook(book);
  setCurrentBook(book);
  persist();
  renderHeader();
  renderShelf();
  closeSheet();
  if (!changed) return;
  // "new / 已在词库" depends on the wordbook, so re-check the rows against it.
  if (ocrCandidates.length) {
    ocrCandidates.forEach((row) => {
      if (row.status === "missing") return;
      const inBook = bookHasWord(book, row.word);
      row.status = inBook ? "known" : "new";
      row.checked = !inBook;
    });
    renderCandidates("ocr");
    refreshOcrStats();
  }
  if (ocrPhrases.length) {
    ocrPhrases.forEach((row) => {
      if (row.status === "added") return;
      const inBook = bookHasWord(book, row.word);
      row.status = inBook ? "known" : "new";
      row.checked = !inBook;
    });
    renderOcrPhrases();
  }
  toast(`已切换到「${book.name}」`);
}

function setLocalOcr(enabled, save) {
  state.settings.ocr.localEnabled = Boolean(enabled);
  if (save !== false) persist();
  renderOcrEngineLabel();
  renderSettingsHome();
}

function baiduReady() {
  const ocr = state.settings.ocr;
  return Boolean(ocr.apiKey && ocr.secretKey);
}

/* --------------------------------------------------------------- Baidu OCR */
const ocrSession = { token: "", expires: 0 };

function baiduError(data) {
  const code = Number(data.error_code) || 0;
  const hint = BAIDU_ERRORS[code] || "OCR 调用失败";
  const detail = data.error_msg ? `（${data.error_msg}）` : "";
  return new Error(`${hint}${detail}`);
}

async function ocrAccessToken(force) {
  const { apiKey, secretKey } = state.settings.ocr;
  if (!apiKey || !secretKey) throw new Error("还没有填写百度 OCR 的 API Key / Secret Key");
  if (!force && ocrSession.token && Date.now() < ocrSession.expires) return ocrSession.token;
  const url = `${BAIDU_TOKEN_URL}?grant_type=client_credentials&client_id=${encodeURIComponent(apiKey)}` +
    `&client_secret=${encodeURIComponent(secretKey)}`;
  const response = await httpRequest("POST", url, { "Content-Type": "application/x-www-form-urlencoded" }, "");
  let data;
  try {
    data = JSON.parse(response.body || "{}");
  } catch (error) {
    throw new Error("百度 OCR 鉴权返回异常");
  }
  if (data.error) throw new Error("百度 OCR 鉴权失败：" + (data.error_description || data.error));
  if (!data.access_token) throw new Error("百度 OCR 鉴权失败：没有 access_token");
  ocrSession.token = data.access_token;
  ocrSession.expires = Date.now() + Math.max(60000, (Number(data.expires_in) || 2592000) * 1000 - 120000);
  return ocrSession.token;
}

async function baiduOcr(token, base64) {
  const url = `${BAIDU_ENDPOINTS.handwriting}?access_token=${encodeURIComponent(token)}`;
  const body = `image=${encodeURIComponent(base64)}&detect_direction=true&probability=true`;
  const response = await httpRequest("POST", url, { "Content-Type": "application/x-www-form-urlencoded" }, body);
  let data;
  try {
    data = JSON.parse(response.body || "{}");
  } catch (error) {
    throw new Error(`百度 OCR 返回异常（HTTP ${response.status}）`);
  }
  if (data.error_code) throw baiduError(data);
  return (data.words_result || []).map((item) => {
    const text = String(item.words || "").trim();
    const loc = item.location || {};
    const left = Number(loc.left);
    const top = Number(loc.top);
    const width = Number(loc.width);
    const height = Number(loc.height);
    const box = [left, top, left + width, top + height].every(Number.isFinite)
      ? [left, top, left + width, top + height]
      : null;
    return { text, box };
  }).filter((line) => line.text);
}

/* Local PP-OCRv6 is a small printed-text model: on cursive notes it can return
   lines that are only half right.  When Baidu keys are configured and the local
   result looks poor, retry once with the handwriting endpoint instead of showing
   gibberish candidates. */
const OCR_FALLBACK_QUALITY = 0.56;

async function ocrLineQuality(lines) {
  const words = [];
  for (const line of lines || []) {
    const text = typeof line === "string" ? line : (line && line.text) || "";
    for (const match of String(text).matchAll(/[A-Za-z][A-Za-z'’\-]*/g)) {
      const word = match[0].replace(/^[-'’]+|[-'’]+$/g, "");
      if (word.length >= 2) words.push(word);
    }
  }
  if (words.length < 4) return 0;
  let known = 0;
  for (const word of words) {
    const lower = word.toLowerCase();
    if (await dictHeadEntry(lower)) known += 1;
    else if (await splitCompoundWord(lower)) known += 1;
  }
  return known / words.length;
}

async function recognizeWithEngine(base64) {
  if (useLocalOcr()) {
    const lines = await localOcr(base64);
    if (!baiduReady()) return lines;
    const quality = await ocrLineQuality(lines);
    if (quality >= OCR_FALLBACK_QUALITY) return lines;
    try {
      const token = await ocrAccessToken(false);
      const cloud = await baiduOcr(token, base64);
      if (cloud.length) {
        toast("本地识别质量较低，已改用百度手写识别");
        return cloud;
      }
    } catch (error) {
      console.warn("cloud OCR fallback failed", error);
    }
    return lines;
  }
  if (!baiduReady()) {
    throw new Error("本地 OCR 已关闭，且百度 OCR 未填写 API Key / Secret Key");
  }
  let token;
  try {
    token = await ocrAccessToken(false);
  } catch (error) {
    throw new Error("本地 OCR 已关闭，百度 OCR 无法连接：" + (error.message || error));
  }
  try {
    return await baiduOcr(token, base64);
  } catch (error) {
    if (!/token/i.test(String(error.message))) {
      throw new Error("百度 OCR 识别失败：" + (error.message || error));
    }
    token = await ocrAccessToken(true);
    return await baiduOcr(token, base64);
  }
}

/* The image card sits centered while the user prepares pictures, then docks
   as a compact strip of square thumbnails while recognition runs. */
const ocrUi = { mode: "idle", hideTimer: 0, moveAnim: null, requestId: 0 };

function ocrHeroEl() {
  return $("#ocrHero");
}

function ocrContentEl() {
  return $("#ocrContent");
}

function moveOcrHero(delta) {
  const hero = ocrHeroEl();
  if (!hero || !delta) return;
  if (ocrUi.moveAnim) {
    ocrUi.moveAnim.cancel();
    ocrUi.moveAnim = null;
  }
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const anim = hero.animate(
    [{ transform: `translate3d(0, ${delta}px, 0)` }, { transform: "translate3d(0, 0, 0)" }],
    { duration: 380, easing: "cubic-bezier(0.22, 0.8, 0.2, 1)" }
  );
  ocrUi.moveAnim = anim;
  anim.addEventListener("finish", () => {
    if (ocrUi.moveAnim === anim) ocrUi.moveAnim = null;
  });
}

function dockOcr() {
  const tab = $("#tab-ocr");
  if (tab.dataset.ocr === "active") return;
  const hero = ocrHeroEl();
  const focused = document.activeElement;
  if (focused && focused !== document.body && hero && hero.contains(focused)) focused.blur();
  const main = $("#main");
  if (currentTab === "ocr") main.scrollTop = 0;
  const before = hero.getBoundingClientRect().top;
  tab.dataset.ocr = "active";
  const after = hero.getBoundingClientRect().top;
  moveOcrHero(before - after);
}

function undockOcr() {
  const tab = $("#tab-ocr");
  if (tab.dataset.ocr !== "active") return;
  const main = $("#main");
  if (currentTab === "ocr") main.scrollTop = 0;
  const hero = ocrHeroEl();
  const before = hero.getBoundingClientRect().top;
  tab.dataset.ocr = "idle";
  const after = hero.getBoundingClientRect().top;
  if (currentTab === "ocr") moveOcrHero(before - after);
}

function revealOcrContent() {
  const content = ocrContentEl();
  clearTimeout(ocrUi.hideTimer);
  content.classList.add("is-open");
  content.classList.remove("is-leaving");
  void content.offsetWidth;
  content.classList.add("is-shown");
}

function showOcrLoading() {
  ocrUi.mode = "loading";
  dockOcr();
  const content = ocrContentEl();
  content.classList.remove("is-result");
  content.classList.add("is-loading");
  revealOcrContent();
}

function showOcrResult() {
  ocrUi.mode = "result";
  dockOcr();
  const content = ocrContentEl();
  content.classList.remove("is-loading");
  content.classList.add("is-result");
  revealOcrContent();
}

function hideOcrContent(done) {
  const content = ocrContentEl();
  if (!content.classList.contains("is-open")) {
    if (done) done();
    return;
  }
  clearTimeout(ocrUi.hideTimer);
  content.classList.remove("is-shown");
  content.classList.add("is-leaving");
  ocrUi.hideTimer = setTimeout(() => {
    content.classList.remove("is-open", "is-leaving", "is-loading", "is-result");
    if (done) done();
  }, 200);
}

function setOcrIdle() {
  if (ocrUi.mode === "idle" || ocrUi.mode === "leaving") return;
  if (ocrUi.mode === "loading") {
    // Ignore the in-flight recognition and re-arm the start button.
    ocrUi.requestId += 1;
    setBusy($("#startOcr"), false);
  }
  ocrUi.mode = "leaving";
  hideOcrContent(() => {
    ocrUi.mode = "idle";
    undockOcr();
  });
}

async function recognizeImages() {
  if (!ocrImages.length) return toast("先添加手写图片");
  if (!useLocalOcr() && !baiduReady()) {
    toast("本地 OCR 已关闭，百度 OCR 还没有填写 Key");
    switchTab("settings");
    openSettingsPage("ocr");
    return;
  }
  const requestId = ++ocrUi.requestId;
  const button = $("#startOcr");
  const status = $("#ocrStatus");
  const loadingText = $("#ocrLoadingText");
  const filter = $("#filterStopwords").checked;
  setBusy(button, true, "识别中…");
  showOcrLoading();
  resetOcrPhrases();
  resetOcrFuzzy();
  await PhraseIndex.load();
  if (loadingText) loadingText.textContent = "正在识别…";
  try {
    const words = [];
    const phraseHits = [];
    ocrLines.length = 0;
    for (let index = 0; index < ocrImages.length; index += 1) {
      if (requestId !== ocrUi.requestId) return;
      const progress = `识别第 ${index + 1}/${ocrImages.length} 张…`;
      status.textContent = progress;
      if (loadingText) loadingText.textContent = progress;
      const lines = await recognizeWithEngine(ocrImages[index].base64);
      if (requestId !== ocrUi.requestId) return;
      const clean = lines.map((line) => (typeof line === "string" ? { text: line, box: null } : line));
      ocrLines.push(...clean);
      phraseHits.push(...collectPhraseHits(clean));
      words.push(...extractWords(clean.map((line) => line.text).join("\n"), filter));
    }
    const unique = [];
    const seen = new Set();
    for (const word of words) {
      const key = word.toLowerCase();
      if (!seen.has(key)) {
        seen.add(key);
        unique.push(word);
      }
    }
    applyPhraseHits(phraseHits);
    if (!unique.length && !ocrPhrases.length) {
      status.textContent = "没有识别到文字，请调整裁剪范围或换一张更清晰的图片";
      toast("没有识别到文字");
      setOcrIdle();
      return;
    }
    status.textContent = `共 ${unique.length} 个单词，正在匹配释义与相近词…`;
    if (loadingText) loadingText.textContent = "正在匹配释义与相近词…";
    const { rows, fuzzyRows } = await resolveOcrWords(unique);
    if (requestId !== ocrUi.requestId) return;
    ocrCandidates.length = 0;
    ocrCandidates.push(...rows);
    ocrFuzzy.length = 0;
    ocrFuzzy.push(...fuzzyRows);
    renderCandidates("ocr");
    renderOcrFuzzy();
    renderOcrPhrases();
    rememberOcrStats(ocrImages.length, unique.length);
    showOcrResult();
  } catch (error) {
    if (requestId !== ocrUi.requestId) return;
    console.error(error);
    status.textContent = "识别失败：" + (error.message || error);
    toast(error.message || "识别失败");
    setOcrIdle();
  } finally {
    if (requestId === ocrUi.requestId) setBusy(button, false);
  }
}

/* ------------------------------------------------------------ word parsing */
function extractWords(text, filterStop) {
  const words = [];
  const seen = new Set();
  const regex = /[A-Za-z][A-Za-z'’\-]*/g;
  let match;
  while ((match = regex.exec(text || ""))) {
    const raw = match[0].replace(/^[-'’]+|[-'’]+$/g, "").replace(/’/g, "'").replace(/'{2,}/g, "'");
    if (!raw) continue;
    // well-known -> well, known;  students' -> students;  it's stays "it's"
    const parts = raw.includes("-") ? raw.split("-") : [raw];
    for (let token of parts) {
      token = token.replace(/'s$/i, "").replace(/'+$/g, "");
      if (!token || token.length < 2) continue;
      const key = token.toLowerCase();
      if (filterStop && STOPWORDS.has(key)) continue;
      if (seen.has(key)) continue;
      seen.add(key);
      words.push(token);
    }
  }
  return words;
}

/* ---------------------------------------------------------------- phrases */
/* The mobile dictionary does not ship phrase entries (see DATA.md), but OCR
   needs a collocation lexicon: phrases.json is [phrase, translation, tag]
   generated by scripts/build_phrase_index.py.  P1 matches contiguous n-grams
   inside one recognized line only; cross-line/column matching comes later. */
const PhraseIndex = {
  map: null,
  lemmas: new Map(),
  maxWords: 5,
  loading: null,

  async load() {
    if (this.map) return this.map;
    if (this.loading) return this.loading;
    this.loading = (async () => {
      try {
        const text = await Bridge.readAsset("phrases.json");
        const rows = JSON.parse(text);
        const map = new Map();
        let maxWords = 2;
        for (const row of rows) {
          const tokens = phraseTokens(row[0]);
          if (tokens.length < 2 || !row[1]) continue;
          const key = tokens.join(" ").toLowerCase();
          if (map.has(key)) continue;
          map.set(key, {
            word: String(row[0]).trim(),
            translation: String(row[1]),
            tag: String(row[2] || ""),
            core: String(row[3] || ""),
          });
          maxWords = Math.max(maxWords, tokens.length);
        }
        this.map = map;
        this.maxWords = Math.min(maxWords, 6);
        try {
          const lemmaText = await Bridge.readAsset("lemmas.json");
          const lemmaRows = JSON.parse(lemmaText);
          if (lemmaRows && typeof lemmaRows === "object") {
            this.lemmas = new Map(Object.entries(lemmaRows));
          }
        } catch (error) {
          // Older builds may not ship lemmas.json; exact-form matching still works.
          this.lemmas = new Map();
        }
      } catch (error) {
        console.warn("phrase index unavailable:", error.message || error);
        this.map = new Map();
      } finally {
        this.loading = null;
      }
      return this.map;
    })();
    return this.loading;
  },
};

const PHRASE_STOPWORDS = new Set(("a an the be am is are was were been being do does did done " +
  "have has had to of in on at for with by from up down out off away back into onto about as than " +
  "that this these those it its one one's sb sth somebody someone something not no and or but if so " +
  "such very more most least own same other another will would shall should can could may might must " +
  "here there when where why how what which who whom whose").split(" "));

function phraseCoreWord(phrase) {
  for (const raw of String(phrase || "").split(/\s+/)) {
    const token = raw.toLowerCase().replace(/[^a-z'\-]/g, "");
    if (!token || PHRASE_STOPWORDS.has(token)) continue;
    return raw.replace(/[^A-Za-z'\-]/g, "");
  }
  return "";
}

function phraseTokens(text) {
  const tokens = String(text || "").toLowerCase().replace(/[’‘]/g, "'").match(/[a-z][a-z'\-]*/g);
  return tokens || [];
}

function phraseTokenBase(token) {
  const lemma = PhraseIndex.lemmas.get(token);
  return lemma || token;
}

function phraseEntryFor(tokens) {
  const map = PhraseIndex.map;
  if (!map) return null;
  const raw = tokens.join(" ");
  const direct = map.get(raw);
  if (direct) return direct;
  const normalized = tokens.map(phraseTokenBase).join(" ");
  if (normalized === raw) return null;
  return map.get(normalized) || null;
}

const PLACEHOLDER_TOKENS = new Set([
  "sb", "sth", "sbs", "sths", "sb's", "sth's", "somebody", "something",
]);

/* Dictionary-style collocations keep their placeholders ("pair sb with sth").
   Drop sb/sth, look up the reduced phrase ("pair with") and keep the written
   form so the whole collocation can go into the wordbook. */
function placeholderPhraseHit(text) {
  const tokens = phraseTokens(text);
  if (tokens.length < 2 || !tokens.some((token) => PLACEHOLDER_TOKENS.has(token))) {
    return null;
  }
  const reduced = tokens.filter((token) => !PLACEHOLDER_TOKENS.has(token));
  if (reduced.length < 2) return null;
  const word = tokens.join(" ");
  const entry = phraseEntryFor(reduced);
  return {
    word,
    translation: entry ? entry.translation : "",
    tag: entry ? entry.tag : "",
    core: entry ? (entry.core || phraseCoreWord(entry.word)) : phraseCoreWord(word),
  };
}

const PHRASE_PARTICLES = new Set(("up down out off away back over through along apart aside in on").split(" "));

/* Separable phrasal verbs: "give it up" / "take the day off".  Only one or two
   words may sit between the verb and its particle, and only on the same OCR
   line, so ordinary prose does not explode into candidates. */
function separablePhraseHits(entries) {
  const map = PhraseIndex.map;
  if (!map || !map.size) return [];
  const hits = [];
  const seen = new Set();
  for (let index = 0; index < entries.length; index += 1) {
    const verb = phraseTokenBase(entries[index].token);
    for (let gap = 1; gap <= 2; gap += 1) {
      const particleIndex = index + gap + 1;
      if (particleIndex >= entries.length) break;
      if (entries[particleIndex].line !== entries[index].line) break;
      const particle = entries[particleIndex].token;
      if (!PHRASE_PARTICLES.has(particle)) continue;
      const key = `${verb} ${particle}`;
      if (seen.has(key)) continue;
      const entry = map.get(key);
      if (!entry) continue;
      seen.add(key);
      hits.push({
        word: entry.word,
        translation: entry.translation,
        tag: entry.tag,
        core: entry.core || phraseCoreWord(entry.word),
      });
    }
  }
  return hits;
}

function matchPhrasesInLine(text) {
  const map = PhraseIndex.map;
  if (!map || !map.size) return [];
  const tokens = phraseTokens(text);
  const hits = [];
  let index = 0;
  while (index < tokens.length) {
    let matched = false;
    const max = Math.min(PhraseIndex.maxWords, tokens.length - index);
    for (let length = max; length >= 2; length -= 1) {
      const entry = phraseEntryFor(tokens.slice(index, index + length));
      if (!entry) continue;
      hits.push({
        word: entry.word,
        translation: entry.translation,
        tag: entry.tag,
        core: entry.core || phraseCoreWord(entry.word),
      });
      index += length;
      matched = true;
      break;
    }
    if (!matched) index += 1;
  }
  const seen = new Set(hits.map((hit) => hit.word.toLowerCase()));
  for (const hit of separablePhraseHits(tokens.map((token) => ({ token, line: 0 })))) {
    if (seen.has(hit.word.toLowerCase())) continue;
    seen.add(hit.word.toLowerCase());
    hits.push(hit);
  }
  return hits;
}

function validBox(line) {
  const box = line && line.box;
  if (!Array.isArray(box) || box.length < 4) return null;
  const [left, top, right, bottom] = box.map(Number);
  if (![left, top, right, bottom].every(Number.isFinite)) return null;
  if (right <= left || bottom <= top) return null;
  return { left, top, right, bottom };
}

/* P2 layout: group OCR lines into columns (vertical gutters) and decide which
   line boundaries may be joined.  Without coordinates every line is its own
   stream, so the P1 "same line only" behaviour is preserved. */
function layoutOcrLines(lines) {
  const items = (lines || [])
    .map((line, index) => ({ line, index, box: validBox(line) }))
    .filter((item) => item.line && String(item.line.text || "").trim());
  if (!items.length) return [];

  const boxed = items.filter((item) => item.box);
  if (!boxed.length) {
    return [{ lines: items.map((item) => item.line), joinable: items.map(() => false) }];
  }

  const spans = boxed.map((item) => [item.box.left, item.box.right]).sort((a, b) => a[0] - b[0]);
  const merged = [];
  for (const span of spans) {
    const last = merged[merged.length - 1];
    if (!last || span[0] > last[1]) merged.push([span[0], span[1]]);
    else last[1] = Math.max(last[1], span[1]);
  }
  const contentLeft = merged[0][0];
  const contentRight = merged[merged.length - 1][1];
  const contentWidth = Math.max(1, contentRight - contentLeft);
  const minGutter = Math.max(24, contentWidth * 0.04);
  const boundaries = [];
  for (let index = 1; index < merged.length; index += 1) {
    const gap = merged[index][0] - merged[index - 1][1];
    if (gap >= minGutter) boundaries.push((merged[index][0] + merged[index - 1][1]) / 2);
  }

  const columns = Array.from({ length: boundaries.length + 1 }, () => []);
  const wide = items.filter((item) => !item.box).map((item) => item);
  for (const item of boxed) {
    const box = item.box;
    const crosses = boundaries.some((boundary) => box.left < boundary && box.right > boundary);
    if (crosses) {
      wide.push(item);
      continue;
    }
    const center = (box.left + box.right) / 2;
    const column = boundaries.filter((boundary) => center > boundary).length;
    columns[column].push(item);
  }

  const streams = [];
  for (const columnItems of columns) {
    if (!columnItems.length) continue;
    columnItems.sort((a, b) => a.box.top - b.box.top || a.box.left - b.box.left);
    const widths = columnItems.map((item) => item.box.right - item.box.left).sort((a, b) => a - b);
    const heights = columnItems.map((item) => item.box.bottom - item.box.top).sort((a, b) => a - b);
    const columnWidth = widths[widths.length - 1];
    const medianHeight = heights[Math.floor(heights.length / 2)] || 24;
    const streamLines = columnItems.map((item) => item.line);
    const joinable = streamLines.map(() => false);
    for (let index = 1; index < columnItems.length; index += 1) {
      const previous = columnItems[index - 1];
      const current = columnItems[index];
      const gap = current.box.top - previous.box.bottom;
      if (gap < -2 || gap > Math.max(medianHeight * 1.2, 30)) continue;
      const previousText = String(previous.line.text || "").trim();
      if (/[.!?;:。！？；：]$/.test(previousText)) continue;
      if (previous.box.right - previous.box.left < columnWidth * 0.7) continue;
      // Wrapped prose keeps a substantial number of words on the line; word-list
      // entries are usually two or three tokens.
      if (phraseTokens(previousText).length < 3) continue;
      const first = String(current.line.text || "").trim().charAt(0);
      if (!/[a-z]/.test(first)) continue;
      joinable[index] = true;
    }
    streams.push({ lines: streamLines, joinable });
  }
  for (const item of wide) {
    streams.push({ lines: [item.line], joinable: [false] });
  }
  return streams;
}

function matchPhrasesInStream(stream) {
  const map = PhraseIndex.map;
  if (!map || !map.size || !stream || !stream.lines.length) return [];
  const flat = [];
  stream.lines.forEach((line, lineIndex) => {
    for (const token of phraseTokens(line.text)) flat.push({ token, line: lineIndex });
  });
  const hits = [];
  let index = 0;
  while (index < flat.length) {
    let matched = false;
    const max = Math.min(PhraseIndex.maxWords, flat.length - index);
    for (let length = max; length >= 2; length -= 1) {
      const slice = flat.slice(index, index + length);
      if (slice.length < length) break;
      if (slice[length - 1].line - slice[0].line > 1) break;  // at most two lines
      let allowed = true;
      for (let step = 1; step < length; step += 1) {
        if (slice[step].line !== slice[step - 1].line && !stream.joinable[slice[step].line]) {
          allowed = false;
          break;
        }
      }
      if (!allowed) continue;  // shorter n-grams may still fit inside one line
      const entry = phraseEntryFor(slice.map((item) => item.token));
      if (!entry) continue;
      hits.push({
        word: entry.word,
        translation: entry.translation,
        tag: entry.tag,
        core: entry.core || phraseCoreWord(entry.word),
      });
      index += length;
      matched = true;
      break;
    }
    if (!matched) index += 1;
  }
  const seen = new Set(hits.map((hit) => hit.word.toLowerCase()));
  for (const hit of separablePhraseHits(flat)) {
    if (seen.has(hit.word.toLowerCase())) continue;
    seen.add(hit.word.toLowerCase());
    hits.push(hit);
  }
  return hits;
}

function collectPhraseHits(lines) {
  const rows = [];
  const seen = new Set();
  for (const stream of layoutOcrLines(lines)) {
    for (const hit of matchPhrasesInStream(stream)) {
      const key = hit.word.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      rows.push(hit);
    }
    for (const line of stream.lines) {
      const hit = placeholderPhraseHit(line.text);
      if (!hit) continue;
      const key = hit.word.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      rows.push(hit);
    }
  }
  return rows;
}

function applyPhraseHits(hits) {
  const rows = [];
  const seen = new Set();
  const book = currentBook();
  for (const hit of hits || []) {
    const key = String(hit.word || "").toLowerCase();
    if (!key || seen.has(key)) continue;
    seen.add(key);
    const inBook = bookHasWord(book, hit.word);
    rows.push({
      word: hit.word,
      translation: hit.translation,
      tag: hit.tag,
      core: hit.core || phraseCoreWord(hit.word),
      checked: !inBook,
      status: inBook ? "known" : "new",
    });
  }
  ocrPhrases.length = 0;
  ocrPhrases.push(...rows);
  return rows.length;
}

function resetOcrPhrases() {
  ocrPhrases.length = 0;
  renderOcrPhrases();
}

function renderOcrPhrases() {
  const block = $("#ocrPhraseBlock");
  if (!block) return;
  const list = $("#ocrPhrases");
  const count = $("#ocrPhraseCount");
  block.hidden = !ocrPhrases.length;
  if (!ocrPhrases.length) {
    list.innerHTML = "";
    if (count) count.textContent = "";
    return;
  }
  const pending = ocrPhrases.filter((row) => row.status === "new").length;
  if (count) count.textContent = `${pending} 个待加入`;
  const labels = { new: "新词组", known: "已在词库", added: "已加入" };
  list.innerHTML = ocrPhrases.map((row, index) => {
    const disabled = row.status !== "new";
    const core = row.core || phraseCoreWord(row.word);
    return `<label class="cand ${disabled ? "disabled" : ""}">
      <input type="checkbox" data-phrase-index="${index}"
        ${row.checked && !disabled ? "checked" : ""} ${disabled ? "disabled" : ""}>
      <div class="cand-body">
        <div class="cand-word">${esc(row.word)}${core
          ? `<span class="cand-core">核心 · ${esc(core)}</span>` : ""}</div>
        <div class="cand-tr">${esc(row.translation || "（无释义）")}</div>
      </div>
      <span class="cand-status ${row.status}${row.corrected ? " corrected" : ""}"
        ${row.corrected && row.original ? `title="形近纠正：${escAttr(row.original)}"` : ""}>${labels[row.status] || row.status}</span>
    </label>`;
  }).join("");
}

function addSelectedPhrases() {
  const selected = ocrPhrases.filter((row) => row.checked && row.status === "new");
  if (!selected.length) return toast("先勾选要加入的词组");
  const result = addEntries(selected, "手写识别");
  const added = new Set(result.added.map((word) => word.toLowerCase()));
  ocrPhrases.forEach((row) => {
    if (added.has(row.word.toLowerCase())) {
      row.status = "added";
      row.checked = false;
    }
  });
  renderOcrPhrases();
  toast(`已加入 ${result.added.length} 个词组` +
    (result.skipped.length ? `，${result.skipped.length} 个已存在` : ""));
}

/* ------------------------------------------------ OCR fuzzy match section */
function resetOcrFuzzy() {
  ocrFuzzy.length = 0;
  renderOcrFuzzy();
}

function renderOcrFuzzy() {
  const block = $("#ocrFuzzyBlock");
  if (!block) return;
  const list = $("#ocrFuzzyList");
  const count = $("#ocrFuzzyCount");
  block.hidden = !ocrFuzzy.length;
  if (!ocrFuzzy.length) {
    list.innerHTML = "";
    if (count) count.textContent = "";
    return;
  }
  const labels = { new: "新词", known: "已在词库", added: "已加入", missing: "无匹配" };
  const pending = ocrFuzzy.filter(
    (row) => row.status === "new" || row.status === "missing"
  ).length;
  if (count) count.textContent = `${pending} 个待加入 · 点词切换`;
  const addButton = $("#addOcrFuzzy");
  if (addButton) addButton.disabled = pending === 0;
  list.innerHTML = ocrFuzzy.map((row, index) => {
    const unresolved = !row.candidates.length;
    const disabled = row.status !== "new" && row.status !== "missing";
    const side = unresolved
      ? `<span class="cand-status unresolved">无匹配</span>`
      : `<span class="ocr-fuzzy-original" title="原识别词">原词 ${esc(row.original)}</span>
         <span class="cand-status ${row.status}${row.corrected ? " corrected" : ""}"
        ${row.corrected && row.original ? `title="形近纠正：${escAttr(row.original)}"` : ""}>${labels[row.status] || row.status}</span>`;
    return `<div class="cand ocr-fuzzy-cand ${disabled ? "disabled" : ""}">
      <input type="checkbox" data-fuzzy-check="${index}"
        ${row.checked && !disabled ? "checked" : ""} ${disabled ? "disabled" : ""}>
      <button type="button" class="cand-body ocr-fuzzy-main" data-fuzzy-open="${index}"
        ${unresolved ? "disabled" : ""} aria-label="切换 ${escAttr(row.original)} 的匹配词">
        <div class="cand-word">${esc(row.word)}${row.phonetic ? `<span class="phon">[${esc(row.phonetic)}]</span>` : ""}</div>
        <div class="cand-tr">${esc(row.translation || (unresolved ? "编辑距离 2 以内没有匹配词 · 可仅英文入库" : "词典未收录"))}</div>
      </button>
      <div class="ocr-fuzzy-side">${side}</div>
    </div>`;
  }).join("");
}

function openOcrFuzzySheet(index) {
  const row = ocrFuzzy[index];
  if (!row || !row.candidates.length) return;
  const current = String(row.word || "").toLowerCase();
  pendingSheet = null;
  $("#sheetContent").innerHTML = `
    <div class="sheet-word">
      <h2>选择匹配词</h2>
      <span class="phon">原词 ${esc(row.original)}</span>
    </div>
    <p class="hint" style="margin-top:8px">编辑距离 2 以内的结果，点一个替换当前匹配</p>
    <div class="fuzzy-list">
      ${row.candidates.map((entry, pick) => {
        const active = String(entry.word || "").toLowerCase() === current;
        return `<button class="model-option fuzzy-option ${active ? "active" : ""}"
          data-fuzzy-row="${index}" data-fuzzy-pick="${pick}">
          <span class="fuzzy-option-main">
            <b>${esc(entry.word)}</b>
            <small>${esc(entry.translation || "（无释义）")}</small>
          </span>
          ${active ? '<span class="check">✓</span>' : ""}
        </button>`;
      }).join("")}
    </div>
    <div class="sheet-actions"><button class="btn" id="fuzzySheetClose">取消</button></div>`;
  openSheet();
  $("#fuzzySheetClose").addEventListener("click", closeSheet);
}

function applyOcrFuzzyPick(rowIndex, pickIndex) {
  const row = ocrFuzzy[rowIndex];
  const entry = row && row.candidates[pickIndex];
  if (!entry) return;
  const inBook = bookHasWord(currentBook(), entry.word);
  Object.assign(row, {
    word: entry.word,
    phonetic: entry.phonetic || "",
    translation: entry.translation || "",
    tag: entry.tag || "",
    exchange: entry.exchange || "",
    lemma: entry.lemma || "",
    status: inBook ? "known" : "new",
    checked: !inBook,
  });
  closeSheet();
  renderOcrFuzzy();
  refreshOcrStats();
}

function addSelectedFuzzy() {
  const selected = ocrFuzzy.filter(
    (row) => row.checked && (row.status === "new" || row.status === "missing")
  );
  if (!selected.length) return toast("先勾选要加入的匹配词");
  const result = addEntries(selected, "手写识别");
  const added = new Set(result.added.map((word) => word.toLowerCase()));
  const skipped = new Set(result.skipped.map((word) => word.toLowerCase()));
  [ocrCandidates, ocrFuzzy].forEach((rows) => {
    rows.forEach((row) => {
      const key = String(row.word || "").toLowerCase();
      if (added.has(key)) {
        row.status = "added";
        row.checked = false;
      } else if (skipped.has(key) && row.status === "new") {
        row.status = "known";
        row.checked = false;
      }
    });
  });
  renderCandidates("ocr");
  renderOcrFuzzy();
  refreshOcrStats();
  toast(`已加入 ${result.added.length} 个匹配词` +
    (result.skipped.length ? `，${result.skipped.length} 个已存在` : ""));
}

async function buildCandidates(words, includeMissing) {
  const book = currentBook();
  const rows = [];
  const seen = new Set();
  const resolved = await Dict.resolveMany(words || []);
  for (const item of resolved.order) {
    const entry = resolved.map.get(item.key);
    if (!entry) {
      if (includeMissing && !seen.has(item.key)) {
        seen.add(item.key);
        rows.push({ word: item.word, phonetic: "", translation: "", tag: "", lemma: "", status: "missing", checked: false });
      }
      continue;
    }
    const key = entry.word.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    const inBook = bookHasWord(book, entry.word);
    rows.push({
      word: entry.word,
      phonetic: entry.phonetic,
      translation: entry.translation,
      tag: entry.tag,
      exchange: entry.exchange,
      lemma: entry.lemma,
      status: inBook ? "known" : "new",
      checked: !inBook,
    });
  }
  return rows;
}


/* ------------------------------------------------------- OCR typo recovery */
/* Characters that OCR most often confuses in handwriting (the first rows are
   the pairs requested explicitly).  A hit here wins over the fuzzy BK-tree. */
const OCR_CONFUSIONS = [
  ["cl", "d"], ["d", "cl"],
  ["r", "v"], ["v", "r"],
  ["a", "d"], ["d", "a"],
  ["rn", "m"], ["m", "rn"],
  ["vv", "w"], ["w", "vv"],
  ["i", "l"], ["l", "i"],
  ["u", "v"], ["v", "u"],
  ["c", "e"], ["e", "c"],
  ["0", "o"], ["o", "0"],
  ["1", "l"], ["l", "1"], ["1", "i"], ["i", "1"],
  ["s", "5"], ["5", "s"],
  ["t", "f"], ["f", "t"],
  ["b", "h"], ["h", "b"],
  ["n", "h"], ["h", "n"],
  ["g", "q"], ["q", "g"],
];


/* Returns the dictionary entry for the best one-substitution correction.
   Pairs are tried in table order; within one pair the most common word wins. */
async function simpleOcrCorrection(token) {
  const lower = String(token || "").toLowerCase();
  if (!/^[a-z][a-z'\-]*$/.test(lower)) return null;
  const seen = new Set([lower]);
  for (const [from, to] of OCR_CONFUSIONS) {
    const variants = [];
    const all = lower.split(from).join(to);
    if (all !== lower && !seen.has(all)) { seen.add(all); variants.push(all); }
    let index = lower.indexOf(from);
    while (index !== -1) {
      const variant = lower.slice(0, index) + to + lower.slice(index + from.length);
      if (!seen.has(variant)) { seen.add(variant); variants.push(variant); }
      index = lower.indexOf(from, index + 1);
    }
    const hits = [];
    for (const variant of variants) {
      const entry = await Dict.lookup(variant, { allowLemma: false });
      if (entry) hits.push(entry);
    }
    if (hits.length) {
      hits.sort((a, b) => rankOf({ r: a.rank }) - rankOf({ r: b.rank }) || a.word.localeCompare(b.word));
      return hits[0];
    }
  }
  return null;
}

function ocrRow(entry, extra = {}) {
  const inBook = bookHasWord(currentBook(), entry.word);
  return {
    word: entry.word,
    phonetic: entry.phonetic || "",
    translation: entry.translation || "",
    tag: entry.tag || "",
    exchange: entry.exchange || "",
    lemma: entry.lemma || "",
    status: inBook ? "known" : "new",
    checked: !inBook,
    ...extra,
  };
}

/* OCR often returns neighbouring words without a space ("liveperformance",
   "sustainabledevelopment").  Those tokens are not dictionary entries, so the
   parts would be dropped.  Split them with a small DP over head words. */
const SPLIT_SHORT_WORDS = new Set([
  "to", "be", "in", "on", "at", "by", "of", "up", "out", "off", "for", "and",
  "or", "as", "is", "it", "sth", "sb", "per", "not", "but", "nor", "so", "no",
]);

async function dictHeadEntry(word) {
  const lower = String(word || "").toLowerCase();
  if (!/^[a-z]+$/.test(lower)) return null;
  const bucket = await Dict.loadLetter(lower[0]);
  return bucket.map.get(lower) || null;
}

async function splitCompoundWord(raw) {
  const text = String(raw || "").toLowerCase();
  if (!/^[a-z]{6,}$/.test(text)) return null;
  const size = text.length;
  const best = new Array(size + 1).fill(null);
  best[0] = { cost: 0, parts: [] };
  for (let end = 1; end <= size; end += 1) {
    for (let start = Math.max(0, end - 18); start < end; start += 1) {
      const state = best[start];
      if (!state) continue;
      const piece = text.slice(start, end);
      let cost;
      if (piece.length === 1) {
        cost = 4;                       // OCR noise: merelyfonly
      } else if (SPLIT_SHORT_WORDS.has(piece)) {
        cost = 1.4 + Math.max(0, 3 - piece.length) * 0.3;
      } else if (piece.length < 4) {
        continue;
      } else {
        const entry = await dictHeadEntry(piece);
        const rank = entry ? Number(entry.r) || 0 : 0;
        if (!rank) continue;            // rare/unknown head word: unsafe split
        cost = 1 + Math.max(0, 5 - piece.length) * 0.4 + Math.min(1.2, rank / 40000);
      }
      if (state.parts.length + 1 > 3) continue;
      const total = state.cost + cost;
      if (!best[end] || total < best[end].cost) {
        best[end] = { cost: total, parts: [...state.parts, piece] };
      }
    }
  }
  const final = best[size];
  if (!final) return null;
  const parts = final.parts.filter((part) => part.length > 1);
  if (parts.length < 2) return null;
  if (!parts.some((part) => part.length >= 4)) return null;
  return parts;
}

/* Resolve OCR words: dictionary first, then visual substitutions, then the
   fuzzy BK-tree.  Simple corrections stay in the main result list (yellow
   "新词" tag); fuzzy corrections get their own list below it. */
async function resolveOcrWords(words) {
  const rows = [];
  const fuzzyRows = [];
  const seenWords = new Set();
  const resolved = await Dict.resolveMany(words || []);
  const missing = [];
  for (const item of resolved.order) {
    const entry = resolved.map.get(item.key);
    if (entry) {
      const key = entry.word.toLowerCase();
      if (seenWords.has(key)) continue;
      seenWords.add(key);
      rows.push(ocrRow(entry));
      continue;
    }
    const parts = await splitCompoundWord(item.word);
    if (parts) {
      for (const part of parts) {
        // Function words produced by the split ("prior to" -> to) are noise in
        // a wordbook, so only keep content words.
        if (STOPWORDS.has(part)) continue;
        const partEntry = await Dict.lookup(part);
        if (!partEntry) continue;
        const partKey = partEntry.word.toLowerCase();
        if (seenWords.has(partKey)) continue;
        seenWords.add(partKey);
        rows.push(ocrRow(partEntry, { splitFrom: item.word }));
      }
      continue;
    }
    const fix = await simpleOcrCorrection(item.word);
    if (fix) {
      const key = fix.word.toLowerCase();
      if (!seenWords.has(key)) {
        seenWords.add(key);
        rows.push(ocrRow(fix, { corrected: true, original: item.word }));
      }
      continue;
    }
    missing.push(item.word);
  }

  if (missing.length) {
    const fuzzyReady = await Fuzzy.ensure();
    for (const original of missing) {
      const matches = fuzzyReady ? await Fuzzy.matches(original, 120, { radius: 2 }) : [];
      if (!matches.length) {
        fuzzyRows.push({
          original,
          word: original,
          phonetic: "",
          translation: "",
          tag: "",
          exchange: "",
          lemma: "",
          status: "missing",
          checked: false,
          candidates: [],
          distances: [],
        });
        continue;
      }
      const best = matches[0];
      fuzzyRows.push(ocrRow(best.entry, {
        original,
        candidates: matches.map((item) => item.entry),
        distances: matches.map((item) => item.distance),
      }));
    }
  }
  return { rows, fuzzyRows };
}

/* ------------------------------------------------------------ AI translate */
function resolveChatUrl(provider, model) {
  const base = String(provider.chat || "").replace(/\/+$/, "");
  if (!base) return "";
  const modelBase = provider.bases && provider.bases[model];
  const chosen = (modelBase || base).replace(/\/+$/, "");
  return chosen.endsWith("/chat/completions") ? chosen : chosen + "/chat/completions";
}

function resolveModelsUrl(provider) {
  const explicit = String(provider.models || "").trim();
  if (explicit) {
    // Older builds saved /v1/models for DeepSeek; the documented endpoint is /models.
    if (/^https?:\/\/api\.deepseek\.com\/v1\/models\/?$/i.test(explicit)) {
      return "https://api.deepseek.com/models";
    }
    return explicit;
  }
  const base = String(provider.chat || "").replace(/\/+$/, "").replace(/\/chat\/completions$/, "");
  if (/^https?:\/\/api\.deepseek\.com(\/|$)/i.test(base)) return "https://api.deepseek.com/models";
  return base ? base + "/models" : "";
}

function aiErrorText(error) {
  let text = String((error && error.message) || error || "未知错误");
  text = text.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim();
  return text.length > 180 ? text.slice(0, 180) + "…" : text;
}

function aiHeaders(provider) {
  const headers = { "Content-Type": "application/json", Accept: "application/json" };
  if (provider.key) headers.Authorization = "Bearer " + provider.key;
  if (String(provider.chat || "").includes("opencode.ai")) {
    headers["x-opencode-session"] = state.settings.sessionId || "mobile";
  }
  return headers;
}

function updateTranslateCount() {
  const text = $("#translateInput").value.trim();
  const count = translateDirection === "zh2en"
    ? text.replace(/\s+/g, "").length
    : text.split(/\s+/).filter(Boolean).length;
  $("#translateCount").textContent = `${count} ${translateDirection === "zh2en" ? "字" : "词"}`;
}

function resetTranslateResult() {
  translateUi.requestId += 1;
  translateCandidates.length = 0;
  const output = $("#translateOutput");
  if (output) output.innerHTML = "";
  const wordCount = $("#wordCount");
  if (wordCount) wordCount.textContent = "";
  setBusy($("#translateBtn"), false);
  renderCandidates("translate");
}

function setTranslateDirection(direction, save) {
  const previous = translateDirection;
  translateDirection = direction === "zh2en" ? "zh2en" : "en2zh";
  state.settings.translateDirection = translateDirection;
  if (save !== false) persist();
  $$("#directionChips .chip").forEach((chip) => {
    chip.classList.toggle("active", chip.dataset.direction === translateDirection);
  });
  const zh2en = translateDirection === "zh2en";
  $("#translateInput").placeholder = zh2en ? "粘贴中文句子或段落…" : "粘贴英文句子或段落…";
  const button = $("#translateBtn");
  button.textContent = zh2en ? "译成英文" : "译成中文";
  // Keep setBusy(false) from restoring a stale label after a direction change.
  button.dataset.label = button.textContent;
  $("#outputDirection").textContent = zh2en ? "中 → 英" : "英 → 中";
  $("#candidateTitle").textContent = zh2en ? "译文生词" : "句中生词";
  updateTranslateCount();
  if (previous !== translateDirection) {
    // A direction change invalidates the previous translation and its words.
    resetTranslateResult();
    if (translateUi.mode === "result" || translateUi.mode === "loading") setTranslateIdle();
  }
}

/* The translate tab mirrors the lookup page: a centered composer while idle,
   then a compact dock with a loading area and result cards once a translation
   starts. Tapping the docked input returns to the centered composer. */
const translateUi = { mode: "idle", hideTimer: 0, moveAnim: null, requestId: 0 };

function translateHeroEl() {
  return $("#translateHero");
}

function translateContentEl() {
  return $("#translateContent");
}

function moveTranslateHero(delta) {
  const hero = translateHeroEl();
  if (!hero || !delta) return;
  if (translateUi.moveAnim) {
    translateUi.moveAnim.cancel();
    translateUi.moveAnim = null;
  }
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const anim = hero.animate(
    [{ transform: `translate3d(0, ${delta}px, 0)` }, { transform: "translate3d(0, 0, 0)" }],
    { duration: 380, easing: "cubic-bezier(0.22, 0.8, 0.2, 1)" }
  );
  translateUi.moveAnim = anim;
  anim.addEventListener("finish", () => {
    if (translateUi.moveAnim === anim) translateUi.moveAnim = null;
  });
}

function dockTranslate() {
  const tab = $("#tab-translate");
  if (tab.dataset.translate === "active") return;
  const hero = translateHeroEl();
  const focused = document.activeElement;
  if (focused && focused !== document.body && hero && hero.contains(focused)) {
    focused.blur();
  }
  const main = $("#main");
  if (currentTab === "translate") main.scrollTop = 0;
  const before = hero.getBoundingClientRect().top;
  tab.dataset.translate = "active";
  const after = hero.getBoundingClientRect().top;
  moveTranslateHero(before - after);
}

function undockTranslate() {
  const tab = $("#tab-translate");
  if (tab.dataset.translate !== "active") return;
  const main = $("#main");
  if (currentTab === "translate") main.scrollTop = 0;
  const hero = translateHeroEl();
  const before = hero.getBoundingClientRect().top;
  tab.dataset.translate = "idle";
  const after = hero.getBoundingClientRect().top;
  if (currentTab === "translate") moveTranslateHero(before - after);
}

function revealTranslateContent() {
  const content = translateContentEl();
  clearTimeout(translateUi.hideTimer);
  content.classList.add("is-open");
  content.classList.remove("is-leaving");
  // Flush the display change so the fade-in transition runs.
  void content.offsetWidth;
  content.classList.add("is-shown");
}

function showTranslateLoading() {
  translateUi.mode = "loading";
  dockTranslate();
  $("#translateInput").scrollTop = 0;
  const content = translateContentEl();
  content.classList.remove("is-result");
  content.classList.add("is-loading");
  revealTranslateContent();
}

function showTranslateResult(hasError) {
  translateUi.mode = "result";
  dockTranslate();
  const content = translateContentEl();
  content.classList.remove("is-loading");
  content.classList.add("is-result");
  revealTranslateContent();
  $("#translateResult").classList.toggle("is-error", !!hasError);
  $("#copyTranslation").disabled = !!hasError;
}

function hideTranslateContent(done) {
  const content = translateContentEl();
  if (!content.classList.contains("is-open")) {
    if (done) done();
    return;
  }
  clearTimeout(translateUi.hideTimer);
  content.classList.remove("is-shown");
  content.classList.add("is-leaving");
  translateUi.hideTimer = setTimeout(() => {
    content.classList.remove("is-open", "is-leaving", "is-loading", "is-result");
    if (done) done();
  }, 200);
}

function setTranslateIdle(options = {}) {
  const focus = options.focus === true;
  if (translateUi.mode === "idle" || translateUi.mode === "leaving") {
    if (focus && document.activeElement !== $("#translateInput")) {
      $("#translateInput").focus({ preventScroll: true });
    }
    return;
  }
  if (translateUi.mode === "loading") {
    // Ignore the in-flight response and re-arm the translate button.
    translateUi.requestId += 1;
    setBusy($("#translateBtn"), false);
  }
  translateUi.mode = "leaving";
  hideTranslateContent(() => {
    translateUi.mode = "idle";
    undockTranslate();
    $("#translateInput").scrollTop = 0;
  });
  if (focus && document.activeElement !== $("#translateInput")) {
    $("#translateInput").focus({ preventScroll: true });
  }
}

async function translateSentence() {
  const provider = activeProvider();
  const model = String(provider.model || "").trim();
  const text = $("#translateInput").value.trim();
  const direction = translateDirection;
  if (!model) {
    toast("先选择翻译模型");
    openAiSheet();
    return;
  }
  if (!text) return toast(direction === "zh2en" ? "先输入要翻译的中文" : "先输入要翻译的英文");
  const localEndpoint = /^https?:\/\/(127\.0\.0\.1|localhost)([:/]|$)/i.test(String(provider.chat || ""));
  if (!provider.key && !localEndpoint) {
    toast("请先在设置里填写 API Key");
    switchTab("settings");
    return;
  }
  if (!provider.chat) {
    toast("请先在设置里填写 Chat 地址");
    switchTab("settings");
    return;
  }
  const requestId = ++translateUi.requestId;
  const button = $("#translateBtn");
  const output = $("#translateOutput");
  $("#translateInput").blur();
  setBusy(button, true, "翻译中…");
  showTranslateLoading();
  try {
    provider.model = model;
    persist();
    const payload = {
      model,
      messages: [
        { role: "system", content: direction === "zh2en" ? SYSTEM_PROMPT_ZH2EN : SYSTEM_PROMPT_EN2ZH },
        { role: "user", content: text },
      ],
      temperature: 0.2,
      stream: false,
    };
    const response = await httpRequest("POST", resolveChatUrl(provider, model), aiHeaders(provider), JSON.stringify(payload));
    if (requestId !== translateUi.requestId) return;
    if (response.status >= 400) {
      let detail = response.body.slice(0, 240);
      try {
        const parsed = JSON.parse(response.body);
        detail = (parsed.error && (parsed.error.message || parsed.error.type)) || parsed.message || detail;
      } catch (error) { /* keep raw text */ }
      throw new Error(`HTTP ${response.status}：${detail}`);
    }
    const data = JSON.parse(response.body);
    const choice = data.choices && data.choices[0];
    const content = choice && choice.message && choice.message.content;
    if (!content) throw new Error("模型返回了空内容");
    output.innerHTML = renderMarkdown(stripTranslationLabel(content));
    const candidateText = direction === "zh2en" ? content : text;
    const words = extractWords(candidateText, state.settings.filterStopwords);
    const rows = await buildCandidates(words, false);
    if (requestId !== translateUi.requestId) return;
    translateCandidates.length = 0;
    translateCandidates.push(...rows);
    renderCandidates("translate");
    $("#wordCount").textContent = `${rows.length} 个可查词，${rows.filter((row) => row.status === "new").length} 个待加入`;
    showTranslateResult(false);
  } catch (error) {
    if (requestId !== translateUi.requestId) return;
    console.error(error);
    output.innerHTML = `<div style="color:var(--red);font-weight:600">翻译失败</div>
      <div class="hint" style="margin-top:6px">${esc(error.message || error)}</div>
      <div class="hint" style="margin-top:8px">检查设置里的地址、API Key 与模型名；OpenCode Go 需要 x-opencode-session 头（已自动添加）。</div>`;
    translateCandidates.length = 0;
    renderCandidates("translate");
    $("#wordCount").textContent = "";
    showTranslateResult(true);
  } finally {
    if (requestId === translateUi.requestId) setBusy(button, false);
  }
}

function stripTranslationLabel(markdown) {
  const text = String(markdown || "");
  let cleaned = text.replace(
    /^\s*(?:#{1,3}\s*)?(?:\*\*|__)?\s*(?:译文|翻译结果)\s*[:：]?\s*(?:\*\*|__)?\s*/,
    ""
  );
  cleaned = cleaned.replace(/^\s*[:：]\s*/, "");
  return cleaned.trim() ? cleaned : text;
}

function renderMarkdown(markdown) {
  let html = esc(markdown);
  html = html.replace(/`([^`\n]+)`/g, "<code>$1</code>");
  html = html.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/^#{1,3}\s*(.+)$/gm, "<h3>$1</h3>");
  html = html.replace(/(?:^|\n)((?:[-*]\s+.*(?:\n|$))+)/g, (match, block) => {
    const items = block.trim().split("\n")
      .map((line) => `<li>${line.replace(/^[-*]\s+/, "")}</li>`).join("");
    return `<ul>${items}</ul>`;
  });
  const blocks = html.split(/\n{2,}/);
  return blocks.map((block) => {
    const trimmed = block.trim();
    if (!trimmed) return "";
    if (/^<(h3|ul|blockquote)/.test(trimmed)) return trimmed;
    return `<p>${trimmed.replace(/\n/g, "<br>")}</p>`;
  }).join("");
}

/* --------------------------------------------------------------- candidates */
function renderCandidates(kind) {
  const container = kind === "translate" ? $("#translateCandidates") : $("#ocrCandidates");
  const rows = kind === "translate" ? translateCandidates : ocrCandidates;
  const actions = kind === "translate" ? $("#translateActions") : null;
  if (kind === "translate") container.classList.toggle("is-empty", !rows.length);
  if (!rows.length) {
    if (actions) actions.style.display = "none";
    const emptyText = kind === "ocr"
      ? (ocrFuzzy.length ? "没有直接匹配的词，见下方模糊匹配" : "识别结果会显示在这里")
      : "这次没有提取到生词";
    container.innerHTML = `<div class="empty-block">${emptyText}</div>`;
    return;
  }
  if (actions) actions.style.display = "";
  const labels = { new: "新词", known: "已在词库", missing: "未收录", added: "已加入" };
  container.innerHTML = rows.map((row, index) => {
    const disabled = row.status !== "new" && row.status !== "missing";
    return `<label class="cand ${disabled ? "disabled" : ""}">
      <input type="checkbox" data-cand-kind="${kind}" data-cand-index="${index}"
        ${row.checked && !disabled ? "checked" : ""} ${disabled ? "disabled" : ""}>
      <div class="cand-body">
        <div class="cand-word">${esc(row.word)}${row.phonetic ? `<span class="phon">[${esc(row.phonetic)}]</span>` : ""}</div>
        <div class="cand-tr">${esc(row.translation || (row.status === "missing" ? "词典未收录 · 可仅英文入库" : ""))}</div>
      </div>
      <span class="cand-status ${row.status}${row.corrected ? " corrected" : ""}"
        ${row.corrected && row.original ? `title="形近纠正：${escAttr(row.original)}"` : ""}>${labels[row.status] || row.status}</span>
    </label>`;
  }).join("");
}

function addSelectedCandidates(kind) {
  const rows = kind === "translate" ? translateCandidates : ocrCandidates;
  const selected = rows.filter(
    (row) => row.checked && (row.status === "new" || row.status === "missing")
  );
  if (!selected.length) return toast("先勾选要加入的单词");
  const result = addEntries(selected, kind === "translate" ? "AI 翻译" : "手写识别");
  const addedWords = new Set(result.added.map((word) => word.toLowerCase()));
  const selectedWords = new Set(selected.map((row) => String(row.word || "").toLowerCase()));
  rows.forEach((row) => {
    const key = String(row.word || "").toLowerCase();
    if (addedWords.has(key)) {
      row.status = "added";
      row.checked = false;
    } else if (selectedWords.has(key) && row.status === "new") {
      // Selected but skipped by addEntries: it was already in the book.
      row.status = "known";
      row.checked = false;
    }
  });
  if (kind === "ocr") {
    // A word can appear in both lists (a direct hit and a fuzzy match); keep
    // the two sections in sync after adding.
    ocrFuzzy.forEach((row) => {
      const key = String(row.word || "").toLowerCase();
      if (addedWords.has(key)) {
        row.status = "added";
        row.checked = false;
      } else if (selectedWords.has(key) && row.status === "new") {
        row.status = "known";
        row.checked = false;
      }
    });
    renderOcrFuzzy();
  }
  renderCandidates(kind);
  if (kind === "ocr") refreshOcrStats();
  toast(`已加入 ${result.added.length} 个单词` +
    (result.skipped.length ? `，${result.skipped.length} 个已存在` : ""));
}

/* ---------------------------------------------------------------- word list */
const POS_MARKERS = /^(n|v|vt|vi|a|adj|ad|adv|prep|conj|pron|num|art|int|aux|abbr|pl|suff|pref)\.\s*/i;

function standardForm(entry) {
  const word = String((entry && entry.word) || "").trim();
  const lemma = String((entry && entry.lemma) || "").trim();
  return lemma || word;
}

function partOfSpeech(translation) {
  const tags = [];
  for (const line of String(translation || "").split(/\n+/)) {
    const match = POS_MARKERS.exec(line.trim());
    if (!match) continue;
    const tag = match[1].toLowerCase() + ".";
    if (!tags.includes(tag)) tags.push(tag);
  }
  return tags.join("/");
}

function shortGloss(translation, limit) {
  const size = limit || 30;
  for (const line of String(translation || "").split(/\n+/)) {
    const text = line.trim()
      .replace(POS_MARKERS, "")
      .replace(/[\[【][^\]】]*[\]】]/g, "")
      .trim();
    if (!text) continue;
    const senses = text.split(/[,，;；]/).map((item) => item.trim()).filter(Boolean);
    let gloss = senses.slice(0, 3).join("，");
    if (gloss.length > size) gloss = gloss.slice(0, size) + "…";
    return gloss;
  }
  return "";
}

/* Recognized words / book entries -> one row per standard (base) form.
   Inflected entries are re-looked-up so the gloss comes from the base word
   ("studies" shows study's senses instead of "study 的复数"). */
async function collectStandardRows(sourceRows) {
  const seen = new Set();
  const rows = [];
  for (const source of sourceRows) {
    const raw = String(source.word || "").trim();
    if (!raw) continue;
    let entry = null;
    try {
      entry = await Dict.lookup(raw);
    } catch (error) {
      console.warn("lookup failed", raw, error);
    }
    let base = entry || { word: raw, translation: source.translation || "" };
    if (entry && entry.lemma && entry.lemma.toLowerCase() !== entry.word.toLowerCase()) {
      try {
        const lemmaEntry = await Dict.lookup(entry.lemma);
        if (lemmaEntry) base = lemmaEntry;
      } catch (error) {
        console.warn("lemma lookup failed", entry.lemma, error);
      }
    }
    const word = standardForm(base);
    if (!word) continue;
    const key = word.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    rows.push({
      word,
      pos: partOfSpeech(base.translation),
      translation: shortGloss(base.translation),
    });
  }
  return rows;
}

function shuffleCopy(rows) {
  const copy = rows.slice();
  for (let index = copy.length - 1; index > 0; index -= 1) {
    const swap = Math.floor(Math.random() * (index + 1));
    [copy[index], copy[swap]] = [copy[swap], copy[index]];
  }
  return copy;
}

function composeWordList(rows, options) {
  const ordered = options.shuffle ? shuffleCopy(rows) : rows;
  return ordered.map((row) => {
    let line = row.word;
    if (options.pos && row.pos) line += "  " + row.pos;
    if (options.translation && row.translation) line += "  " + row.translation;
    return line;
  }).join("\n");
}

function fileStamp() {
  const date = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}` +
    `-${pad(date.getHours())}${pad(date.getMinutes())}`;
}

/* ------------------------------------------------------- docx / xlsx export */
const DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let index = 0; index < 256; index += 1) {
    let value = index;
    for (let bit = 0; bit < 8; bit += 1) {
      value = value & 1 ? 0xEDB88320 ^ (value >>> 1) : value >>> 1;
    }
    table[index] = value >>> 0;
  }
  return table;
})();

function crc32(bytes) {
  let crc = 0xFFFFFFFF;
  for (let index = 0; index < bytes.length; index += 1) {
    crc = CRC_TABLE[(crc ^ bytes[index]) & 0xFF] ^ (crc >>> 8);
  }
  return (crc ^ 0xFFFFFFFF) >>> 0;
}

/* Minimal store-only ZIP writer: enough for .docx / .xlsx packages. */
function zipStore(files) {
  const encoder = new TextEncoder();
  const date = new Date();
  const dosTime = ((date.getHours() << 11) | (date.getMinutes() << 5) | (date.getSeconds() >> 1)) & 0xFFFF;
  const dosDate = (((date.getFullYear() - 1980) << 9) | ((date.getMonth() + 1) << 5) | date.getDate()) & 0xFFFF;
  const parts = [];
  const central = [];
  let offset = 0;
  for (const file of files) {
    const nameBytes = encoder.encode(file.name);
    const data = file.data;
    const crc = crc32(data);
    const local = new Uint8Array(30 + nameBytes.length);
    const localView = new DataView(local.buffer);
    localView.setUint32(0, 0x04034b50, true);
    localView.setUint16(4, 20, true);
    localView.setUint16(6, 0x0800, true);
    localView.setUint16(8, 0, true);
    localView.setUint16(10, dosTime, true);
    localView.setUint16(12, dosDate, true);
    localView.setUint32(14, crc, true);
    localView.setUint32(18, data.length, true);
    localView.setUint32(22, data.length, true);
    localView.setUint16(26, nameBytes.length, true);
    localView.setUint16(28, 0, true);
    local.set(nameBytes, 30);
    parts.push(local, data);

    const entry = new Uint8Array(46 + nameBytes.length);
    const entryView = new DataView(entry.buffer);
    entryView.setUint32(0, 0x02014b50, true);
    entryView.setUint16(4, 20, true);
    entryView.setUint16(6, 20, true);
    entryView.setUint16(8, 0x0800, true);
    entryView.setUint16(10, 0, true);
    entryView.setUint16(12, dosTime, true);
    entryView.setUint16(14, dosDate, true);
    entryView.setUint32(16, crc, true);
    entryView.setUint32(20, data.length, true);
    entryView.setUint32(24, data.length, true);
    entryView.setUint16(28, nameBytes.length, true);
    entryView.setUint32(42, offset, true);
    entry.set(nameBytes, 46);
    central.push(entry);

    offset += local.length + data.length;
  }
  const centralSize = central.reduce((sum, entry) => sum + entry.length, 0);
  const end = new Uint8Array(22);
  const endView = new DataView(end.buffer);
  endView.setUint32(0, 0x06054b50, true);
  endView.setUint16(8, files.length, true);
  endView.setUint16(10, files.length, true);
  endView.setUint32(12, centralSize, true);
  endView.setUint32(16, offset, true);

  const output = new Uint8Array(offset + centralSize + end.length);
  let cursor = 0;
  for (const part of parts) {
    output.set(part, cursor);
    cursor += part.length;
  }
  for (const entry of central) {
    output.set(entry, cursor);
    cursor += entry.length;
  }
  output.set(end, cursor);
  return output;
}

function bytesToBase64(bytes) {
  let binary = "";
  const chunk = 0x8000;
  for (let index = 0; index < bytes.length; index += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(index, index + chunk));
  }
  return btoa(binary);
}

function xmlEsc(text) {
  return String(text == null ? "" : text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;")
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, "");
}

function wordListColumns(options) {
  const columns = [{ key: "word", label: "单词", width: 24 }];
  if (options.pos) columns.push({ key: "pos", label: "词性", width: 12 });
  if (options.translation) columns.push({ key: "translation", label: "释义", width: 46 });
  return columns;
}

function docxRun(text, style) {
  const options = style || {};
  const props = ['<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" ' +
    'w:eastAsia="宋体" w:cs="Times New Roman"/>'];
  if (options.bold) props.push("<w:b/>");
  if (options.size) props.push(`<w:sz w:val="${options.size}"/><w:szCs w:val="${options.size}"/>`);
  if (options.color) props.push(`<w:color w:val="${options.color}"/>`);
  return `<w:r><w:rPr>${props.join("")}</w:rPr>` +
    `<w:t xml:space="preserve">${xmlEsc(text)}</w:t></w:r>`;
}

function docxTab() {
  return "<w:r><w:tab/></w:r>";
}

function docxParagraph(text, style) {
  const options = style || {};
  const spacing = (options.line || options.after)
    ? `<w:spacing w:before="0" w:after="${options.after || 0}" ` +
      `w:line="${options.line || 240}" w:lineRule="auto"/>`
    : "";
  const align = options.align ? `<w:jc w:val="${options.align}"/>` : "";
  const ppr = spacing || align ? `<w:pPr>${spacing}${align}</w:pPr>` : "";
  return `<w:p>${ppr}${docxRun(text, options)}</w:p>`;
}

/* A printable dictation row: no table, large type and double line spacing.
   The number / word / part of speech / gloss are separate runs so the DOCX
   importer can take the first English run as the word. */
function docxLine(runs, tabs) {
  const tabXml = tabs.length
    ? `<w:tabs>${tabs.map((position) => `<w:tab w:val="left" w:pos="${position}"/>`).join("")}</w:tabs>`
    : "";
  return `<w:p><w:pPr>${tabXml}` +
    '<w:spacing w:before="0" w:after="120" w:line="480" w:lineRule="auto"/>' +
    '<w:ind w:left="510" w:hanging="510"/></w:pPr>' +
    runs.join("") + "</w:p>";
}

function buildDocx(rows, options, title) {
  const body = docxParagraph(title, {
    bold: true, size: 44, color: "111827", align: "center", line: 240, after: 120,
  }) + docxParagraph(`${rows.length} 个单词 · ${now()}`, {
    size: 21, color: "6B7280", align: "center", line: 240, after: 240,
  }) + rows.map((row, index) => {
    const posColumn = Boolean(options.pos);
    const hasPos = Boolean(posColumn && row.pos);
    const tabs = [510];
    const runs = [
      docxRun(`${index + 1}.`, { size: 24, color: "9AA4B2" }),
      docxTab(),
      docxRun(row.word || "", { bold: true, size: 32 }),
    ];
    if (hasPos) {
      tabs.push(4252);
      runs.push(docxTab(), docxRun(row.pos, { size: 24, color: "6B7280" }));
    }
    if (options.translation && row.translation) {
      tabs.push(posColumn ? 5102 : 4252);
      runs.push(docxTab(), docxRun(row.translation, { size: 28, color: "374151" }));
    }
    return docxLine(runs, tabs);
  }).join("");
  const documentXml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' +
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' +
    `<w:body>${body}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>` +
    '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"/></w:sectPr></w:body></w:document>';
  const contentTypes = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' +
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
    '<Default Extension="xml" ContentType="application/xml"/>' +
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>' +
    '</Types>';
  const rels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' +
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>' +
    '</Relationships>';
  const encoder = new TextEncoder();
  return zipStore([
    { name: "[Content_Types].xml", data: encoder.encode(contentTypes) },
    { name: "_rels/.rels", data: encoder.encode(rels) },
    { name: "word/document.xml", data: encoder.encode(documentXml) },
  ]);
}

function excelColumn(index) {
  let value = index + 1;
  let letters = "";
  while (value > 0) {
    const remainder = (value - 1) % 26;
    letters = String.fromCharCode(65 + remainder) + letters;
    value = Math.floor((value - 1) / 26);
  }
  return letters;
}

function buildXlsx(rows, options, sheetName) {
  const columns = wordListColumns(options);
  const colsXml = columns.map((column, index) =>
    `<col min="${index + 1}" max="${index + 1}" width="${column.width}" customWidth="1"/>`).join("");
  const cellXml = (text, ref) =>
    `<c r="${ref}" t="inlineStr"><is><t xml:space="preserve">${xmlEsc(text)}</t></is></c>`;
  const rowXml = (values, rowNumber) =>
    `<row r="${rowNumber}">${values.map((value, index) => cellXml(value, excelColumn(index) + rowNumber)).join("")}</row>`;
  const header = rowXml(columns.map((column) => column.label), 1);
  const body = rows.map((row, index) =>
    rowXml(columns.map((column) => row[column.key] || ""), index + 2)).join("");
  const sheetXml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' +
    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' +
    `<cols>${colsXml}</cols><sheetData>${header}${body}</sheetData></worksheet>`;
  const workbookXml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' +
    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" ' +
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">' +
    `<sheets><sheet name="${xmlEsc(sheetName || "词表")}" sheetId="1" r:id="rId1"/></sheets></workbook>`;
  const workbookRels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' +
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>' +
    '</Relationships>';
  const contentTypes = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' +
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
    '<Default Extension="xml" ContentType="application/xml"/>' +
    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>' +
    '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' +
    '</Types>';
  const rootRels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' +
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>' +
    '</Relationships>';
  const encoder = new TextEncoder();
  return zipStore([
    { name: "[Content_Types].xml", data: encoder.encode(contentTypes) },
    { name: "_rels/.rels", data: encoder.encode(rootRels) },
    { name: "xl/workbook.xml", data: encoder.encode(workbookXml) },
    { name: "xl/_rels/workbook.xml.rels", data: encoder.encode(workbookRels) },
    { name: "xl/worksheets/sheet1.xml", data: encoder.encode(sheetXml) },
  ]);
}

function openExportSheet(kind, rows, options, text) {
  const book = currentBook();
  const isOcr = kind === "ocr";
  const safeName = (value) => String(value || "词表").replace(/[\\/:*?"<>|]/g, "_");
  const base = isOcr ? `识别词表-${fileStamp()}` : `${safeName(book && book.name)}-词表`;
  const title = isOcr ? "识别词表" : (book ? book.name : "词表");
  pendingSheet = null;
  $("#sheetContent").innerHTML = `
    <h2>导出词表</h2>
    <p class="hint" style="margin-top:8px">${rows.length} 个单词 · ${options.shuffle ? "已打乱顺序" : "按原顺序"}，选择文件格式</p>
    <div class="export-options">
      <button class="export-option" data-export-format="docx">
        <b>Word 文档</b><span>.docx · 大字排版，适合打印默写或继续编辑</span>
      </button>
      <button class="export-option" data-export-format="xlsx">
        <b>Excel 表格</b><span>.xlsx · 单词 / 词性 / 释义 分列</span>
      </button>
      <button class="export-option" data-export-format="txt">
        <b>纯文本</b><span>.txt · 每行一个单词，适合导入其他工具</span>
      </button>
    </div>
    <div class="row" style="margin-top:14px">
      <button class="btn grow" id="exportBack">返回导出</button>
    </div>
    <div class="hint" id="exportStatus" style="margin-top:8px"></div>`;
  openSheet();

  $$("#sheetContent [data-export-format]").forEach((button) => {
    button.addEventListener("click", async () => {
      const format = button.dataset.exportFormat;
      const status = $("#exportStatus");
      button.disabled = true;
      status.textContent = "正在生成文件…";
      try {
        let result;
        if (format === "docx") {
          result = await exportFile(base + ".docx", DOCX_MIME, bytesToBase64(buildDocx(rows, options, title)), true);
        } else if (format === "xlsx") {
          result = await exportFile(base + ".xlsx", XLSX_MIME, bytesToBase64(buildXlsx(rows, options, "词表")), true);
        } else {
          result = await exportFile(base + ".txt", "text/plain", text + "\n");
        }
        if (result.ok) {
          status.textContent = `已导出 ${result.name || ""}`;
          toast(`已导出「${result.name || format}」`);
        } else if (result.error && !String(result.error).includes("取消")) {
          status.textContent = "导出失败：" + result.error;
          toast("导出失败：" + result.error);
        } else {
          status.textContent = "";
        }
      } catch (error) {
        console.error(error);
        status.textContent = "导出失败：" + (error.message || error);
        toast("导出失败");
      } finally {
        button.disabled = false;
      }
    });
  });
  $("#exportBack").addEventListener("click", () => openWordListSheet(kind, options));
}

function ocrWordListRows() {
  return ocrCandidates.concat(ocrFuzzy.filter((row) => row.candidates.length));
}

async function buildWordList(kind, options) {
  const book = currentBook();
  const source = kind === "ocr"
    ? ocrWordListRows()
    : book.entries.filter((entry) => options.includeMastered || !entry.mastered);
  const rows = await collectStandardRows(source);
  return { rows, text: composeWordList(rows, options) };
}

function readWordListOptions() {
  const mastered = $("#wlMastered");
  return {
    pos: $("#wlPos").checked,
    translation: $("#wlTrans").checked,
    shuffle: $("#wlShuffle").checked,
    includeMastered: mastered ? mastered.checked : true,
  };
}

function openWordListSheet(kind, initialOptions) {
  const isOcr = kind === "ocr";
  const book = currentBook();
  const ocrTotal = isOcr ? ocrWordListRows().length : 0;
  if (isOcr && !ocrTotal) return toast("先识别一些单词");
  if (!isOcr && !book) return toast("还没有单词库");
  const total = isOcr ? ocrTotal : book.entries.length;
  if (!total) return toast(isOcr ? "识别结果还是空的" : "当前词库还是空的");
  const prefs = Object.assign(
    { pos: false, translation: false, shuffle: false, includeMastered: true },
    initialOptions || {}
  );

  pendingSheet = null;
  $("#sheetContent").innerHTML = `
    <h2>${isOcr ? "识别词表" : "导出"}</h2>
    <p class="hint" style="margin-top:8px">
      ${isOcr ? `把识别结果（${total} 个单词）` : `导出「${esc(book.name)}」（${total} 个单词）`}
      ${isOcr ? "为标准词形（原形），重复词形会自动合并" :
        "为词库备份或词表；生成的词表可以直接用「导入」重新导入"}
    </p>
    ${isOcr ? "" : `<div class="export-backup-row">
      <button class="btn small" id="wlBackup">词库备份 (.json)</button>
      <span>完整词库，含标签 / 掌握状态 / 备注，可重新导入</span>
    </div>`}
    <div class="row wrap" style="margin-top:12px">
      <label class="check"><input type="checkbox" id="wlPos" ${prefs.pos ? "checked" : ""}>包含词性</label>
      <label class="check"><input type="checkbox" id="wlTrans" ${prefs.translation ? "checked" : ""}>包含中文释义</label>
      <label class="check"><input type="checkbox" id="wlShuffle" ${prefs.shuffle ? "checked" : ""}>打乱顺序</label>
      ${isOcr ? "" : `<label class="check"><input type="checkbox" id="wlMastered" ${prefs.includeMastered ? "checked" : ""}>包含已掌握</label>`}
    </div>
    <div class="row" style="margin-top:12px">
      <button class="btn primary grow" id="wlBuild">生成词表</button>
      <button class="btn small" id="wlCopy">复制</button>
      <button class="btn small" id="wlExport">导出</button>
    </div>
    <textarea id="wlOutput" class="textarea list-output" rows="8" readonly
      placeholder="点「生成词表」后显示在这里"></textarea>
    <div class="hint" id="wlStatus">改选项会自动重新生成</div>`;
  openSheet();

  let generating = false;
  let last = { rows: [], options: prefs, text: "" };
  const run = async () => {
    if (generating) return;
    generating = true;
    const button = $("#wlBuild");
    setBusy(button, true, "生成中…");
    try {
      const options = readWordListOptions();
      const { rows, text } = await buildWordList(kind, options);
      last = { rows, options, text };
      $("#wlOutput").value = text;
      $("#wlStatus").textContent = `${rows.length} 个标准词形 · ` +
        (options.shuffle ? "已打乱顺序" : "按原顺序") +
        (rows.length ? "" : " · 没有可输出的单词");
    } catch (error) {
      console.error(error);
      $("#wlStatus").textContent = "生成失败：" + (error.message || error);
    } finally {
      generating = false;
      setBusy(button, false);
    }
  };

  $("#wlBuild").addEventListener("click", run);
  ["#wlPos", "#wlTrans", "#wlShuffle", "#wlMastered"].forEach((selector) => {
    const node = $(selector);
    if (node) node.addEventListener("change", run);
  });
  $("#wlCopy").addEventListener("click", () => {
    const text = $("#wlOutput").value.trim();
    if (!text) return toast("先点「生成词表」");
    copyText(text);
  });
  $("#wlExport").addEventListener("click", () => {
    if (!last.rows.length) return toast("没有可导出的单词");
    openExportSheet(kind, last.rows, last.options, $("#wlOutput").value.trim());
  });
  const backup = $("#wlBackup");
  if (backup) {
    backup.addEventListener("click", () => { void exportBookAs(book); });
  }
  void run();
}

/* ------------------------------------------------------------------ library */
function renderUnmasteredLabel(book) {
  const total = book ? book.entries.length : 0;
  const mastered = book ? book.entries.filter((entry) => entry.mastered).length : 0;
  const percent = total ? Math.round(((total - mastered) / total) * 100) : 0;
  const label = $("#unmasteredLabel");
  if (label) label.textContent = `未掌握 ${percent}%`;
}

function renderBookSelect() {
  renderUnmasteredLabel(currentBook());
}

function findBook(key) {
  return state.books.find((book) => book.id === key) ||
    state.books.find((book) => book.name === key) ||
    null;
}

/* --------------------------------------------------------------- library */
let libraryView = "shelf";
let libraryEditMode = false;
let shelfPress = null;
let shelfDrag = null;
let shelfLongPress = false;
let shelfSuppressUntil = 0;

function libraryTabEl() {
  return $("#tab-library");
}

function bookKey(book) {
  return book.id || book.name;
}

function renderShelf() {
  const grid = $("#shelfGrid");
  if (!grid) return;
  const totalWords = state.books.reduce((sum, book) => sum + book.entries.length, 0);
  const summary = $("#shelfSummary");
  if (summary) summary.textContent = `${state.books.length} 个词库 · ${totalWords} 词`;
  const tab = libraryTabEl();
  tab.dataset.edit = libraryEditMode ? "1" : "0";
  document.body.classList.toggle("library-edit", libraryEditMode);
  const exit = $("#shelfExitEdit");
  if (exit) exit.hidden = !libraryEditMode;
  grid.innerHTML = state.books.map((book) => {
    // The current wordbook is only named in the top-left header; every card
    // keeps the same highlight frame so the shelf reads as one rack.
    const active = isCurrentBook(book);
    return `<div class="shelf-card" data-shelf-book="${escAttr(bookKey(book))}" role="button" tabindex="0"${active ? ' aria-current="true"' : ""} aria-label="${escAttr(book.name)}">
      <span class="shelf-card-name">${esc(book.name)}</span>
      ${libraryEditMode ? `<button class="shelf-delete" data-delete-book="${escAttr(bookKey(book))}" aria-label="删除词库">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"><path d="m6 6 12 12M18 6 6 18"></path></svg>
      </button>` : ""}
    </div>`;
  }).join("") + `<button class="shelf-new" id="shelfNew" aria-label="新建词库">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M12 5v14M5 12h14"></path></svg>
  </button>`;
}

function setLibraryView(view) {
  libraryView = view === "detail" ? "detail" : "shelf";
  libraryTabEl().dataset.view = libraryView;
}

function showLibraryShelf() {
  const fromDetail = libraryView === "detail";
  libraryEditMode = false;
  setLibraryView("shelf");
  renderShelf();
  const panel = $("#libraryShelf");
  if (fromDetail && panel) playSettingsAnimation(panel, "library-back-enter");
  const main = $("#main");
  if (main) main.scrollTop = 0;
  const shelf = $("#shelfScroll");
  if (shelf) shelf.scrollTop = 0;
}

function openBookDetail(key) {
  const book = findBook(key);
  if (!book) return;
  libraryEditMode = false;
  if (!isCurrentBook(book)) {
    setCurrentBook(book);
    persist();
    renderHeader();
  }
  setLibraryView("detail");
  renderShelf();
  renderLibrary();
  const detail = $("#libraryDetail");
  if (detail) playSettingsAnimation(detail, "library-enter");
  const list = $("#libList");
  if (list) list.scrollTop = 0;
  const main = $("#main");
  if (main) main.scrollTop = 0;
}

function enterLibraryEditMode() {
  if (libraryEditMode) return;
  libraryEditMode = true;
  renderShelf();
  if (navigator.vibrate) {
    try { navigator.vibrate(12); } catch (error) { /* ignore */ }
  }
}

function exitLibraryEditMode() {
  if (!libraryEditMode) return;
  libraryEditMode = false;
  renderShelf();
}

function nextBookCopyName(name) {
  const base = String(name || "词库");
  const withNumber = base.match(/^(.*?)(\s*)(\d+)$/);
  let candidate = withNumber
    ? `${withNumber[1]}${withNumber[2] || " "}${Number(withNumber[3]) + 1}`
    : `${base} 2`;
  let guard = 0;
  while (state.books.some((book) => book.name === candidate) && guard < 50) {
    const next = candidate.match(/^(.*?)(\s*)(\d+)$/);
    candidate = next
      ? `${next[1]}${next[2] || " "}${Number(next[3]) + 1}`
      : `${candidate} 2`;
    guard += 1;
  }
  return candidate;
}

function copyBook(book) {
  const name = nextBookCopyName(book.name);
  const copy = {
    id: randomId(),
    name,
    created_at: now(),
    updated_at: now(),
    entries: JSON.parse(JSON.stringify(book.entries || [])),
  };
  state.books.push(copy);
  persist();
  renderShelf();
  renderHeader();
  toast(`已复制为「${name}」`);
  requestAnimationFrame(() => {
    const cards = $$("[data-shelf-book]");
    const last = cards[cards.length - 1];
    if (last) last.scrollIntoView({ block: "nearest" });
  });
}

async function renameBook(book) {
  const name = await askText("重命名词库", book.name);
  if (!name || name === book.name) return;
  if (state.books.some((item) => item !== book && item.name === name)) {
    toast("同名词库已存在");
    return;
  }
  const wasCurrent = isCurrentBook(book);
  book.name = name;
  book.updated_at = now();
  if (wasCurrent) setCurrentBook(book);
  persist();
  renderHeader();
  renderShelf();
  if (libraryView === "detail" && wasCurrent) renderLibrary();
  toast("已重命名");
}

async function deleteBook(book) {
  if (state.books.length <= 1) return toast("至少保留一个词库");
  const confirmed = await confirmAction(
    "删除词库",
    `确定删除「${book.name}」（${book.entries.length} 个单词）吗？此操作不可撤销。`
  );
  if (!confirmed) return;
  const wasCurrent = isCurrentBook(book);
  state.books = state.books.filter((item) => item !== book);
  if (wasCurrent) setCurrentBook(state.books[0]);
  persist();
  renderHeader();
  renderShelf();
  renderLibrary();
  if (wasCurrent && libraryView === "detail") {
    const filter = $("#libFilter");
    if (filter) filter.value = "";
    showLibraryShelf();
  }
  toast("已删除");
}

function uniqueBookName(base) {
  let name = base;
  let index = 2;
  while (state.books.some((book) => book.name === name)) {
    name = `${base} ${index}`;
    index += 1;
  }
  return name;
}

function examCount(tag) {
  const counts = (dictMeta && (dictMeta.exam_union || dictMeta.exam)) || EXAM_FALLBACK_COUNTS;
  return Number(counts[tag]) || 0;
}

/* A CET-6 book includes CET-4, and a 高考 book includes 中考.  The bundled
   meta.json carries exact unique counts for every combination of the four
   picker lists; fall back to the cumulative single-list counts. */
function examSelectionCount(tags) {
  const key = EXAM_TAGS.filter((tag) => tags.includes(tag)).join("+");
  const table = dictMeta && dictMeta.exam_sets;
  if (table && Number.isFinite(Number(table[key]))) return Number(table[key]);
  const effective = new Set(tags);
  if (effective.has("cet6")) effective.delete("cet4");
  if (effective.has("gk")) effective.delete("zk");
  return [...effective].reduce((sum, tag) => sum + examCount(tag), 0);
}

function expandExamTags(tags) {
  const wanted = new Set(tags.filter((tag) => EXAM_TAGS.includes(tag)));
  if (wanted.has("cet6")) wanted.add("cet4");
  if (wanted.has("gk")) wanted.add("zk");
  return wanted;
}

function examDefaultName(tags) {
  return tags.map((tag) => TAG_LABELS[tag] || tag).join("+") + "词库";
}

/* Build a full exam word list from the bundled dictionary.  The letter files
   are already cached by Dict.loadLetter after the first lookup. */
async function buildExamRows(tags) {
  const wanted = expandExamTags(tags);
  if (!wanted.size) return [];
  const buckets = await Promise.all(LETTERS.map((letter) => Dict.loadLetter(letter)));
  const seen = new Set();
  const rows = [];
  for (const bucket of buckets) {
    for (const item of bucket.arr) {
      const itemTags = String(item.g || "").toLowerCase().split(/\s+/);
      if (!itemTags.some((tag) => wanted.has(tag))) continue;
      const key = String(item.w || "").toLowerCase();
      if (!key || seen.has(key)) continue;
      seen.add(key);
      rows.push({
        word: item.w,
        phonetic: item.p || "",
        translation: item.t || "",
        tag: item.g || "",
        source: "批量建库",
      });
    }
  }
  rows.sort((a, b) => a.word.toLowerCase().localeCompare(b.word.toLowerCase()));
  return rows;
}

function createBookFromRows(name, rows) {
  const book = createBook(name);
  const stamp = now();
  book.entries = rows.map((row) => ({
    word: String(row.word || "").trim(),
    phonetic: row.phonetic || "",
    translation: row.translation || "",
    definition: row.definition || "",
    tag: row.tag || "",
    source: row.source || "批量建库",
    note: "",
    added_at: stamp,
    updated_at: stamp,
    mastered: false,
  })).filter((entry) => entry.word);
  return book;
}

/* The new-wordbook sheet: an optional custom name plus the exam lists to
   preload.  Returns {name, tags, rows} or null when cancelled. */
function askNewBook() {
  return new Promise((resolve) => {
    pendingSheet = { resolve };
    const picks = EXAM_TAGS.map((tag) => `
      <button type="button" class="exam-pick" data-exam-tag="${tag}" aria-pressed="false">
        <span class="exam-check" aria-hidden="true">✓</span>
        <b>${esc(TAG_LABELS[tag] || tag)}</b>
        <small>${examCount(tag).toLocaleString()} 词</small>
      </button>`).join("");
    $("#sheetContent").innerHTML = `
      <h2>新建单词库</h2>
      <div class="field" style="margin-top:14px">
        <input id="askInput" class="input" placeholder="词库名称（可不填）" autocapitalize="off" spellcheck="false">
      </div>
      <div class="exam-picks-head">
        <p class="sheet-label">批量加入考试词汇 <span id="examPickedCount">· 已选 0</span></p>
        <button type="button" class="exam-clear" id="examClear" hidden>清空</button>
      </div>
      <div class="exam-picks" role="group" aria-label="考试词汇表，可多选">${picks}</div>
      <p class="hint" id="examHint" style="margin-top:8px">可多选，例如同时选四级和六级；不选则创建空词库。</p>
      <div class="sheet-actions">
        <button class="btn primary grow" id="askOk">创建</button>
        <button class="btn" id="askCancel">取消</button>
      </div>`;
    openSheet();
    const input = $("#askInput");
    const ok = $("#askOk");
    const hint = $("#examHint");
    const pickedCount = $("#examPickedCount");
    const clear = $("#examClear");
    const selected = new Set();
    const refreshHint = () => {
      $$(".exam-pick").forEach((node) => {
        const active = selected.has(node.dataset.examTag);
        node.classList.toggle("active", active);
        node.setAttribute("aria-pressed", active ? "true" : "false");
      });
      const tags = EXAM_TAGS.filter((tag) => selected.has(tag));
      if (pickedCount) pickedCount.textContent = `· 已选 ${tags.length}`;
      if (clear) clear.hidden = tags.length === 0;
      if (!input.value.trim()) {
        input.placeholder = tags.length ? examDefaultName(tags) : "词库名称（可不填）";
      }
      if (!tags.length) {
        hint.textContent = "可多选，例如同时选四级和六级；不选则创建空词库，名称留空会自动命名。";
        return;
      }
      const total = examSelectionCount(tags);
      hint.textContent = `将合并加入 ${tags.length} 个词表，约 ${total.toLocaleString()} 个单词（自动去重）；名称留空会自动命名。`;
    };
    $$(".exam-pick").forEach((node) => {
      node.addEventListener("click", () => {
        const tag = node.dataset.examTag;
        if (selected.has(tag)) selected.delete(tag);
        else selected.add(tag);
        refreshHint();
      });
    });
    if (clear) {
      clear.addEventListener("click", () => {
        selected.clear();
        refreshHint();
      });
    }
    input.addEventListener("input", () => {
      if (!input.value.trim()) refreshHint();
    });
    // Do not focus the name field on open: the sheet should not pop the
    // keyboard until the user actually taps the input.
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") ok.click();
    });
    const finish = (value) => {
      pendingSheet = null;
      closeSheet();
      resolve(value);
    };
    $("#askCancel").addEventListener("click", () => finish(null));
    ok.addEventListener("click", async () => {
      const tags = EXAM_TAGS.filter((tag) => selected.has(tag));
      const typed = input.value.trim();
      // The field is optional: no exam lists -> an empty book named 新词库;
      // exam lists selected -> name after the picks (e.g. 四级+六级词库).
      const name = typed || (tags.length ? examDefaultName(tags) : "新词库");
      if (typed && state.books.some((book) => book.name === name)) return toast("同名词库已存在");
      if (!tags.length) {
        finish({ name, tags: [], rows: [] });
        return;
      }
      setBusy(ok, true, "正在读取词表…");
      try {
        const rows = await buildExamRows(tags);
        finish({ name, tags, rows });
      } catch (error) {
        console.error(error);
        setBusy(ok, false);
        toast("读取离线词表失败，请重试");
      }
    });
  });
}

async function createNewBookFromShelf() {
  const result = await askNewBook();
  if (!result) return;
  const name = uniqueBookName(result.name);
  const book = createBookFromRows(name, result.rows || []);
  state.books.push(book);
  setCurrentBook(book);
  persist();
  renderHeader();
  renderShelf();
  const card = shelfCardEl(book.id);
  if (card) card.scrollIntoView({ block: "nearest" });
  toast(book.entries.length
    ? `已新建「${name}」· ${book.entries.length.toLocaleString()} 个单词`
    : `已新建「${name}」`);
}

function openBookActions(key) {
  const book = findBook(key);
  if (!book) return;
  pendingSheet = null;
  openSheet();
  const mastered = book.entries.filter((entry) => entry.mastered).length;
  $("#sheetContent").innerHTML = `
    <h2>${esc(book.name)}</h2>
    <p class="hint" style="margin-top:8px">${book.entries.length} 个单词 · 已掌握 ${mastered} 个</p>
    <div class="sheet-actions" style="margin-top:16px">
      <button class="btn grow" id="bookActRename">重命名</button>
      <button class="btn grow" id="bookActCopy">复制</button>
    </div>
    <button class="btn ghost block" id="bookActClose" style="margin-top:10px">取消</button>`;
  $("#bookActRename").addEventListener("click", () => {
    closeSheet();
    void renameBook(book);
  });
  $("#bookActCopy").addEventListener("click", () => {
    closeSheet();
    copyBook(book);
  });
  $("#bookActClose").addEventListener("click", closeSheet);
}

/* Long-press enters edit mode; in edit mode a tap opens the card actions and
   a dragged card is reordered with a FLIP animation. */
function shelfClick(event) {
  if (performance.now() < shelfSuppressUntil) return;
  const remove = event.target.closest("[data-delete-book]");
  if (remove) {
    const book = findBook(remove.dataset.deleteBook);
    if (book) void deleteBook(book);
    return;
  }
  if (event.target.closest("#shelfNew")) {
    void createNewBookFromShelf();
    return;
  }
  const card = event.target.closest("[data-shelf-book]");
  if (!card) return;
  if (libraryEditMode) openBookActions(card.dataset.shelfBook);
  else openBookDetail(card.dataset.shelfBook);
}

function shelfPointerDown(event) {
  if (event.pointerType === "mouse" && event.button !== 0) return;
  if (event.target.closest("[data-delete-book]") || event.target.closest("#shelfNew")) return;
  const card = event.target.closest("[data-shelf-book]");
  if (!card) return;
  clearTimeout(shelfPress && shelfPress.timer);
  shelfPress = null;
  if (libraryEditMode) {
    shelfDrag = {
      card,
      key: card.dataset.shelfBook,
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      started: false,
      clone: null,
      rect: null,
      offsetX: 0,
      offsetY: 0,
      index: state.books.findIndex((book) => bookKey(book) === card.dataset.shelfBook),
    };
    return;
  }
  shelfPress = {
    card,
    pointerId: event.pointerId,
    startX: event.clientX,
    startY: event.clientY,
    timer: setTimeout(() => {
      shelfPress = null;
      shelfLongPress = true;
      enterLibraryEditMode();
    }, 480),
  };
}

function shelfPointerMove(event) {
  if (shelfDrag) {
    if (!shelfDrag.started) {
      const dx = event.clientX - shelfDrag.startX;
      const dy = event.clientY - shelfDrag.startY;
      if (Math.hypot(dx, dy) < 8) return;
      beginShelfDrag(event);
    }
    moveShelfDrag(event);
    return;
  }
  if (shelfPress) {
    const dx = event.clientX - shelfPress.startX;
    const dy = event.clientY - shelfPress.startY;
    if (Math.hypot(dx, dy) > 10) {
      clearTimeout(shelfPress.timer);
      shelfPress = null;
    }
  }
}

function shelfPointerUp() {
  if (shelfPress) {
    clearTimeout(shelfPress.timer);
    shelfPress = null;
  }
  if (shelfLongPress) {
    shelfLongPress = false;
    shelfSuppressUntil = performance.now() + 120;
    return;
  }
  if (!shelfDrag) return;
  const drag = shelfDrag;
  shelfDrag = null;
  if (!drag.started) {
    shelfSuppressUntil = performance.now() + 120;
    openBookActions(drag.key);
    return;
  }
  finishShelfDrag(drag);
}

function shelfCardEl(key) {
  return $$("#shelfGrid [data-shelf-book]").find((card) => card.dataset.shelfBook === key) || null;
}

function shelfTargetIndex(cx, cy, drag) {
  const grid = $("#shelfGrid");
  const cards = $$("#shelfGrid [data-shelf-book]");
  if (!grid || !cards.length) return drag.index;
  const gap = 12;
  const colWidth = (grid.clientWidth - gap) / 2;
  const rowHeight = cards[0].offsetHeight;
  const rect = grid.getBoundingClientRect();
  const localX = cx - rect.left;
  const localY = cy - rect.top;
  const col = Math.max(0, Math.min(1, Math.floor(localX / (colWidth + gap))));
  const row = Math.max(0, Math.floor(localY / (rowHeight + gap)));
  const slot = row * 2 + col;
  return Math.max(0, Math.min(slot, state.books.length));
}

function animateShelfReorder(oldRects) {
  requestAnimationFrame(() => {
    $$("#shelfGrid [data-shelf-book]").forEach((card) => {
      const before = oldRects.get(card.dataset.shelfBook);
      if (!before) return;
      const after = card.getBoundingClientRect();
      const dx = before.left - after.left;
      const dy = before.top - after.top;
      if (Math.abs(dx) < 1 && Math.abs(dy) < 1) return;
      card.animate(
        [{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }],
        { duration: 240, easing: "cubic-bezier(0.22, 0.8, 0.2, 1)" }
      );
    });
  });
}

function shelfPointerCancel() {
  clearTimeout(shelfPress && shelfPress.timer);
  shelfPress = null;
  shelfLongPress = false;
  if (shelfDrag) {
    const drag = shelfDrag;
    shelfDrag = null;
    if (drag.clone) drag.clone.remove();
    const card = shelfCardEl(drag.key);
    if (card) card.classList.remove("is-dragging");
    document.body.classList.remove("shelf-dragging");
    persist();
  }
}

function beginShelfDrag(event) {
  const drag = shelfDrag;
  if (!drag || drag.started) return;
  drag.started = true;
  drag.rect = drag.card.getBoundingClientRect();
  drag.offsetX = event.clientX - drag.rect.left;
  drag.offsetY = event.clientY - drag.rect.top;
  drag.card.classList.add("is-dragging");
  const clone = drag.card.cloneNode(true);
  clone.id = "shelfDragClone";
  clone.classList.remove("is-dragging");
  clone.style.width = `${drag.rect.width}px`;
  clone.style.height = `${drag.rect.height}px`;
  clone.style.left = `${drag.rect.left}px`;
  clone.style.top = `${drag.rect.top}px`;
  clone.style.aspectRatio = "auto";
  drag.clone = clone;
  document.body.appendChild(clone);
  document.body.classList.add("shelf-dragging");
  shelfSuppressUntil = performance.now() + 500;
}

function moveShelfDrag(event) {
  const drag = shelfDrag;
  if (!drag || !drag.started || !drag.clone) return;
  event.preventDefault();
  drag.clone.style.left = `${event.clientX - drag.offsetX}px`;
  drag.clone.style.top = `${event.clientY - drag.offsetY}px`;
  const rect = drag.clone.getBoundingClientRect();
  const cx = rect.left + rect.width / 2;
  const cy = rect.top + rect.height / 2;
  const target = shelfTargetIndex(cx, cy, drag);
  if (target === drag.index) return;
  const oldRects = new Map();
  $$("#shelfGrid [data-shelf-book]").forEach((card) => {
    oldRects.set(card.dataset.shelfBook, card.getBoundingClientRect());
  });
  const books = state.books.slice();
  const [moved] = books.splice(drag.index, 1);
  if (moved) books.splice(Math.max(0, Math.min(target, books.length)), 0, moved);
  state.books = books;
  drag.index = target;
  renderShelf();
  const card = shelfCardEl(drag.key);
  if (card) {
    card.classList.add("is-dragging");
    drag.card = card;
  }
  animateShelfReorder(oldRects);
  persist();
}

function finishShelfDrag(drag) {
  if (drag.clone) drag.clone.remove();
  const card = shelfCardEl(drag.key);
  if (card) card.classList.remove("is-dragging");
  document.body.classList.remove("shelf-dragging");
  shelfSuppressUntil = performance.now() + 120;
  persist();
}

/* ------------------------------------------------------------------ recite */
const Recite = {
  open: false,
  busy: false,
  bookId: "",
  bookName: "",
  mode: "en",
  showPos: false,
  phase: "start",
  queue: [],
  index: 0,
  remembered: 0,
  lastAction: "",
  runId: 0,
  checkin: false,
  count: CHECKIN_DEFAULT_COUNT,
  checkinDone: false,
  // Round bookkeeping: words missed this round and (during remediation) the
  // ones that came back correct.
  missedWords: [],
  recoveredWords: [],
  remediation: false,
  randomMode: false,
  // Set when the overlay opens on today's finished round instead of the start
  // page: the statistics page is rebuilt from this snapshot.
  summary: null,

  book() {
    return state.books.find((book) => book.id === this.bookId) || currentBook();
  },

  unmastered() {
    const book = this.book();
    if (!book) return [];
    return book.entries.filter((entry) => entry && !entry.mastered);
  },

  openPanel() {
    const book = currentBook();
    if (!book) return toast("还没有词库");
    if (!book.entries.length) return toast("当前词库还没有单词");
    if (!book.entries.some((entry) => !entry.mastered)) return toast("当前词库的单词都已掌握");
    this.checkin = false;
    this.bookId = book.id;
    this.bookName = book.name;
    this.showOverlay(book);
  },

  /* Check-in mode reuses the recite overlay: pick a wordbook and a word
     count, review that many words, and the final screen records today. */
  openCheckin() {
    if (!checkinEnabled()) return false;
    if (!state.books.length) {
      toast("还没有词库");
      return false;
    }
    const book = currentBook() || state.books[0];
    this.checkin = true;
    this.count = CHECKIN_DEFAULT_COUNT;
    this.bookId = book.id;
    this.bookName = book.name;
    this.showOverlay(book);

    // Already checked in today? Open today's statistics page (all rounds of
    // the day) so the user can go straight back into the words still missed.
    // Legacy records without a missed-word list cannot be summarised this way.
    const record = state.checkins[dateKey()];
    if (record && Array.isArray(record.wrong)) {
      const summaryBook = state.books.find((item) => item.name === record.book);
      if (summaryBook) {
        this.bookId = summaryBook.id;
        this.bookName = summaryBook.name;
      }
      this.summary = {
        day: true,
        total: Math.max(0, Math.round(Number(record.count) || 0)),
        wrong: [...record.wrong],
        mode: record.last && record.last.mode === "zh" ? "zh" : "en",
      };
      this.mode = this.summary.mode;
      this.missedWords = [...this.summary.wrong];
      this.queue = [];
      this.phase = "end";
      this.render();
    }
    return true;
  },

  showOverlay(book) {
    this.open = true;
    this.busy = false;
    this.phase = "start";
    this.queue = [];
    this.index = 0;
    this.remembered = 0;
    this.lastAction = "";
    this.changed = false;
    this.checkinDone = false;
    this.missedWords = [];
    this.recoveredWords = [];
    this.remediation = false;
    this.randomMode = false;
    this.summary = null;
    this.runId += 1;
    $("#reciteBookName").textContent = book.name;
    $("#reciteOverlay").classList.remove("hidden");
    document.body.classList.add("recite-open");
    // Full-screen overlay opens like any other page: the same fade + small
    // rise the tabs and settings detail pages use.  Only the month switch in
    // the check-in calendar slides horizontally.
    playSettingsAnimation($("#reciteOverlay"), "page-enter");
    if (Bridge.setDarkNavigationBar) Bridge.setDarkNavigationBar(false);
    this.render();
  },

  /* Android back / edge swipe from the missed-word review returns to the
     statistics page underneath instead of closing the whole overlay. */
  back() {
    if (this.phase !== "review") return false;
    this.phase = "end";
    this.render();
    return true;
  },

  close() {
    if (!this.open) return;
    this.open = false;
    this.busy = false;
    this.runId += 1;
    $("#reciteOverlay").classList.add("hidden");
    document.body.classList.remove("recite-open");
    if (Bridge.setDarkNavigationBar) Bridge.setDarkNavigationBar(false);
    this.queue = [];
    this.phase = "start";
    this.checkin = false;
    this.checkinDone = false;
    if (this.changed) {
      this.changed = false;
      renderLibrary();
    }
  },

  async begin(mode) {
    if (this.busy) return;
    if (this.checkin) {
      this.checkinDone = false;
      this.readCheckinForm();
    }
    this.mode = mode === "zh" ? "zh" : "en";
    this.busy = true;
    this.phase = "loading";
    this.lastAction = "";
    this.missedWords = [];
    this.recoveredWords = [];
    this.remediation = false;
    this.summary = null;
    if (this.checkin) {
      // A book with nothing left to learn switches to random reinforcement.
      const book = this.book();
      this.randomMode = Boolean(book && book.entries.length && !this.unmastered().length);
    } else {
      this.randomMode = false;
    }
    const run = ++this.runId;
    this.renderLoading();
    let items = [];
    try {
      items = await this.buildQueue();
    } catch (error) {
      console.error(error);
      toast("准备单词失败");
    }
    if (!this.open || run !== this.runId) return;
    this.busy = false;
    if (!items.length) {
      this.phase = "start";
      this.render();
      toast(this.checkin ? "这个词库的单词都已掌握" : "没有可记的单词");
      return;
    }
    this.queue = items;
    this.index = 0;
    this.remembered = 0;
    this.phase = "question";
    this.render();
  },

  centerBookCard(card) {
    const strip = $("#checkinBooks");
    if (!strip || !card) return;
    const cardRect = card.getBoundingClientRect();
    const stripRect = strip.getBoundingClientRect();
    strip.scrollLeft += cardRect.left - stripRect.left -
      (strip.clientWidth - cardRect.width) / 2;
  },

  selectCheckinBook(key) {
    const chosen = findBook(key);
    if (!chosen) return;
    this.bookId = chosen.id;
    this.bookName = chosen.name;
    $("#reciteBookName").textContent = chosen.name;
    let activeCard = null;
    $$("#checkinBooks [data-checkin-book]").forEach((node) => {
      const active = node.dataset.checkinBook === (chosen.id || chosen.name);
      node.classList.toggle("active", active);
      node.setAttribute("aria-selected", active ? "true" : "false");
      if (active) activeCard = node;
    });
    this.centerBookCard(activeCard);
    const left = this.unmastered().length;
    const total = chosen.entries.length;
    const leftNode = $("#checkinLeft");
    if (leftNode) {
      leftNode.textContent = total && !left
        ? "该词库已全部掌握，本轮改为随机巩固"
        : `当前词库有 ${left} 个未掌握单词`;
      leftNode.classList.toggle("is-random", Boolean(total && !left));
    }
    const modeHint = $("#checkinModeHint");
    if (modeHint) {
      modeHint.textContent = total && !left
        ? "从全部单词里随机抽取；记错的词会重新变成未掌握。"
        : "只从所选词库里抽未掌握的单词；中途退出不算打卡，记完这一轮后记录今天的打卡。";
    }
    $$("#reciteBody [data-recite-mode]").forEach((button) => {
      button.disabled = !total;
    });
  },

  readCheckinForm() {
    const active = $("#checkinBooks [data-checkin-book].active");
    const chosen = active ? findBook(active.dataset.checkinBook) : null;
    if (chosen) {
      this.bookId = chosen.id;
      this.bookName = chosen.name;
    }
    const input = $("#checkinCount");
    if (input) {
      const value = Math.round(Number(input.value) || 0);
      this.count = Math.max(1, Math.min(CHECKIN_MAX_COUNT, value || CHECKIN_DEFAULT_COUNT));
      input.value = String(this.count);
    }
  },

  async buildQueue() {
    const book = this.book();
    if (!book) return [];
    const seen = new Set();
    let entries = [];
    for (const entry of book.entries) {
      if (!entry || entry.mastered) continue;
      const word = String(entry.word || "").trim();
      if (!word) continue;
      const key = word.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      entries.push(entry);
    }
    if (this.checkin) {
      if (this.randomMode) {
        // 随机巩固: no unmastered words left, so draw from the whole book.
        // A miss below puts the word back into the unmastered set.
        entries = [];
        const seenAll = new Set();
        for (const entry of book.entries) {
          if (!entry) continue;
          const word = String(entry.word || "").trim();
          const key = word.toLowerCase();
          if (!word || seenAll.has(key)) continue;
          seenAll.add(key);
          entries.push(entry);
        }
        for (let index = entries.length - 1; index > 0; index -= 1) {
          const swap = Math.floor(Math.random() * (index + 1));
          [entries[index], entries[swap]] = [entries[swap], entries[index]];
        }
        return Promise.all(entries.slice(0, this.count).map((entry) => this.enrich(entry)));
      }
      // No repeats until every word of this book has appeared once.  The
      // per-book cycle is recorded only when a check-in actually finishes.
      const bookKey = checkinSeenKey(book);
      const availableKeys = new Set(entries.map((entry) => entry.word.toLowerCase()));
      const seen = new Set(
        (state.checkinSeen[bookKey] || []).filter((key) => availableKeys.has(key))
      );
      if (entries.length && entries.every((entry) => seen.has(entry.word.toLowerCase()))) {
        seen.clear();  // one full pass is complete; start a new cycle
      }
      state.checkinSeen[bookKey] = [...seen];
      entries = entries.filter((entry) => !seen.has(entry.word.toLowerCase()));
      for (let index = entries.length - 1; index > 0; index -= 1) {
        const swap = Math.floor(Math.random() * (index + 1));
        [entries[index], entries[swap]] = [entries[swap], entries[index]];
      }
      entries = entries.slice(0, this.count);
    }
    return Promise.all(entries.map((entry) => this.enrich(entry)));
  },

  async enrich(entry) {
    let hit = null;
    try {
      hit = await Dict.lookup(entry.word);
    } catch (error) {
      hit = null;
    }
    const translation = String((hit && hit.translation) || entry.translation || "");
    return {
      word: String(entry.word || ""),
      phonetic: String((hit && hit.phonetic) || entry.phonetic || ""),
      translation,
      tag: String((hit && hit.tag) || entry.tag || ""),
      rank: Number((hit && hit.rank) || 0) || 0,
      pos: partOfSpeech(translation),
    };
  },

  current() {
    return this.queue[this.index] || null;
  },

  setProgress(percent) {
    const bar = $("#reciteProgressBar");
    if (bar) bar.style.width = `${Math.max(0, Math.min(100, percent))}%`;
  },

  render() {
    if (!this.open) return;
    $("#reciteBookName").textContent = this.bookName || "";
    if (this.phase === "start") return this.renderStart();
    if (this.phase === "loading") return this.renderLoading();
    if (this.phase === "review") return this.renderReview();
    if (this.phase === "end") return this.renderEnd();
    return this.renderQuestion(this.phase === "answer");
  },

  renderStart() {
    if (this.checkin) return this.renderCheckinStart();
    const book = this.book();
    const left = this.unmastered().length;
    this.setProgress(0);
    $("#reciteTopText").textContent = "记词";
    $("#reciteBody").innerHTML = `
      <div class="recite-start">
        <div class="recite-kicker">${esc(book ? book.name : "")}</div>
        <h2 class="recite-title">选择记词方式</h2>
        <p class="recite-sub">当前词库有 ${left} 个未掌握单词</p>
        <div class="recite-modes">
          <button class="recite-mode" data-recite-mode="en" ${left ? "" : "disabled"}>
            <span class="recite-mode-mark">ENGLISH</span>
            <b>记英文</b>
            <span>看中文释义，回忆英文单词和音标</span>
          </button>
          <button class="recite-mode" data-recite-mode="zh" ${left ? "" : "disabled"}>
            <span class="recite-mode-mark">中文</span>
            <b>记中文</b>
            <span>看英文单词和音标，回忆中文释义</span>
          </button>
        </div>
        <label class="recite-check"><input type="checkbox" id="reciteShowPos" ${this.showPos ? "checked" : ""}> 显示词性</label>
        <p class="recite-hint">点上方一种方式开始。只使用当前词库的未掌握单词，一轮内不会重复；已标记的掌握状态会保留。</p>
      </div>`;
  },

  renderCheckinStart() {
    const today = dateKey();
    const cards = state.books.map((book) => {
      const key = book.id || book.name;
      const left = book.entries.filter((entry) => entry && !entry.mastered).length;
      const random = book.entries.length > 0 && left === 0;
      const active = key === (this.bookId || "");
      return `<button type="button" class="checkin-book ${active ? "active" : ""}${random ? " is-random" : ""}"
        data-checkin-book="${escAttr(key)}" role="option" aria-selected="${active ? "true" : "false"}">
        <span class="checkin-book-name">${esc(book.name)}</span>
        <span class="checkin-book-meta">${random ? "已全部掌握 · 随机巩固" : `未掌握 ${left} 个`}</span>
      </button>`;
    }).join("");
    const left = this.unmastered().length;
    const total = (this.book() || { entries: [] }).entries.length;
    const canStart = total > 0;
    const leftHint = total && !left
      ? "该词库已全部掌握，本轮改为随机巩固"
      : `当前词库有 ${left} 个未掌握单词`;
    const modeHint = total && !left
      ? "从全部单词里随机抽取；记错的词会重新变成未掌握。"
      : "只从所选词库里抽未掌握的单词；中途退出不算打卡，记完这一轮后记录今天的打卡。";
    this.setProgress(0);
    $("#reciteTopText").textContent = "打卡";
    $("#reciteBody").innerHTML = `
      <div class="recite-start checkin-start">
        <div class="recite-kicker">${today} · 今日打卡</div>
        <h2 class="recite-title">打卡记词</h2>
        <p class="recite-sub">选一个词库和记词个数，记完就算打卡成功</p>
        <div class="checkin-book-field">
          <div class="checkin-book-head"><span>词库</span><small>左右滑动切换</small></div>
          <div class="checkin-books" id="checkinBooks" role="listbox" aria-label="选择打卡词库">
            ${cards}
          </div>
        </div>
        <div class="checkin-form">
          <label class="checkin-field">
            <span>记词个数</span>
            <input id="checkinCount" class="input" type="number" inputmode="numeric"
              min="1" max="${CHECKIN_MAX_COUNT}" step="1" value="${this.count || CHECKIN_DEFAULT_COUNT}">
          </label>
        </div>
        <p class="recite-hint" id="checkinLeft" style="margin-top:6px">${leftHint}</p>
        <div class="recite-modes checkin-modes">
          <button class="recite-mode" data-recite-mode="en" ${canStart ? "" : "disabled"}>
            <span class="recite-mode-mark">ENGLISH</span>
            <b>看中文记英文</b>
            <span>看中文释义，回忆英文单词和音标</span>
          </button>
          <button class="recite-mode" data-recite-mode="zh" ${canStart ? "" : "disabled"}>
            <span class="recite-mode-mark">中文</span>
            <b>看英文记中文</b>
            <span>看英文单词和音标，回忆中文释义</span>
          </button>
        </div>
        <label class="recite-check"><input type="checkbox" id="reciteShowPos" ${this.showPos ? "checked" : ""}> 显示词性</label>
        <p class="recite-hint" id="checkinModeHint">${modeHint}</p>
      </div>`;
    this.centerBookCard($("#checkinBooks .checkin-book.active"));
  },

  renderLoading() {
    this.setProgress(0);
    $("#reciteTopText").textContent = "准备中…";
    $("#reciteBody").innerHTML = `<div class="recite-loading"><span class="spinner"></span>正在准备单词…</div>`;
  },

  cleanTranslation(text) {
    return String(text || "")
      .split(/\n+/)
      .map((line) => line.replace(POS_MARKERS, "").trim())
      .filter(Boolean)
      .join("\n");
  },

  frequency(rank) {
    const value = Number(rank) || 0;
    if (value > 0 && value <= 10000) return { label: "高", level: "high" };
    if (value > 0 && value <= 30000) return { label: "中", level: "medium" };
    return { label: "低", level: "low" };
  },

  metaHtml(item, includePos) {
    const tags = String(item.tag || "").split(/\s+/).filter(Boolean)
      .map((tag) => `<span class="recite-chip">${esc(TAG_LABELS[tag] || tag)}</span>`);
    if (!tags.length) tags.push(`<span class="recite-chip muted">无标签</span>`);
    const pos = includePos && this.showPos && item.pos
      ? `<span class="recite-chip pos">词性 ${esc(item.pos)}</span>`
      : "";
    const freq = this.frequency(item.rank);
    return `${tags.join("")}${pos}<span class="recite-chip freq-${freq.level}">词频 ${freq.label}</span>`;
  },

  renderQuestion(revealed) {
    const item = this.current();
    if (!item) {
      this.phase = "end";
      return this.renderEnd();
    }
    const total = this.queue.length;
    this.setProgress(((this.index + 1) / total) * 100);
    const roundLabel = this.remediation ? "查漏补缺" : this.randomMode ? "随机巩固" : "";
    $("#reciteTopText").textContent =
      `${roundLabel ? roundLabel + " · " : ""}第 ${this.index + 1} / ${total} 个`;

    const translation = this.cleanTranslation(item.translation) || "暂无释义";
    const posChip = this.showPos && item.pos
      ? `<span class="recite-chip pos">词性 ${esc(item.pos)}</span>`
      : "";
    const prompt = this.mode === "en"
      ? `<div class="recite-caption">看中文释义，回忆英文单词</div>
         <div class="recite-prompt recite-translation">${esc(translation)}</div>
         ${posChip ? `<div class="recite-meta">${posChip}</div>` : ""}`
      : `<div class="recite-caption">看英文单词，回忆中文释义</div>
         <div class="recite-prompt recite-word">${esc(item.word)}</div>
         ${item.phonetic ? `<div class="recite-prompt-phon">[${esc(item.phonetic)}]</div>` : ""}`;

    let answer = "";
    if (revealed) {
      const answerMain = this.mode === "en"
        ? `<div class="recite-answer-word">${esc(item.word)}</div>` +
          (item.phonetic ? `<div class="recite-answer-phon">[${esc(item.phonetic)}]</div>` : "")
        : `<div class="recite-answer-word recite-translation">${esc(translation)}</div>`;
      answer = `<div class="recite-answer">
        ${answerMain}
        <div class="recite-meta">${this.metaHtml(item, this.mode === "zh")}</div>
      </div>`;
    }

    let actions = "";
    if (!revealed) {
      actions = `<button class="recite-action" data-rec-act="forgot">我忘了</button>
                 <button class="recite-action primary" data-rec-act="remembered">我记得</button>`;
    } else if (this.lastAction === "forgot") {
      actions = `<button class="recite-action primary" data-rec-act="next">下一个</button>`;
    } else {
      actions = `<button class="recite-action bad" data-rec-act="wrong">记错了</button>
                 <button class="recite-action good" data-rec-act="correct">记对了</button>`;
    }

    $("#reciteBody").innerHTML = `
      <div class="recite-stage">${prompt}${answer}</div>
      <div class="recite-actions">${actions}</div>`;
  },

  renderReview() {
    const words = this.missedWords.slice();
    const dayMode = Boolean(this.summary && this.summary.day);
    const book = this.book();
    const rows = words.map((word) => {
      const key = String(word || "").toLowerCase();
      const entry = book && book.entries.find((item) => item && String(item.word || "").toLowerCase() === key);
      const display = entry ? entry.word : word;
      const translation = String((entry && entry.translation) || "").replace(/\n+/g, " ").trim();
      return `<div class="sheet-word wrong-word" data-wrong-word="${escAttr(display)}" data-wrong-from="review" role="button" tabindex="0">
        <b>${esc(display)}</b>
        ${translation ? `<span class="sheet-translation">${esc(translation)}</span>` : ""}
      </div>`;
    }).join("");
    this.setProgress(100);
    $("#reciteTopText").textContent = dayMode ? "今日未记住" : "未答对单词";
    $("#reciteBody").innerHTML = `
      <div class="recite-start recite-review">
        <div class="recite-kicker">${esc(this.bookName || "")} · ${dayMode ? "今天" : "本轮"}</div>
        <h2 class="recite-title">${dayMode ? `今天未记住 ${words.length} 个` : `未答对 ${words.length} 个`}</h2>
        <p class="recite-sub">${dayMode
          ? "今天所有轮次里还没记住的词"
          : this.remediation ? "这些词这一轮还没记住" : "打卡已经记录，可以针对这些词再记一遍"}</p>
        <div class="wrong-list">${rows || `<p class="recite-hint">没有未答对的单词</p>`}</div>
      </div>
      <div class="recite-actions">
        <button class="recite-action" data-rec-act="back">返回统计</button>
        <button class="recite-action primary" data-rec-act="remedy">查漏补缺</button>
      </div>`;
  },

  renderEnd() {
    if (this.checkin) return this.renderCheckinEnd();
    const book = this.book();
    const remaining = book ? book.entries.filter((entry) => entry && !entry.mastered).length : 0;
    const total = this.queue.length;
    const wrong = this.missedWords.length;
    const correct = Math.max(0, total - wrong);
    const rate = total ? Math.round((correct / total) * 100) : 100;
    this.setProgress(100);
    $("#reciteTopText").textContent = "本次统计";
    $("#reciteBody").innerHTML = `
      <div class="recite-end">
        <div class="recite-end-kicker">${esc(book ? book.name : "")} · 本轮完成</div>
        <h2>本次统计</h2>
        <p class="recite-end-sub">共 ${total} 个单词，未答对 ${wrong} 个（${100 - rate}%）</p>
        <div class="recite-stats">
          <div><b>${correct}</b><span>答对</span></div>
          <div><b>${wrong}</b><span>未答对</span></div>
          <div><b>${rate}%</b><span>正确率</span></div>
        </div>
        <p class="recite-statline">本轮记住 ${this.remembered} 个，剩余 ${remaining} 个未掌握</p>
      </div>
      <div class="recite-actions">
        <button class="recite-action" data-rec-act="exit">退出记词</button>
        <button class="recite-action primary" data-rec-act="again" ${remaining ? "" : "disabled"}>再来一轮</button>
      </div>`;
  },

  renderCheckinEnd() {
    const today = dateKey();
    const record = state.checkins[today] || { count: 0 };
    const dayMode = Boolean(this.summary && this.summary.day);
    const total = this.summary ? this.summary.total : this.queue.length;
    const wrong = this.missedWords.length;
    const correct = Math.max(0, total - wrong);
    const rate = total ? Math.round((correct / total) * 100) : 100;
    const missRate = total ? Math.round((wrong / total) * 100) : 0;
    const perfect = wrong === 0;
    const kicker = dayMode
      ? "今日打卡"
      : this.remediation ? "查漏补缺" : this.randomMode ? "随机巩固" : "打卡成功";
    this.setProgress(100);
    $("#reciteTopText").textContent = dayMode
      ? "今日统计"
      : this.remediation ? "查漏补缺" : "本次统计";
    const cards = dayMode
      ? `<div><b>${total}</b><span>今日词数</span></div>
         <div><b>${wrong}</b><span>未记住</span></div>
         <div><b>${rate}%</b><span>掌握率</span></div>`
      : `<div><b>${correct}</b><span>答对</span></div>
         <div><b>${wrong}</b><span>未答对</span></div>
         <div><b>${rate}%</b><span>正确率</span></div>`;
    const subtitle = dayMode
      ? `今天共记 ${total} 个单词，还有 ${wrong} 个没记住（${missRate}%）`
      : `共 ${total} 个单词，未答对 ${wrong} 个（${missRate}%）`;
    const link = perfect
      ? ""
      : `<button class="recite-link" data-rec-act="review">${dayMode ? "查看今天未记住的单词" : "查看本次未答对单词"}</button>`;
    const statline = dayMode
      ? (perfect ? "今天没有遗留的错词" : "点「查漏补缺」重记今天没记住的词")
      : this.remediation
        ? (wrong ? `本轮还剩 ${wrong} 个没记住` : "这一轮全部补上了")
        : `今天累计记词 ${record.count} 个`;
    $("#reciteBody").innerHTML = `
      <div class="recite-end checkin-end">
        <div class="recite-end-kicker">${kicker} · ${today} · ${esc(this.bookName || "")}</div>
        <h2>${dayMode ? "今日统计" : "本次统计"}</h2>
        <p class="recite-end-sub">${subtitle}</p>
        <div class="recite-stats">${cards}</div>
        ${link}
        <p class="recite-statline">${statline}</p>
      </div>
      <div class="recite-actions">
        ${perfect
          ? `<span class="recite-end-note">已全部掌握</span>`
          : `<button class="recite-action" data-rec-act="remedy">查漏补缺</button>`}
        ${this.summary
          ? `<button class="recite-action primary" data-rec-act="again">再记一轮</button>`
          : `<button class="recite-action primary" data-rec-act="exit">完成</button>`}
      </div>`;
  },

  finishCheckin() {
    if (!checkinEnabled()) return;
    if (this.checkinDone) return;
    this.checkinDone = true;
    const today = dateKey();
    if (this.remediation) {
      if (this.recoveredWords.length) clearCheckinWrong(this.recoveredWords);
      // Keep today's summary in step: only the words still missed remain.
      const record = state.checkins[today];
      if (record && record.last) {
        record.last = { ...record.last, wrong: [...this.missedWords], at: now() };
      }
      persist();
      this.changed = true;
      if (currentSettingsPage === "account") renderCheckinCard();
      return;
    }
    markCheckinSeen(this.book(), this.queue.map((item) => item.word));
    recordCheckin(this.queue.length, this.bookName);
    addCheckinWrong(this.bookName, this.missedWords);
    const record = state.checkins[today];
    if (record) {
      record.last = {
        total: this.queue.length,
        wrong: [...this.missedWords],
        book: this.bookName,
        mode: this.mode,
        at: now(),
      };
    }
    persist();
    this.changed = true;
    if (currentSettingsPage === "account") renderCheckinCard();
  },

  markMastered(word) {
    const book = this.book();
    if (!book) return;
    const key = String(word || "").toLowerCase();
    const target = book.entries.find((entry) => entry.word.toLowerCase() === key);
    if (!target || target.mastered) return;
    target.mastered = true;
    target.updated_at = now();
    book.updated_at = now();
    this.changed = true;
    persist();
    renderHeader();
    renderBookSelect();
    renderLibrary();
  },

  /* During random reinforcement a miss means the word is not actually
     remembered any more, so it drops back to the unmastered pool. */
  markUnmastered(word) {
    const book = this.book();
    if (!book) return;
    const key = String(word || "").toLowerCase();
    const target = book.entries.find((entry) => entry && String(entry.word || "").toLowerCase() === key);
    if (!target || !target.mastered) return;
    target.mastered = false;
    target.updated_at = now();
    book.updated_at = now();
    this.changed = true;
    persist();
    renderHeader();
    renderBookSelect();
    renderLibrary();
  },

  noteMissed() {
    const item = this.current();
    if (!item) return;
    const word = String(item.word || "").trim();
    const key = word.toLowerCase();
    if (key && !this.missedWords.includes(key)) this.missedWords.push(key);
    if (this.randomMode) this.markUnmastered(word);
  },

  noteRecovered(word) {
    if (!this.remediation) return;
    const key = String(word || "").trim().toLowerCase();
    if (key && !this.recoveredWords.includes(key)) this.recoveredWords.push(key);
  },

  /* Remediation round: replay only the words missed in the round that just
     ended, then show the statistics page again. */
  startRemediation() {
    const words = [...this.missedWords];
    if (!words.length) return;
    const book = this.book();
    if (!book) return;
    const entries = [];
    for (const word of words) {
      const key = String(word || "").toLowerCase();
      const entry = book.entries.find((item) => item && String(item.word || "").toLowerCase() === key);
      if (entry) entries.push(entry);
    }
    if (!entries.length) return;
    this.remediation = true;
    this.randomMode = false;
    this.summary = null;
    this.checkinDone = false;
    this.missedWords = [];
    this.recoveredWords = [];
    this.index = 0;
    this.remembered = 0;
    this.lastAction = "";
    this.phase = "loading";
    this.busy = true;
    const run = ++this.runId;
    this.renderLoading();
    Promise.all(entries.map((entry) => this.enrich(entry))).then((items) => {
      if (!this.open || run !== this.runId) return;
      this.busy = false;
      this.queue = items;
      this.index = 0;
      this.phase = "question";
      this.render();
    });
  },

  next() {
    this.index += 1;
    this.lastAction = "";
    if (this.index >= this.queue.length) {
      if (this.checkin) this.finishCheckin();
      this.phase = "end";
      this.render();
      return;
    }
    this.phase = "question";
    this.render();
  },

  action(act) {
    if (act === "exit") return this.close();
    if (act === "review") {
      this.phase = "review";
      return this.render();
    }
    if (act === "back") {
      this.phase = "end";
      return this.render();
    }
    if (act === "remedy") return this.startRemediation();
    if (act === "again" && this.summary) {
      this.summary = null;
      this.missedWords = [];
      this.recoveredWords = [];
      this.phase = "start";
      return this.render();
    }
    if (this.phase === "end") {
      if (act === "again") void this.begin(this.mode);
      return;
    }
    if (this.phase === "answer") {
      if (this.lastAction === "forgot" && act === "next") return this.next();
      if (this.lastAction === "remembered" && act === "wrong") {
        this.noteMissed();
        return this.next();
      }
      if (this.lastAction === "remembered" && act === "correct") {
        const item = this.current();
        if (item) {
          this.markMastered(item.word);
          this.noteRecovered(item.word);
        }
        this.remembered += 1;
        return this.next();
      }
      return;
    }
    if (this.phase !== "question") return;
    if (act === "remembered" || act === "forgot") {
      if (act === "forgot") this.noteMissed();
      this.lastAction = act;
      this.phase = "answer";
      this.render();
    }
  },
};

function openRecite() {
  Recite.openPanel();
}
function openRecite() {
  Recite.openPanel();
}

/* ------------------------------------------------------- wordbook attributes */
let attrsBookId = "";

function attrsBook() {
  return findBook(attrsBookId) || currentBook();
}

function openBookAttrs() {
  const book = currentBook();
  if (!book) return;
  attrsBookId = book.id || book.name;
  renderBookAttrs();
  $("#attrConfirm").classList.add("hidden");
  $("#bookAttrs").classList.remove("hidden");
  document.body.classList.add("attrs-open");
  playSettingsAnimation($("#bookAttrs"), "page-enter");
}

function closeBookAttrs() {
  $("#bookAttrs").classList.add("hidden");
  $("#attrConfirm").classList.add("hidden");
  document.body.classList.remove("attrs-open");
  attrsBookId = "";
}

function collectBookTags(book) {
  const counts = new Map();
  let untagged = 0;
  for (const entry of book.entries) {
    const tags = [...new Set(String(entry.tag || "").split(/\s+/).filter(Boolean))];
    if (!tags.length) {
      untagged += 1;
      continue;
    }
    for (const tag of tags) counts.set(tag, (counts.get(tag) || 0) + 1);
  }
  const total = book.entries.length;
  return {
    total,
    untagged,
    tags: [...counts.entries()]
      .map(([tag, count]) => ({ tag, count, percent: total ? (count / total) * 100 : 0 }))
      .sort((a, b) => b.count - a.count || a.tag.localeCompare(b.tag)),
  };
}

function renderBookAttrs() {
  const book = attrsBook();
  if (!book) return;
  const total = book.entries.length;
  const mastered = book.entries.filter((entry) => entry.mastered).length;
  const percent = total ? Math.round((mastered / total) * 100) : 0;
  const { tags, untagged } = collectBookTags(book);
  const tagCards = tags.map(({ tag, count, percent: share }) => {
    const label = TAG_LABELS[tag] || tag.toUpperCase();
    return `<div class="attr-tag" data-attr-tag="${escAttr(tag)}">
      <div class="attr-tag-main">
        <b>${esc(label)}</b>
        <span class="attr-tag-meta">${esc(tag)} · ${count.toLocaleString()} 词 · ${share.toFixed(1)}%</span>
      </div>
      <button class="attr-tag-del" data-delete-tag="${escAttr(tag)}"
        aria-label="删除所有${escAttr(label)}标签的单词">×</button>
    </div>`;
  }).join("");
  $("#attrsBody").innerHTML = `
    <div class="attrs-hero">
      <div class="attrs-pie" style="background: conic-gradient(var(--accent) 0 ${percent}%, #e2e8f0 ${percent}% 100%)">
        <div class="attrs-pie-center"><b>${percent}%</b><span>已掌握</span></div>
      </div>
      <div class="attrs-summary">
        <b>${esc(book.name)}</b>
        <span>共 ${total.toLocaleString()} 词</span>
        <span>已掌握 ${mastered.toLocaleString()} · 未掌握 ${(total - mastered).toLocaleString()}</span>
      </div>
    </div>
    <h3 class="attrs-section">标签分布</h3>
    <div class="attrs-tags">
      ${tagCards || `<p class="attrs-empty">这个词库还没有任何标签</p>`}
      ${untagged ? `<div class="attr-tag is-muted">
        <div class="attr-tag-main"><b>无标签</b>
          <span class="attr-tag-meta">${untagged.toLocaleString()} 词 · ${(untagged / total * 100).toFixed(1)}%</span>
        </div>
      </div>` : ""}
    </div>
    <p class="attrs-hint">点标签右侧的红色 × 可删除本词库中所有带该标签的单词；删除前会再次确认。</p>`;
}

function showAttrConfirm(tag, card) {
  const book = attrsBook();
  if (!book) return;
  const count = book.entries.filter((entry) =>
    String(entry.tag || "").split(/\s+/).includes(tag)).length;
  if (!count) return toast("这个词库没有带该标签的单词");
  const label = TAG_LABELS[tag] || tag.toUpperCase();
  const confirm = $("#attrConfirm");
  confirm.innerHTML = `<div class="attr-confirm-card">
    <div class="attr-warn">!</div>
    <h3>删除 ${count.toLocaleString()} 个单词？</h3>
    <p>将删除「${esc(book.name)}」中所有带「${esc(label)}」标签的单词，其他单词不受影响。此操作不可撤销。</p>
    <div class="row" style="margin-top:16px">
      <button class="btn grow" id="attrCancel">取消</button>
      <button class="btn danger grow" id="attrConfirmDelete">删除</button>
    </div>
  </div>`;
  confirm.classList.remove("hidden");
  $("#attrCancel").addEventListener("click", () => confirm.classList.add("hidden"));
  $("#attrConfirmDelete").addEventListener("click", () => {
    confirm.classList.add("hidden");
    void deleteTagWords(book, tag, card);
  });
}

async function deleteTagWords(book, tag, card) {
  if (!book) return;
  const label = TAG_LABELS[tag] || tag.toUpperCase();
  const total = book.entries.length;
  if (card) {
    card.classList.add("is-deleting");
    const button = card.querySelector("[data-delete-tag]");
    if (button) {
      button.disabled = true;
      button.innerHTML = `<span class="attr-spin" aria-hidden="true"></span>`;
    }
    const meta = card.querySelector(".attr-tag-meta");
    if (meta) meta.textContent = `删除中 0 / ${total.toLocaleString()}`;
  }
  const keep = [];
  let removed = 0;
  for (let index = 0; index < book.entries.length; index += 250) {
    const slice = book.entries.slice(index, index + 250);
    for (const entry of slice) {
      if (String(entry.tag || "").split(/\s+/).includes(tag)) removed += 1;
      else keep.push(entry);
    }
    if (card) {
      const meta = card.querySelector(".attr-tag-meta");
      if (meta) meta.textContent = `删除中 ${Math.min(index + 250, total).toLocaleString()} / ${total.toLocaleString()}`;
    }
    // Yield so the spinner/progress can paint on large books.
    await new Promise((resolve) => setTimeout(resolve, 16));
  }
  book.entries = keep;
  book.updated_at = now();
  persist();
  renderHeader();
  renderShelf();
  if (libraryView === "detail" && isCurrentBook(book)) renderLibrary();
  renderBookAttrs();
  toast(`已删除 ${removed.toLocaleString()} 个「${label}」标签单词`);
}

/* Split the current wordbook: every unmastered word moves to a new book and
   the original keeps only the mastered words. */
async function splitUnmasteredBook() {
  const book = currentBook();
  if (!book) return;
  const unmastered = book.entries.filter((entry) => !entry.mastered);
  if (!unmastered.length) return toast("当前词库没有未掌握单词");
  const name = uniqueBookName(`${book.name} · 未掌握`);
  const keep = book.entries.length - unmastered.length;
  const confirmed = await confirmAction(
    "拆分未掌握单词",
    `将把 ${unmastered.length} 个未掌握单词移动到新词库「${name}」，` +
      `原词库「${book.name}」只保留 ${keep} 个已掌握单词。`
  );
  if (!confirmed) return;
  const splitBook = createBook(name);
  splitBook.entries = unmastered.map((entry) => ({ ...entry, mastered: false }));
  splitBook.created_at = now();
  splitBook.updated_at = splitBook.created_at;
  state.books.push(splitBook);
  book.entries = book.entries.filter((entry) => entry.mastered);
  invalidateBookIndex(book);
  book.updated_at = now();
  setCurrentBook(splitBook);
  const filter = $("#libFilter");
  if (filter) filter.value = "";
  const onlyUnmastered = $("#onlyUnmastered");
  if (onlyUnmastered) onlyUnmastered.checked = false;
  persist();
  renderHeader();
  renderShelf();
  openBookDetail(splitBook.id);
  toast(`已拆分 ${unmastered.length} 个未掌握单词到「${name}」`);
}

/* A big exam wordbook can hold 8,000+ entries.  Building that many DOM rows
   at once freezes the WebView for seconds, so the list is rendered in small
   batches: the first batch appears immediately and another one is appended
   when the user scrolls near the bottom. */
const LIBRARY_PAGE_SIZE = 80;
let libraryRows = [];
let libraryRendered = 0;

function libraryItemHtml(entry) {
  return `
    <div class="lib-item">
      <button class="lib-toggle ${entry.mastered ? "mastered" : ""}" data-toggle-master="${escAttr(entry.word)}"
        aria-label="${entry.mastered ? "取消掌握" : "标记掌握"}">✓</button>
      <div class="main" data-open-lib="${escAttr(entry.word)}">
        <div class="word">${esc(entry.word)}${entry.phonetic ? `<span class="phon">[${esc(entry.phonetic)}]</span>` : ""}</div>
        <div class="translation">${esc(String(entry.translation || "").replace(/\n/g, " ")) || '<span class="no-gloss">（无释义）</span>'}</div>
      </div>
      <button class="btn tiny ghost icon-del" data-delete-word="${escAttr(entry.word)}" aria-label="删除">×</button>
    </div>`;
}

function appendLibraryRows(count) {
  const list = $("#libList");
  if (!list || libraryRendered >= libraryRows.length) return;
  const slice = libraryRows.slice(libraryRendered, libraryRendered + count);
  if (!slice.length) return;
  const more = $("#libMore");
  if (more) more.remove();
  list.insertAdjacentHTML("beforeend", slice.map(libraryItemHtml).join(""));
  libraryRendered += slice.length;
  if (libraryRendered < libraryRows.length) {
    list.insertAdjacentHTML("beforeend", `
      <div class="lib-more" id="libMore">
        <span>已显示 ${libraryRendered.toLocaleString()} / ${libraryRows.length.toLocaleString()} 词</span>
        <button class="btn small" id="libMoreBtn">再加载 ${Math.min(count, libraryRows.length - libraryRendered)} 个</button>
      </div>`);
  }
}

function maybeLoadMoreLibrary() {
  const list = $("#libList");
  if (!list || libraryRendered >= libraryRows.length) return;
  if (list.scrollTop + list.clientHeight >= list.scrollHeight - 260) {
    appendLibraryRows(LIBRARY_PAGE_SIZE);
  }
}

function renderLibrary() {
  const book = currentBook();
  if (!book) return;
  const list = $("#libList");
  // Re-rendering happens for many reasons (a sync round finishing, a mastery
  // toggle, the filter) and must never throw the reader back to the top.
  const keepScroll = list ? list.scrollTop : 0;
  const keepRows = libraryRendered;
  renderBookSelect();
  const filter = ($("#libFilter").value || "").trim().toLowerCase();
  const onlyUnmastered = $("#onlyUnmastered").checked;
  let entries = book.entries.filter((entry) => {
    if (onlyUnmastered && entry.mastered) return false;
    if (!filter) return true;
    return entry.word.toLowerCase().includes(filter) ||
      String(entry.translation || "").toLowerCase().includes(filter);
  });
  entries = entries.slice().sort((a, b) => String(b.added_at || "").localeCompare(String(a.added_at || "")));
  libraryRows = entries;
  libraryRendered = 0;
  if (!list) return;
  if (!entries.length) {
    list.innerHTML = `<div class="empty-block">${book.entries.length
      ? "没有符合条件的单词"
      : "词库还是空的：去查词、AI 翻译或识别页里添加吧"}</div>`;
    return;
  }
  list.innerHTML = "";
  appendLibraryRows(Math.max(LIBRARY_PAGE_SIZE, keepRows));
  if (list && keepScroll) list.scrollTop = keepScroll;
}

/* ------------------------------------------------------------------ settings */
function commitProviderFields() {
  const key = state.settings.ai.active;
  const provider = state.settings.ai.providers[key];
  if (!provider) return;
  provider.chat = $("#aiChat").value.trim();
  provider.models = $("#aiModels").value.trim();
  provider.key = $("#aiKey").value.trim();
  persist();
}

function fillSettingsForm() {
  const ocr = state.settings.ocr;
  $("#ocrAppId").value = ocr.appId || "";
  $("#ocrApiKey").value = ocr.apiKey || "";
  $("#ocrSecret").value = ocr.secretKey || "";
  $("#ocrLocalToggle").checked = useLocalOcr();
  renderOcrEngineLabel();
  const provider = activeProvider();
  $("#aiChat").value = provider.chat || "";
  $("#aiModels").value = provider.models || "";
  $("#aiKey").value = provider.key || "";
  $("#settingFilterStopwords").checked = !!state.settings.filterStopwords;
  $("#filterStopwords").checked = !!state.settings.filterStopwords;
  if (dictMeta) {
    $("#dictInfo").textContent =
      `离线词典 ${dictMeta.entries.toLocaleString()} 词 · 覆盖中高考/四六级/考研/托福/雅思/GRE 与高频词`;
    const badge = $("#dictBadge");
    if (badge) badge.textContent = `离线词典 ${dictMeta.entries.toLocaleString()} 词`;
    const aboutDict = $("#aboutDict");
    if (aboutDict) aboutDict.textContent = `${dictMeta.entries.toLocaleString()} 词`;
  }
  const aboutVersion = $("#aboutVersion");
  if (aboutVersion) aboutVersion.textContent = APP_VERSION;
  renderCloudDictInfo();
  renderSettingsAiPage();
}

function resetAiFields() {
  const defaults = AI_DEFAULTS[state.settings.ai.active];
  if (!defaults) {
    toast("该服务商没有内置默认地址");
    return;
  }
  $("#aiChat").value = defaults.chat;
  $("#aiModels").value = defaults.models;
  if (!state.settings.ai.providers[state.settings.ai.active].key) {
    $("#aiKey").value = "";
  }
  $("#aiTestStatus").textContent = "已恢复默认地址（API Key 不变）";
}

async function fetchModels(provider) {
  const url = resolveModelsUrl(provider);
  if (!url) throw new Error("模型目录地址为空");
  const chat = String(provider.chat || "");
  const local = /^https?:\/\/(127\.0\.0\.1|localhost)([:/]|$)/i.test(chat);
  const publicCatalog = /opencode\.ai/i.test(chat);
  if (!String(provider.key || "").trim() && !local && !publicCatalog) {
    throw new Error("还没有填写 API Key，请先在「设置 → AI 翻译」里填写");
  }
  const headers = aiHeaders(provider);
  delete headers["Content-Type"];
  const response = await httpRequest("GET", url, headers, "");
  if (response.status >= 400) {
    let detail = "";
    try {
      const parsed = JSON.parse(response.body);
      detail = (parsed.error && (parsed.error.message || parsed.error.type)) || parsed.message || "";
    } catch (error) { /* keep the fallback below */ }
    if (!detail) {
      detail = String(response.body || "").replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim().slice(0, 120);
    }
    throw new Error(`HTTP ${response.status}${detail ? "：" + detail : ""}`);
  }
  let data;
  try {
    data = JSON.parse(response.body);
  } catch (error) {
    throw new Error(`模型目录返回的不是 JSON（HTTP ${response.status}）`);
  }
  const raw = Array.isArray(data) ? data : data.data || [];
  const list = [];
  const bases = {};
  for (const item of raw) {
    if (typeof item === "string") {
      list.push(item);
      continue;
    }
    if (!item || !item.id) continue;
    const api = item.api;
    if (api && typeof api === "object" && Object.keys(api).length) {
      const chat = api["chat-completions"] || api["chat_completions"];
      if (!chat) continue;
      if (chat.base_url) bases[item.id] = String(chat.base_url);
    }
    list.push(String(item.id));
  }
  return { list: list.sort(), bases };
}

async function testAiConnection() {
  const status = $("#aiTestStatus");
  const button = $("#testAi");
  commitProviderFields();
  const provider = clone(activeProvider());
  provider.chat = $("#aiChat").value.trim();
  provider.models = $("#aiModels").value.trim();
  provider.key = $("#aiKey").value.trim();
  if (!provider.chat) {
    toast("先填写 Chat 地址");
    return;
  }
  setBusy(button, true, "连接中…");
  status.textContent = "";
  try {
    const result = await fetchModels(provider);
    const target = state.settings.ai.providers[state.settings.ai.active];
    target.modelList = result.list;
    if (Object.keys(result.bases).length) target.bases = result.bases;
    if (!target.model && result.list.length) target.model = result.list[0];
    persist();
    status.textContent = `连接成功，共 ${result.list.length} 个模型`;
    updateAiSummary();
    renderSettingsAiPage();
    toast("模型列表已更新");
  } catch (error) {
    status.textContent = "失败：" + aiErrorText(error);
  } finally {
    setBusy(button, false);
  }
}

async function testOcrAuth() {
  const status = $("#ocrTestStatus");
  const button = $("#testOcr");
  const saved = state.settings.ocr;
  state.settings.ocr = {
    ...state.settings.ocr,
    appId: $("#ocrAppId").value.trim(),
    apiKey: $("#ocrApiKey").value.trim(),
    secretKey: $("#ocrSecret").value.trim(),
  };
  setBusy(button, true, "鉴权中…");
  status.textContent = "";
  try {
    await ocrAccessToken(true);
    status.textContent = "鉴权成功，可以开始识别";
    toast("百度 OCR 鉴权成功");
  } catch (error) {
    status.textContent = "失败：" + (error.message || error);
  } finally {
    state.settings.ocr = saved;
    setBusy(button, false);
  }
}

function saveSettings() {
  commitProviderFields();
  state.settings.ocr = {
    ...state.settings.ocr,
    localEnabled: $("#ocrLocalToggle").checked,
    appId: $("#ocrAppId").value.trim(),
    apiKey: $("#ocrApiKey").value.trim(),
    secretKey: $("#ocrSecret").value.trim(),
  };
  // Keys may have changed; drop the cached Baidu token so the next call
  // authenticates with the new credentials instead of the old account.
  ocrSession.token = "";
  ocrSession.expires = 0;
  state.settings.filterStopwords = $("#settingFilterStopwords").checked;
  $("#filterStopwords").checked = state.settings.filterStopwords;
  persist();
  updateAiSummary();
  renderSettingsAiPage();
  renderHeader();
  renderOcrEngineLabel();
  showSettingsHome();
  toast("设置已保存");
}


/* ------------------------------------------------------------ internet sync */
const SYNC_DEBOUNCE_MS = 900;
const SYNC_PERIOD_MS = 180000;
let syncTimer = null;
let syncPeriodic = null;
let profilePeriodic = null;
let syncRetryTimer = null;
let syncRetryDelay = 20000;
let syncBusy = false;
let syncAgain = false;

function syncReady() {
  return !!(state.sync.enabled && state.sync.token && state.sync.server);
}

function syncConfigured() {
  return !!(state.sync.token && state.sync.server);
}

function syncBase() {
  return String(cloudServer || state.sync.server || "").replace(/\/+$/, "");
}

async function syncHttp(server, method, path, body, token) {
  const headers = { Accept: "application/json" };
  if (token) headers.Authorization = "Bearer " + token;
  let payload = "";
  if (body != null) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  const response = await httpRequest(method, String(server).replace(/\/+$/, "") + path, headers, payload);
  let data = {};
  if (response.body) {
    try {
      data = JSON.parse(response.body);
    } catch (error) {
      throw new Error("服务器返回了非 JSON 内容");
    }
  }
  if (response.status === 401 && token) {
    handleAuthExpired();
    throw new Error((data && data.error) || "登录已失效，请重新登录");
  }
  if (response.status >= 400) throw new Error((data && data.error) || ("HTTP " + response.status));
  return data || {};
}

function syncEntryPayload(entry) {
  return {
    word: String(entry.word || ""),
    phonetic: String(entry.phonetic || ""),
    translation: String(entry.translation || ""),
    definition: String(entry.definition || ""),
    tag: String(entry.tag || ""),
    source: String(entry.source || ""),
    note: String(entry.note || ""),
    added_at: String(entry.added_at || ""),
    updated_at: String(entry.updated_at || entry.added_at || now()),
    mastered: !!entry.mastered,
  };
}

function syncFingerprint(payload) {
  const text = JSON.stringify([
    payload.word, payload.phonetic, payload.translation, payload.definition,
    payload.tag, payload.source, payload.note, payload.added_at, !!payload.mastered,
  ]);
  let hash = 0x811c9dc5;
  for (let index = 0; index < text.length; index += 1) {
    hash ^= text.charCodeAt(index);
    hash = (hash * 0x01000193) >>> 0;
  }
  return (hash >>> 0).toString(16).padStart(8, "0");
}

function syncAvatarFingerprint(avatar) {
  const text = String(avatar || "");
  let hash = 0x811c9dc5;
  for (let index = 0; index < text.length; index += 1) {
    hash ^= text.charCodeAt(index);
    hash = (hash * 0x01000193) >>> 0;
  }
  return (hash >>> 0).toString(16).padStart(8, "0");
}

function collectSyncChanges() {
  const previousSnapshot = state.sync.snapshot && typeof state.sync.snapshot === "object"
    ? state.sync.snapshot : {};
  const previous = previousSnapshot.books || {};
  const books = state.books || [];
  const currentIds = new Set(books.map((book) => book.id));
  const bookRows = [];
  const entryRows = [];
  const snapshot = { books: {} };
  const stamp = now();
  let profile = null;
  const account = state.account;
  if (account) {
    const avatar = String(account.avatar || "");
    const updatedAt = String(account.avatarUpdatedAt || account.updated_at || stamp);
    const fingerprint = syncAvatarFingerprint(avatar);
    const previousProfile = previousSnapshot.profile && typeof previousSnapshot.profile === "object"
      ? previousSnapshot.profile : null;
    if (!previousProfile || previousProfile.fingerprint !== fingerprint) {
      if (previousProfile || avatar) profile = { avatar, updated_at: updatedAt };
    }
    snapshot.profile = { fingerprint, updatedAt };
  } else if (previousSnapshot.profile) {
    snapshot.profile = previousSnapshot.profile;
  }
  for (const book of books) {
    const prev = previous[book.id] && typeof previous[book.id] === "object" ? previous[book.id] : {};
    const prevEntries = prev.entries && typeof prev.entries === "object" ? prev.entries : {};
    if (!prev.name || prev.name !== book.name) {
      bookRows.push({ id: book.id, name: book.name, deleted: false, updated_at: stamp });
    }
    const entries = {};
    for (const entry of book.entries) {
      const key = String(entry.word).toLowerCase();
      const payload = syncEntryPayload(entry);
      const fingerprint = syncFingerprint(payload);
      entries[key] = fingerprint;
      if (prevEntries[key] === fingerprint) continue;
      entryRows.push({
        book_id: book.id,
        word: entry.word,
        deleted: false,
        updated_at: entry.updated_at || stamp,
        payload,
      });
    }
    for (const key of Object.keys(prevEntries)) {
      if (key in entries) continue;
      entryRows.push({ book_id: book.id, word: key, deleted: true, updated_at: stamp, payload: null });
    }
    snapshot.books[book.id] = { name: book.name, entries };
  }
  for (const [bookId, prev] of Object.entries(previous)) {
    if (currentIds.has(bookId)) continue;
    bookRows.push({
      id: bookId,
      name: (prev && prev.name) || "",
      deleted: true,
      updated_at: stamp,
    });
  }
  return {
    books: bookRows,
    entries: entryRows,
    profile,
    snapshot,
    count: bookRows.length + entryRows.length + (profile ? 1 : 0),
  };
}

function uniqueBookName(base) {
  const clean = String(base || "云端词库").trim() || "云端词库";
  if (!state.books.some((book) => book.name === clean)) return clean;
  let index = 2;
  while (state.books.some((book) => book.name === `${clean} (${index})`)) index += 1;
  return `${clean} (${index})`;
}

function applySyncChanges(changes, cursor) {
  const initial = !(Number(state.sync.cursor) || 0);
  const byId = new Map(state.books.map((book) => [book.id, book]));
  if (!state.sync.snapshot || typeof state.sync.snapshot !== "object") state.sync.snapshot = {};
  if (!state.sync.snapshot.books || typeof state.sync.snapshot.books !== "object") state.sync.snapshot.books = {};
  const snapBooks = state.sync.snapshot.books;
  let structural = false;
  let touched = false;

  let accountChanged = false;
  for (const change of changes) {
    if (!change || typeof change !== "object") continue;
    if (change.type === "profile") {
      const avatar = String(change.avatar || "");
      const incoming = String(change.updated_at || "");
      state.sync.remoteAvatar = avatar;
      state.sync.remoteAvatarUpdatedAt = incoming;
      if (state.account) {
        const localAt = String(state.account.avatarUpdatedAt || state.account.updated_at || "");
        const adopt = !!avatar && !state.account.avatar;
        if (adopt || incoming > localAt) {
          if (state.account.avatar !== avatar) {
            applyRemoteAvatar(avatar, incoming);
            accountChanged = true;
          }
          state.sync.snapshot.profile = {
            fingerprint: syncAvatarFingerprint(avatar),
            updatedAt: incoming,
          };
        }
      }
      continue;
    }
    if (change.type === "book") {
      const bookId = String(change.id || "");
      if (!bookId) continue;
      let book = byId.get(bookId);
      if (change.deleted) {
        if (book) {
          const wasCurrent = isCurrentBook(book);
          state.books = state.books.filter((item) => item !== book);
          byId.delete(bookId);
          if (wasCurrent) setCurrentBook(state.books[0] || null);
          structural = true;
        }
        delete snapBooks[bookId];
        continue;
      }
      const name = String(change.name || "").trim();
      if (!book) {
        let candidate = initial && name ? state.books.find((item) => item.name === name) : null;
        if (candidate) {
          const previousId = candidate.id;
          candidate.id = bookId;
          if (state.currentId === previousId) state.currentId = bookId;
          book = candidate;
        } else {
          book = createBook(uniqueBookName(name || "云端词库"));
          book.id = bookId;
          state.books.push(book);
          structural = true;
        }
        byId.set(bookId, book);
        snapBooks[bookId] = { name: book.name, entries: {} };
      } else if (name && book.name !== name) {
        const incomingStamp = normalizeStamp(change.updated_at);
        const localStamp = normalizeStamp(book.updated_at);
        if (incomingStamp && localStamp && incomingStamp < localStamp) continue;
        const collision = state.books.some((item) => item !== book && item.name === name);
        const nextName = collision ? uniqueBookName(name) : name;
        const wasCurrent = isCurrentBook(book);
        book.name = nextName;
        if (wasCurrent) setCurrentBook(book);
        book.updated_at = incomingStamp || book.updated_at;
        structural = true;
      }
      continue;
    }

    if (change.type !== "entry") continue;
    const book = byId.get(String(change.book_id || ""));
    if (!book) continue;
    const word = String(change.word || "").trim();
    if (!word) continue;
    const key = word.toLowerCase();
    const local = book.entries.find((entry) => String(entry.word).toLowerCase() === key);
    const incoming = safeStamp(change.updated_at);
    if (local && normalizeStamp(local.updated_at) > incoming) continue;
    let record = snapBooks[change.book_id];
    if (!record || typeof record !== "object") {
      record = snapBooks[change.book_id] = { name: book.name, entries: {} };
    }
    if (!record.entries || typeof record.entries !== "object") record.entries = {};
    if (change.deleted) {
      if (local) {
        book.entries = book.entries.filter((entry) => entry !== local);
        invalidateBookIndex(book);
        book.updated_at = now();
        touched = true;
      }
      delete record.entries[key];
      continue;
    }
    const payload = change.payload;
    if (!payload || typeof payload !== "object") continue;
    const entry = {
      word: String(payload.word || word),
      phonetic: String(payload.phonetic || ""),
      translation: String(payload.translation || ""),
      definition: String(payload.definition || ""),
      tag: String(payload.tag || ""),
      source: String(payload.source || "同步"),
      note: String(payload.note || ""),
      added_at: safeStamp(payload.added_at, payload.updated_at),
      updated_at: safeStamp(incoming, payload.updated_at),
      mastered: !!payload.mastered,
    };
    if (local) Object.assign(local, entry);
    else {
      book.entries.push(entry);
      invalidateBookIndex(book);
    }
    book.updated_at = now();
    touched = true;
    record.entries[key] = syncFingerprint(syncEntryPayload(entry));
  }

  if (!state.books.length) state.books.push(createBook("默认词库"));
  if (!state.books.some((book) => book.id === state.currentId)) setCurrentBook(state.books[0]);
  state.sync.cursor = Math.max(Number(state.sync.cursor) || 0, Number(cursor) || 0);
  state.sync.lastSync = now();
  persist(true);
  if (touched || structural) {
    renderHeader();
    renderBookSelect();
    renderLibrary();
  }
  if (accountChanged && isLoggedIn()) renderAccountPanel();
  updateSyncSummary();
}

async function syncPullApply() {
  let since = Number(state.sync.cursor) || 0;
  const changes = [];
  for (let page = 0; page < 100; page += 1) {
    const data = await syncHttp(syncBase(), "GET", `/api/v1/sync/pull?since=${since}&limit=300`, null, state.sync.token);
    const batch = Array.isArray(data.changes) ? data.changes : [];
    changes.push(...batch);
    since = Math.max(since, Number(data.rev) || since);
    if (!data.has_more || !batch.length) break;
  }
  applySyncChanges(changes, since);
}

const SYNC_PUSH_CHUNK = 4000;

async function syncPushNow() {
  if (!syncReady()) return null;
  const changes = collectSyncChanges();
  if (!changes.count) return null;
  const previousSnapshot = state.sync.snapshot;
  setSyncStatus(`正在上传 ${changes.count} 项改动…`);
  const books = Array.isArray(changes.books) ? changes.books : [];
  const entries = Array.isArray(changes.entries) ? changes.entries : [];
  const profile = changes.profile || null;
  const payloads = [];
  if (books.length || profile) {
    payloads.push({ books, entries: [], profile });
  }
  for (let index = 0; index < entries.length; index += SYNC_PUSH_CHUNK) {
    payloads.push({
      books: [],
      entries: entries.slice(index, index + SYNC_PUSH_CHUNK),
      profile: null,
    });
  }
  if (!payloads.length) return null;
  let acceptedEntries = 0;
  let lastResponse = null;
  for (const payload of payloads) {
    lastResponse = await syncHttp(
      syncBase(),
      "POST",
      "/api/v1/sync/push",
      {
        device_id: state.sync.deviceId,
        books: payload.books,
        entries: payload.entries,
        ...(payload.profile ? { profile: payload.profile } : {}),
      },
      state.sync.token
    );
    const accepted = lastResponse && lastResponse.accepted;
    if (accepted && typeof accepted.entries === "number") {
      acceptedEntries += accepted.entries;
    }
  }
  state.sync.snapshot = changes.snapshot;
  state.sync.lastSync = now();
  persist(true);
  updateSyncSummary();
  setSyncStatus(`已上传 ${changes.count} 项改动`);
  // An empty accepted count with rows sent means the server dropped them
  // (e.g. empty word keys).  Keep them pending instead of losing them.
  const dropped = entries.length > 0 && lastResponse && lastResponse.accepted &&
    acceptedEntries + (lastResponse.accepted.books || 0) + (lastResponse.accepted.profile || 0) === 0;
  if (dropped) {
    console.warn("server accepted none of the pushed rows; will retry");
    state.sync.snapshot = previousSnapshot || changes.snapshot;
    syncAgain = true;
  }
  if (collectSyncChanges().count) syncAgain = true;
  return lastResponse;
}

function scheduleSyncRetry() {
  if (!syncReady()) return;
  clearTimeout(syncRetryTimer);
  syncRetryTimer = setTimeout(() => syncCycle(true), syncRetryDelay);
  syncRetryDelay = Math.min(syncRetryDelay * 2, 300000);
}

function scheduleSyncUpload() {
  if (!syncReady()) return;
  if (syncBusy) {
    // A push/pull is in flight: remember to run again when it finishes.
    syncAgain = true;
    return;
  }
  clearTimeout(syncTimer);
  syncTimer = setTimeout(() => {
    if (!syncReady() || syncBusy) return;
    syncCycle(false);
  }, SYNC_DEBOUNCE_MS);
}

function startSyncPeriodic() {
  clearInterval(syncPeriodic);
  if (!syncReady()) return;
  syncPeriodic = setInterval(() => syncCycle(true), SYNC_PERIOD_MS);
}

function stopSyncPeriodic() {
  clearInterval(syncPeriodic);
  syncPeriodic = null;
  clearInterval(profilePeriodic);
  profilePeriodic = null;
  clearTimeout(syncTimer);
  clearTimeout(syncRetryTimer);
}

function startProfilePeriodic() {
  clearInterval(profilePeriodic);
  if (!state.sync.token) return;
  profilePeriodic = setInterval(() => refreshProfileFromCloud(), 180000);
}

async function syncCycle(withPull) {
  if (!syncReady()) {
    updateSyncSummary();
    return;
  }
  if (syncBusy) {
    syncAgain = true;
    return;
  }
  syncBusy = true;
  try {
    if (withPull) {
      setSyncStatus("正在检查云端改动…");
      await syncPullApply();
    }
    await syncPushNow();
    syncRetryDelay = 20000;
    clearTimeout(syncRetryTimer);
    setSyncStatus(state.sync.lastSync ? `已同步 · ${state.sync.lastSync}` : "已同步");
  } catch (error) {
    console.warn("sync failed", error);
    setSyncStatus("同步失败：" + (error.message || error));
    scheduleSyncRetry();
  } finally {
    syncBusy = false;
    updateSyncSummary();
    if (syncAgain) {
      syncAgain = false;
      setTimeout(() => syncCycle(true), 50);
    }
  }
}

function updateSyncSummary() {
  const summary = $("#syncSummaryRow");
  if (!summary) return;
  if (!state.sync.server) summary.textContent = "未配置";
  else if (!state.sync.token) summary.textContent = "未连接";
  else if (!state.sync.enabled) summary.textContent = "已连接 · 未开启";
  else summary.textContent = state.sync.lastSync
    ? `已开启 · ${state.sync.lastSync.slice(5, 16)}`
    : "已开启";
}

function setSyncStatus(message) {
  const status = $("#syncStatus");
  if (status) status.textContent = message;
  const last = $("#syncLastLabel");
  if (last) last.textContent = state.sync.lastSync || "从未同步";
  updateSyncSummary();
}

function renderSyncPage() {
  if (!$("#syncStatus")) return;
  const sync = state.sync;
  $("#syncServerLabel").textContent = cloudFallback
    ? "101.201.154.91（备用）"
    : "api.stushark.cn（内置）";
  $("#syncAccountLabel").textContent = state.account ? state.account.username : "未登录";
  $("#syncLastLabel").textContent = sync.lastSync || "从未同步";
  $("#syncEnabled").checked = !!sync.enabled;
  $("#syncEnabled").disabled = !sync.token;
  $("#syncNow").disabled = !(sync.token && sync.enabled);
  setSyncStatus(syncBusy ? "同步中…" : sync.enabled ? "已开启" : sync.token ? "已登录 · 同步未开启" : "未登录");
}

function setSyncEnabled(enabled) {
  if (enabled && !syncConfigured()) {
    toast("请先在「账户」页登录云端账号");
    renderSyncPage();
    return;
  }
  state.sync.enabled = !!enabled;
  persist();
  if (state.sync.enabled) {
    startSyncPeriodic();
    setSyncStatus("已开启，开始同步…");
    syncCycle(true);
  } else {
    stopSyncPeriodic();
    setSyncStatus("同步已关闭");
  }
  updateSyncSummary();
  renderSyncPage();
}

/* --------------------------------------------------------- settings & account */
const SETTINGS_PAGES = {
  account: "账户",
  sync: "互联网数据同步",
  ai: "AI 翻译",
  ocr: "识别 OCR",
  general: "通用",
  admin: "管理员",
  about: "关于",
};

/* Which settings page is open; the administrator sub-pages need it for the
   back button, because there the header arrow returns to the admin home. */
let currentSettingsPage = "";


function isLoggedIn() {
  return Boolean(state.account && state.sync && state.sync.token && state.session && state.session.at);
}

let accountMode = "login";

function settingsDetailOpen() {
  const detail = $("#settingsDetail");
  return Boolean(detail) && !detail.classList.contains("hidden");
}

function playSettingsAnimation(node, className) {
  if (!node) return;
  node.classList.remove(className);
  void node.offsetWidth;
  node.classList.add(className);
  const clear = () => node.classList.remove(className);
  // Child animations (chrome fade, content rise) bubble; only the node's own
  // animation should end the class, or a fast child would cut a slower one.
  const onEnd = (event) => {
    if (event.target === node) clear();
  };
  node.addEventListener("animationend", onEnd, { once: true });
  setTimeout(clear, 550);
}

function showSettingsHome() {
  const home = $("#settingsHome");
  const detail = $("#settingsDetail");
  if (!home || !detail) return;
  const fromDetail = settingsDetailOpen();
  currentSettingsPage = "";
  adminView = "home";
  home.classList.remove("hidden");
  detail.classList.add("hidden");
  if (fromDetail) playSettingsAnimation(home, "settings-back-enter");
  renderSettingsHome();
  const main = $("#main");
  if (main) main.scrollTop = 0;
}

function openSettingsPage(page) {
  if (!SETTINGS_PAGES[page]) return;
  if (page === "admin" && !adminAvailable()) return;
  currentSettingsPage = page;
  $("#settingsHome").classList.add("hidden");
  $("#settingsDetail").classList.remove("hidden");
  playSettingsAnimation($("#settingsDetail"), "settings-enter");
  $("#settingsDetailTitle").textContent = SETTINGS_PAGES[page];
  $$("#settingsDetail [data-settings-body]").forEach((node) => {
    node.hidden = node.dataset.settingsBody !== page;
  });
  const save = $("#saveSettings");
  if (save) {
    save.style.display = page === "account" || page === "about" || page === "sync" || page === "admin"
      ? "none" : "";
  }
  if (page === "account") {
    resetCheckinMonth();
    renderAccountPanel();
  }
  if (page === "sync") renderSyncPage();
  if (page === "admin") openAdminView("home");
  $("#main").scrollTop = 0;
}

function renderSettingsHome() {
  // A revoked administrator must not keep looking at the admin page.
  if (currentSettingsPage === "admin" && !adminAvailable() && settingsDetailOpen()) {
    showSettingsHome();
    return;
  }
  const accountSummary = $("#accountSummary");
  if (accountSummary) accountSummary.textContent = accountStatusText();
  const accountIcon = $("#accountRowIcon");
  if (accountIcon) {
    const avatar = state.account && state.account.avatar;
    accountIcon.classList.toggle("is-admin", !!(state.account && state.account.isAdmin));
    if (!avatar) {
      accountIcon.innerHTML = ACCOUNT_ICON_SVG;
    } else if (String(avatar).startsWith("data:image/")) {
      accountIcon.innerHTML = `<img src="${escAttr(avatar)}" alt="">`;
    } else {
      accountIcon.innerHTML = `<span class="settings-avatar-emoji">${esc(avatar)}</span>`;
    }
  }
  const provider = activeProvider();
  const aiSummary = $("#aiSummaryRow");
  if (aiSummary) {
    aiSummary.textContent = `${provider.label || state.settings.ai.active} · ${provider.model || "未选择模型"}`;
  }
  const ocrSummary = $("#ocrSummaryRow");
  if (ocrSummary) {
    ocrSummary.textContent = useLocalOcr()
      ? "本地 OCR · 开"
      : (baiduReady() ? "百度云端 · 已配置" : "百度云端 · 未配置 Key");
  }
  const generalSummary = $("#generalSummaryRow");
  if (generalSummary) {
    generalSummary.textContent = state.settings.filterStopwords ? "取词过滤虚词 · 开" : "取词过滤虚词 · 关";
  }
  const aboutSummary = $("#aboutSummaryRow");
  if (aboutSummary) aboutSummary.textContent = `版本 ${APP_VERSION}`;
  const adminRow = $("#adminSettingsRow");
  if (adminRow) adminRow.hidden = !adminAvailable();
  const adminSummary = $("#adminSummaryRow");
  if (adminSummary) {
    adminSummary.textContent = adminAvailable()
      ? `云端词典 v${Number(state.dict.version) || 0} · 扩容 / 修改`
      : "云端词典扩容 / 修改";
  }
  updateSyncSummary();
}

/* -------------------------------------------------------- administrator */
/* Desktop parity for the cloud-dictionary tools: 词库扩容 (stage new entries,
   then write them in one batch) and 词库修改 (search, load the full record,
   edit every field).  Both need an administrator account token, which the
   server accepts as a Bearer token on /api/v1/dict/entries and
   /api/v1/dict/admin/entry. */
const ADMIN_SCORE_FIELDS = [
  { key: "collins", label: "柯林斯" },
  { key: "oxford", label: "牛津" },
  { key: "bnc", label: "BNC" },
  { key: "frq", label: "词频排名" },
];
const ADMIN_TEXT_KEYS = ["word", "phonetic", "pos", "tag", "translation", "definition", "exchange"];

let adminView = "home";
let adminSearchMode = "prefix";
let adminPending = [];
let adminSelected = -1;
let adminResults = [];
let adminSearchDone = false;
let adminBusy = false;
let adminInvites = [];
let adminInviteBusy = false;

function adminAvailable() {
  return Boolean(state.account && state.account.isAdmin && isLoggedIn() && syncBase());
}

function adminErrorMessage(error) {
  return String((error && error.message) || error || "未知错误");
}

function adminSay(nodeId, message, tone) {
  const node = $("#" + nodeId);
  if (!node) return;
  node.textContent = message || "";
  node.classList.toggle("is-error", tone === "error");
  node.classList.toggle("is-ok", tone === "ok");
}

async function adminRequest(method, path, body) {
  const base = syncBase();
  if (!base) throw new Error("同步服务器地址未配置");
  if (!state.sync.token) throw new Error("登录状态已失效，请重新登录");
  return syncHttp(base, method, path, body || null, state.sync.token);
}

function adminFormHtml(prefix) {
  const scores = ADMIN_SCORE_FIELDS.map(
    (item) => `<label class="field"><span>${esc(item.label)}</span>` +
      `<input id="${prefix}-${item.key}" class="input" type="number" inputmode="numeric" min="0" step="1" placeholder="0"></label>`
  ).join("");
  return `
    <label class="field"><span>单词 *</span><input id="${prefix}-word" class="input" placeholder="例如 zymurgy" autocomplete="off" autocapitalize="off" spellcheck="false"></label>
    <div class="admin-grid">
      <label class="field"><span>音标</span><input id="${prefix}-phonetic" class="input" placeholder="'zaimә:dʒi" autocomplete="off" autocapitalize="off" spellcheck="false"></label>
      <label class="field"><span>词性</span><input id="${prefix}-pos" class="input" placeholder="n. / vt." autocomplete="off" autocapitalize="off" spellcheck="false"></label>
    </div>
    <label class="field"><span>标签</span><input id="${prefix}-tag" class="input" placeholder="空格分隔：zk gk cet4 cet6 ky toefl ielts gre" autocomplete="off" autocapitalize="off" spellcheck="false"></label>
    <label class="field"><span>中文释义</span><textarea id="${prefix}-translation" class="textarea" rows="3" placeholder="中文释义，可多行"></textarea></label>
    <div class="admin-grid">${scores}</div>
    <details class="admin-advanced">
      <summary>更多字段：英文释义 / 词形变化</summary>
      <div class="admin-advanced-body">
        <label class="field"><span>英文释义</span><textarea id="${prefix}-definition" class="textarea" rows="3" placeholder="English definition (optional)"></textarea></label>
        <label class="field"><span>词形变化</span><input id="${prefix}-exchange" class="input" placeholder="p:abandoned/d:abandoned/i:abandoning/3:abandons" autocomplete="off" autocapitalize="off" spellcheck="false"></label>
      </div>
    </details>`;
}

function adminFieldValue(prefix, key) {
  const node = document.getElementById(prefix + "-" + key);
  return node ? String(node.value || "").trim() : "";
}

function adminFieldNumber(prefix, key) {
  const node = document.getElementById(prefix + "-" + key);
  const value = Number(node ? node.value : 0);
  return Number.isFinite(value) && value > 0 ? Math.floor(value) : 0;
}

function adminReadForm(prefix) {
  const entry = {};
  for (const key of ADMIN_TEXT_KEYS) entry[key] = adminFieldValue(prefix, key);
  for (const item of ADMIN_SCORE_FIELDS) entry[item.key] = adminFieldNumber(prefix, item.key);
  return entry;
}

function adminFillForm(prefix, data) {
  const source = data && typeof data === "object" ? data : {};
  for (const key of ADMIN_TEXT_KEYS) {
    const node = document.getElementById(prefix + "-" + key);
    if (node) node.value = String(source[key] == null ? "" : source[key]);
  }
  for (const item of ADMIN_SCORE_FIELDS) {
    const node = document.getElementById(prefix + "-" + item.key);
    if (node) node.value = source[item.key] ? String(source[item.key]) : "";
  }
}

function renderAdminInvites() {
  const labels = { user: $("#inviteUserStatus"), admin: $("#inviteAdminStatus") };
  for (const item of adminInvites) {
    const node = labels[item.kind];
    if (!node) continue;
    if (!item.active) {
      node.textContent = "未启用";
      continue;
    }
    const parts = [item.source || "内置"];
    if (item.updated_at) parts.push("更新于 " + item.updated_at);
    if (item.updated_by) parts.push("操作人 " + item.updated_by);
    node.textContent = parts.join(" · ");
  }
}

async function refreshAdminInvites() {
  if (!adminAvailable()) return;
  const status = $("#inviteStatus");
  if (status) status.textContent = "正在读取口令状态…";
  try {
    const data = await adminRequest("GET", "/api/v1/admin/invites");
    adminInvites = Array.isArray(data.invites) ? data.invites : [];
    renderAdminInvites();
    if (status) status.textContent = "";
  } catch (error) {
    if (status) status.textContent = "读取失败：" + adminErrorMessage(error);
  }
}

function showInviteCode(kind, code) {
  const label = kind === "admin" ? "管理员" : "普通用户";
  pendingSheet = null;
  $("#sheetContent").innerHTML = `
    <h2>${esc(label)}注册口令</h2>
    <p class="hint" style="margin-top:8px">只显示这一次，关闭后无法再查看；旧口令已同时失效。</p>
    <div class="invite-code" id="inviteCodeValue">${esc(code)}</div>
    <div class="sheet-actions">
      <button class="btn primary grow" id="inviteCopy">复制</button>
      <button class="btn grow" id="inviteDone">完成</button>
    </div>`;
  openSheet();
  $("#inviteCopy").addEventListener("click", () => {
    void copyText(code).then((ok) => toast(ok ? "已复制口令" : "复制失败，请长按选择"));
  });
  $("#inviteDone").addEventListener("click", closeSheet);
}

async function rotateAdminInvite(kind, code) {
  if (adminInviteBusy || !adminAvailable()) return;
  adminInviteBusy = true;
  const status = $("#inviteStatus");
  const label = kind === "admin" ? "管理员" : "普通用户";
  if (status) status.textContent = `正在更新${label}口令…`;
  try {
    const body = { kind };
    if (String(code || "").trim()) body.code = String(code).trim();
    const data = await adminRequest("POST", "/api/v1/admin/invites", body);
    if (Array.isArray(data.invites)) {
      adminInvites = data.invites;
      renderAdminInvites();
    }
    if (status) status.textContent = "";
    showInviteCode(kind, String(data.code || ""));
  } catch (error) {
    if (status) status.textContent = "更新失败：" + adminErrorMessage(error);
  } finally {
    adminInviteBusy = false;
  }
}

async function customAdminInvite(kind) {
  const label = kind === "admin" ? "管理员" : "普通用户";
  const code = await askText(`自定义${label}口令（6-32 位字母或数字）`, "");
  if (!code) return;
  const normalized = String(code).replace(/[\s-]/g, "").toUpperCase();
  if (!/^[A-Z0-9]{6,32}$/.test(normalized)) {
    toast("口令需为 6-32 位字母或数字");
    return;
  }
  await rotateAdminInvite(kind, normalized);
}

function renderAdminHome() {
  const version = Number(state.dict.version) || 0;
  const cache = $("#adminCache");
  if (cache) cache.textContent = `${CloudDict.cacheCount()} 条`;
  const versionNode = $("#adminVersion");
  if (versionNode) versionNode.textContent = `v${version}`;
  const synced = $("#adminSyncedAt");
  if (synced) synced.textContent = state.dict.syncedAt || "尚未同步";
  const summary = $("#adminSummaryRow");
  if (summary && adminAvailable()) {
    summary.textContent = `云端词典 v${version} · 扩容 / 修改`;
  }
}

function openAdminView(view) {
  if (!adminAvailable()) {
    toast("只有管理员账号可以使用该功能");
    showSettingsHome();
    return;
  }
  adminView = view === "add" || view === "edit" ? view : "home";
  const titles = { home: "管理员", add: "词库扩容", edit: "词库修改" };
  const home = $("#adminHome");
  const add = $("#adminAdd");
  const edit = $("#adminEdit");
  if (home) home.hidden = adminView !== "home";
  if (add) add.hidden = adminView !== "add";
  if (edit) edit.hidden = adminView !== "edit";
  $("#settingsDetailTitle").textContent = titles[adminView];
  if (adminView === "home") {
    renderAdminHome();
    void refreshAdminInvites();
    // Refresh version / cache counters in the background (the browser preview
    // skips the automatic cloud sync, the APK does it on boot).
    if (CloudDict.available()) {
      void CloudDict.sync(true).then(() => {
        if (adminView === "home") renderAdminHome();
      });
    }
  }
  if (adminView === "add") renderAdminStaged();
  if (adminView === "edit") renderAdminResults();
  $("#main").scrollTop = 0;
}

function adminBackIfNeeded() {
  if (currentSettingsPage === "admin" && adminView !== "home") {
    openAdminView("home");
    return true;
  }
  return false;
}

/* ------------------------------------------------------------- 词库扩容 */
function adminPendingIndex(word) {
  const key = String(word || "").trim().toLowerCase();
  if (!key) return -1;
  return adminPending.findIndex(
    (entry) => String(entry.word || "").trim().toLowerCase() === key
  );
}

function renderAdminStaged() {
  const list = $("#adminStaged");
  const count = $("#adminStagedCount");
  if (count) count.textContent = `${adminPending.length} 条`;
  if (!list) return;
  if (!adminPending.length) {
    list.innerHTML = '<p class="hint">列表还是空的：填写上面的表单，点「加入列表」。</p>';
    return;
  }
  list.innerHTML = adminPending.map((entry, index) => {
    const summary = String(entry.translation || "").replace(/\n/g, " ");
    const sub = [entry.phonetic ? `[${entry.phonetic}]` : "", summary].filter(Boolean).join(" · ");
    return `<button class="admin-staged-item${index === adminSelected ? " active" : ""}" data-admin-row="${index}">
      <span class="admin-staged-word">${esc(entry.word)}</span>
      <span class="admin-staged-sub">${esc(sub || "（没有音标和释义）")}</span>
    </button>`;
  }).join("");
}

function adminStageForm() {
  const entry = adminReadForm("adminAdd");
  if (!entry.word) {
    adminSay("adminStageStatus", "请先填写单词", "error");
    $("#adminAdd-word").focus();
    return;
  }
  const index = adminPendingIndex(entry.word);
  if (index >= 0) {
    adminPending[index] = entry;
    adminSelected = index;
    adminSay("adminStageStatus", `已更新列表中的「${entry.word}」`, "ok");
  } else {
    adminPending.push(entry);
    adminSelected = adminPending.length - 1;
    adminSay("adminStageStatus", `已加入列表：${entry.word}`, "ok");
  }
  renderAdminStaged();
  adminFillForm("adminAdd", {});
  $("#adminAdd-word").focus();
  const staged = $("#adminStaged");
  const card = staged ? staged.closest(".card") : null;
  if (card && typeof card.scrollIntoView === "function") {
    card.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

function adminUpdateSelected() {
  if (adminSelected < 0 || adminSelected >= adminPending.length) {
    adminSay("adminStageStatus", "请先在列表中选择一条", "error");
    return;
  }
  const entry = adminReadForm("adminAdd");
  if (!entry.word) {
    adminSay("adminStageStatus", "请先填写单词", "error");
    $("#adminAdd-word").focus();
    return;
  }
  const duplicate = adminPendingIndex(entry.word);
  if (duplicate >= 0 && duplicate !== adminSelected) {
    adminSay("adminStageStatus", `列表里已经有「${entry.word}」`, "error");
    return;
  }
  adminPending[adminSelected] = entry;
  renderAdminStaged();
  adminSay("adminStageStatus", `已更新「${entry.word}」`, "ok");
}

function adminRemoveSelected() {
  if (adminSelected < 0 || adminSelected >= adminPending.length) {
    adminSay("adminStageStatus", "请先在列表中选择一条", "error");
    return;
  }
  const entry = adminPending.splice(adminSelected, 1)[0];
  adminSelected = adminPending.length ? Math.min(adminSelected, adminPending.length - 1) : -1;
  adminFillForm("adminAdd", {});
  renderAdminStaged();
  adminSay("adminStageStatus", `已从列表移除「${entry.word}」`, "ok");
}

async function adminSaveStaged() {
  if (adminBusy) return;
  const entries = adminPending.slice();
  const formEntry = adminReadForm("adminAdd");
  if (formEntry.word) {
    const index = adminPendingIndex(formEntry.word);
    if (index >= 0) entries[index] = formEntry;
    else entries.push(formEntry);
  }
  if (!entries.length) {
    adminSay("adminSaveStatus", "列表和表单都是空的，先添加一个词条", "error");
    return;
  }
  adminBusy = true;
  setBusy($("#adminSaveStaged"), true, "上传中…");
  adminSay("adminSaveStatus", `正在上传 ${entries.length} 条词条…`);
  try {
    const data = await adminRequest("POST", "/api/v1/dict/entries", { entries, replace: true });
    const count = Number(data.count) || entries.length;
    const version = Number(data.version) || 0;
    adminPending = [];
    adminSelected = -1;
    adminFillForm("adminAdd", {});
    renderAdminStaged();
    adminSay("adminSaveStatus", `已写入云端词典：${count} 条 · 版本 v${version}`, "ok");
    void CloudDict.sync(true);
    renderAdminHome();
  } catch (error) {
    adminSay("adminSaveStatus", "保存失败：" + adminErrorMessage(error), "error");
  } finally {
    adminBusy = false;
    setBusy($("#adminSaveStaged"), false);
  }
}

/* ------------------------------------------------------------- 词库修改 */
function adminMergeResults(localRows, cloudRows) {
  const merged = [];
  const seen = new Set();
  const push = (row, fallbackSource) => {
    const word = String((row && row.word) || "").trim();
    const key = word.toLowerCase();
    if (!key || seen.has(key)) return;
    seen.add(key);
    merged.push({
      word,
      phonetic: String(row.phonetic || ""),
      translation: String(row.translation || ""),
      tag: String(row.tag || ""),
      source: row.source === "cloud" ? "云端" : fallbackSource,
    });
  };
  for (const row of localRows || []) push(row, "本地");
  for (const row of cloudRows || []) push(row, "云端");
  return merged;
}

function renderAdminResults() {
  const list = $("#adminResults");
  const count = $("#adminResultCount");
  if (count) count.textContent = adminResults.length ? `${adminResults.length} 条` : "";
  if (!list) return;
  if (!adminResults.length) {
    list.innerHTML = `<p class="hint">${adminSearchDone
      ? "没有找到词条；换个关键词或匹配方式再试。"
      : "还没有搜索结果：先在上面输入单词或中文释义。"}</p>`;
    return;
  }
  list.innerHTML = adminResults.map((item) => `
    <div class="word-item">
      <div class="main" data-admin-word="${escAttr(item.word)}">
        <div class="word">${esc(item.word)}${item.phonetic ? `<span class="phon">[${esc(item.phonetic)}]</span>` : ""}</div>
        <div class="translation">${esc(item.translation || "（词典没有中文释义）").replace(/\n/g, " ")}</div>
        ${tagsHtml(item.tag, item.source)}
      </div>
    </div>`).join("");
}

async function adminSearchLocal(query) {
  try {
    return await Dict.search(query, adminSearchMode);
  } catch (error) {
    console.warn("admin local search failed", error);
    return [];
  }
}

async function adminSearch() {
  if (adminBusy) return;
  const query = String($("#adminSearchInput").value || "").trim();
  if (!query) {
    adminSay("adminSearchStatus", "请输入要修改的单词或中文释义", "error");
    $("#adminSearchInput").focus();
    return;
  }
  adminBusy = true;
  setBusy($("#adminSearchBtn"), true, "搜索中…");
  adminSay("adminSearchStatus", "正在搜索本地与云端词典…");
  const editor = $("#adminEditorCard");
  if (editor) editor.hidden = true;
  try {
    const localRows = await adminSearchLocal(query);
    let cloudRows = [];
    let cloudError = "";
    if (CloudDict.available()) {
      const result = await CloudDict.searchRemote(query, adminSearchMode);
      if (result.ok) cloudRows = result.entries || [];
      else cloudError = adminErrorMessage(result.error || "云端搜索失败");
    }
    adminResults = adminMergeResults(localRows, cloudRows);
    adminSearchDone = true;
    renderAdminResults();
    const parts = [`找到 ${adminResults.length} 条结果`];
    if (cloudError) parts.push(`云端：${cloudError}`);
    else if (!CloudDict.available()) parts.push("当前离线，只查了本地词典");
    adminSay("adminSearchStatus", parts.join(" · "), adminResults.length ? "" : "error");
  } catch (error) {
    adminResults = [];
    adminSearchDone = true;
    renderAdminResults();
    adminSay("adminSearchStatus", "搜索失败：" + adminErrorMessage(error), "error");
  } finally {
    adminBusy = false;
    setBusy($("#adminSearchBtn"), false);
  }
}

function adminSetEditEnabled(enabled) {
  const form = $("#adminEditForm");
  if (form) form.classList.toggle("is-disabled", !enabled);
  const save = $("#adminSaveEdit");
  if (save) save.disabled = !enabled;
}

async function adminLoadEntry(word) {
  const key = String(word || "").trim();
  if (!key || adminBusy) return;
  adminBusy = true;
  const editor = $("#adminEditorCard");
  if (editor) editor.hidden = false;
  adminFillForm("adminEdit", { word: key });
  adminSetEditEnabled(false);
  const source = $("#adminSource");
  if (source) source.textContent = "";
  adminSay("adminEditStatus", `正在读取「${key}」的云端完整词条…`);
  try {
    const data = await adminRequest(
      "GET", "/api/v1/dict/admin/entry?word=" + encodeURIComponent(key)
    );
    if (!data.found) {
      adminSetEditEnabled(false);
      adminSay(
        "adminEditStatus",
        data.deleted
          ? `「${key}」在云端已被删除，可以到「扩容」里重新新增。`
          : `云端词典没有收录「${key}」，可以到「扩容」里新增。`,
        "error"
      );
      return;
    }
    const entry = data.entry && typeof data.entry === "object" ? data.entry : {};
    adminFillForm("adminEdit", entry);
    const wordInput = $("#adminEdit-word");
    if (wordInput) wordInput.readOnly = true;
    adminSetEditEnabled(true);
    const label = data.source === "overlay" ? "云端覆盖层" : "ECDICT 基础库";
    if (source) source.textContent = `${label} · v${Number(data.version) || 0}`;
    adminSay("adminEditStatus", `已载入「${key}」，可编辑后保存`);
    if (editor && typeof editor.scrollIntoView === "function") {
      editor.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  } catch (error) {
    adminSetEditEnabled(false);
    adminSay("adminEditStatus", "读取失败：" + adminErrorMessage(error), "error");
  } finally {
    adminBusy = false;
  }
}

async function adminSaveEdit() {
  if (adminBusy) return;
  const entry = adminReadForm("adminEdit");
  if (!entry.word) {
    adminSay("adminEditStatus", "缺少单词", "error");
    return;
  }
  adminBusy = true;
  setBusy($("#adminSaveEdit"), true, "保存中…");
  adminSay("adminEditStatus", `正在保存「${entry.word}」…`);
  try {
    const data = await adminRequest(
      "POST", "/api/v1/dict/entries", { entries: [entry], replace: true }
    );
    const version = Number(data.version) || 0;
    const source = $("#adminSource");
    if (source) source.textContent = `云端覆盖层 · v${version}`;
    adminSay("adminEditStatus", `已保存「${entry.word}」· 云端版本 v${version}`, "ok");
    void CloudDict.sync(true);
    renderAdminHome();
  } catch (error) {
    adminSay("adminEditStatus", "保存失败：" + adminErrorMessage(error), "error");
  } finally {
    adminBusy = false;
    setBusy($("#adminSaveEdit"), false);
  }
}

function bindAdmin() {
  const addForm = $("#adminAddForm");
  if (!addForm) return;
  addForm.innerHTML = adminFormHtml("adminAdd");
  const editForm = $("#adminEditForm");
  if (editForm) editForm.innerHTML = adminFormHtml("adminEdit");

  $("#adminAddOpen").addEventListener("click", () => openAdminView("add"));
  $("#adminEditOpen").addEventListener("click", () => openAdminView("edit"));
  $("#adminStageBtn").addEventListener("click", adminStageForm);
  $("#adminUpdateBtn").addEventListener("click", adminUpdateSelected);
  $("#adminRemoveBtn").addEventListener("click", adminRemoveSelected);
  $("#adminClearBtn").addEventListener("click", () => {
    adminFillForm("adminAdd", {});
    adminSay("adminStageStatus", "");
  });
  $("#adminSaveStaged").addEventListener("click", () => { void adminSaveStaged(); });
  $("#adminSaveEdit").addEventListener("click", () => { void adminSaveEdit(); });
  $("#adminSearchBtn").addEventListener("click", () => { void adminSearch(); });

  $("#adminAdd-word").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      adminStageForm();
    }
  });
  $("#adminSearchInput").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      void adminSearch();
    }
  });
  $("#adminStaged").addEventListener("click", (event) => {
    const row = event.target.closest("[data-admin-row]");
    if (!row) return;
    const index = Number(row.dataset.adminRow);
    if (!Number.isInteger(index) || index < 0 || index >= adminPending.length) return;
    adminSelected = index;
    adminFillForm("adminAdd", adminPending[index]);
    renderAdminStaged();
  });
  $$("#adminModeChips [data-admin-mode]").forEach((chip) => {
    chip.addEventListener("click", () => {
      adminSearchMode = chip.dataset.adminMode || "prefix";
      $$("#adminModeChips [data-admin-mode]").forEach((item) => {
        item.classList.toggle("active", item === chip);
      });
    });
  });
  $("#adminResults").addEventListener("click", (event) => {
    const row = event.target.closest("[data-admin-word]");
    if (row) void adminLoadEntry(row.dataset.adminWord);
  });
  $("#adminHome").addEventListener("click", (event) => {
    const generate = event.target.closest("[data-invite-generate]");
    if (generate) {
      void rotateAdminInvite(generate.dataset.inviteGenerate);
      return;
    }
    const custom = event.target.closest("[data-invite-custom]");
    if (custom) void customAdminInvite(custom.dataset.inviteCustom);
  });
  adminSetEditEnabled(false);
}

function accountInitial(account) {
  const name = String((account && (account.username || account.nickname)) || "?").trim();
  return esc(name.slice(0, 1) || "?");
}

const ACCOUNT_ICON_SVG = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="3.6"></circle><path d="M5 20c0-3.3 3.1-6 7-6s7 2.7 7 6"></path></svg>';

const AVATAR_PRESETS = ["🦊", "🐼", "🐧", "🐨", "🦉", "🐯", "🐳", "🌻"];

function avatarInner(account) {
  const avatar = String((account && account.avatar) || "");
  if (!avatar) return `<span class="avatar-initial">${accountInitial(account)}</span>`;
  if (avatar.startsWith("data:image/")) return `<img src="${escAttr(avatar)}" alt="">`;
  return `<span class="avatar-emoji">${esc(avatar)}</span>`;
}

function adminAvatarClass(account) {
  return account && account.isAdmin ? " is-admin" : "";
}

function setAccountAvatar(value) {
  if (!state.account) return;
  state.account.avatar = String(value || "");
  state.account.avatarUpdatedAt = nowPrecise();
  state.account.updated_at = now();
  persist();
  renderHeader();
  renderAccountPanel();
  renderSettingsHome();
  pushProfileNow();
}

async function refreshProfileFromCloud() {
  if (!state.sync.token || !state.account) return;
  try {
    const data = await syncHttp(syncBase(), "GET", "/api/v1/me", null, state.sync.token);
    const avatar = String(data.avatar || "");
    const updatedAt = String(data.avatar_updated_at || "");
    state.sync.remoteAvatar = avatar;
    state.sync.remoteAvatarUpdatedAt = updatedAt;
    let adminChanged = false;
    if (typeof data.is_admin !== "undefined" && !!state.account.isAdmin !== !!data.is_admin) {
      state.account.isAdmin = !!data.is_admin;
      adminChanged = true;
      persist();
      renderHeader();
      renderSettingsHome();
      renderAccountPanel();
    }
    const localAt = String(state.account.avatarUpdatedAt || state.account.updated_at || "");
    if ((avatar && !state.account.avatar) || updatedAt > localAt) {
      if (state.account.avatar !== avatar) {
        applyRemoteAvatar(avatar, updatedAt);
        if (!state.sync.snapshot || typeof state.sync.snapshot !== "object") state.sync.snapshot = {};
        state.sync.snapshot.profile = {
          fingerprint: syncAvatarFingerprint(avatar),
          updatedAt,
        };
        persist();
        renderAccountPanel();
        renderSettingsHome();
      }
    }
    if (adminChanged) renderHeader();
    pushProfileNow();
  } catch (error) {
    const message = String(error.message || error);
    console.warn("profile refresh failed", message);
    if (/401|登录已失效|unauthorized/i.test(message)) {
      stopSyncPeriodic();
      state.session = null;
      state.sync.token = "";
      state.sync.enabled = false;
      state.sync.cursor = 0;
      state.sync.snapshot = {};
      persist();
      renderAccountPanel("login");
      renderSettingsHome();
      renderSyncPage();
      toast("登录已失效，请重新登录");
    }
  }
}

async function pushProfileNow() {
  if (!state.account || !state.sync.token) return;
  const avatar = String(state.account.avatar || "");
  const updatedAt = String(state.account.avatarUpdatedAt || nowPrecise());
  const fingerprint = syncAvatarFingerprint(avatar);
  const previous = state.sync.snapshot && state.sync.snapshot.profile;
  if (previous && previous.fingerprint === fingerprint) return;
  try {
    await syncHttp(syncBase(), "POST", "/api/v1/sync/push", {
      device_id: state.sync.deviceId,
      books: [],
      entries: [],
      profile: { avatar, updated_at: updatedAt },
    }, state.sync.token);
    if (!state.sync.snapshot || typeof state.sync.snapshot !== "object") state.sync.snapshot = {};
    state.sync.snapshot.profile = { fingerprint, updatedAt };
    state.sync.remoteAvatar = avatar;
    state.sync.remoteAvatarUpdatedAt = updatedAt;
    persist();
    updateSyncSummary();
  } catch (error) {
    console.warn("avatar upload failed", error);
  }
}

function applyRemoteAvatar(value, updatedAt) {
  if (!state.account) return false;
  state.account.avatar = String(value || "");
  state.account.avatarUpdatedAt = String(updatedAt || nowPrecise());
  state.account.updated_at = now();
  persist();
  renderHeader();
  return true;
}

function applyCachedAvatar() {
  const cached = String(state.sync.remoteAvatar || "");
  if (!state.account || !cached) return false;
  const localAt = String(state.account.avatarUpdatedAt || state.account.updated_at || "");
  if (state.account.avatar && !(state.sync.remoteAvatarUpdatedAt > localAt)) return false;
  if (state.account.avatar === cached) return false;
  applyRemoteAvatar(cached, state.sync.remoteAvatarUpdatedAt);
  if (!state.sync.snapshot || typeof state.sync.snapshot !== "object") state.sync.snapshot = {};
  state.sync.snapshot.profile = {
    fingerprint: syncAvatarFingerprint(cached),
    updatedAt: state.sync.remoteAvatarUpdatedAt,
  };
  persist();
  renderAccountPanel();
  renderSettingsHome();
  return true;
}

/* --------------------------------------------------------- avatar cropper */
const avatarCropState = {
  resolve: null,
  image: null,
  stage: 0,
  dpr: 1,
  zoom: 1,
  minZoom: 1,
  maxZoom: 3.2,
  ox: 0,
  oy: 0,
  drag: null,
  pointers: new Map(),
  pinch: null,
};

function avatarCropOpen() {
  return !$("#avatarCropOverlay").classList.contains("hidden");
}

function avatarCropBaseScale() {
  const s = avatarCropState;
  if (!s.image || !s.stage) return 1;
  const iw = s.image.naturalWidth || s.image.width;
  const ih = s.image.naturalHeight || s.image.height;
  return s.stage / Math.min(iw, ih);
}

function avatarCropClamp() {
  const s = avatarCropState;
  if (!s.image || !s.stage) return;
  const iw = s.image.naturalWidth || s.image.width;
  const ih = s.image.naturalHeight || s.image.height;
  const scale = avatarCropBaseScale() * s.zoom;
  const maxX = Math.max(0, (iw * scale - s.stage) / 2);
  const maxY = Math.max(0, (ih * scale - s.stage) / 2);
  s.ox = Math.min(maxX, Math.max(-maxX, s.ox));
  s.oy = Math.min(maxY, Math.max(-maxY, s.oy));
}

function avatarCropResize() {
  const canvas = $("#avatarCropCanvas");
  if (!canvas) return;
  const size = Math.max(160, Math.round(Math.min(
    window.innerWidth * 0.86,
    window.innerHeight * 0.58,
    380
  )));
  canvas.style.width = size + "px";
  canvas.style.height = size + "px";
  const dpr = Math.min(3, window.devicePixelRatio || 1);
  avatarCropState.stage = size;
  avatarCropState.dpr = dpr;
  canvas.width = Math.round(size * dpr);
  canvas.height = Math.round(size * dpr);
  avatarCropClamp();
  avatarCropDraw();
}

function avatarCropDraw() {
  const s = avatarCropState;
  const canvas = $("#avatarCropCanvas");
  if (!canvas || !s.image || !s.stage) return;
  const ctx = canvas.getContext("2d");
  const D = s.stage;
  ctx.setTransform(s.dpr, 0, 0, s.dpr, 0, 0);
  ctx.clearRect(0, 0, D, D);
  ctx.fillStyle = "#0b1220";
  ctx.fillRect(0, 0, D, D);
  const iw = s.image.naturalWidth || s.image.width;
  const ih = s.image.naturalHeight || s.image.height;
  const scale = avatarCropBaseScale() * s.zoom;
  const dw = iw * scale;
  const dh = ih * scale;
  ctx.drawImage(s.image, (D - dw) / 2 + s.ox, (D - dh) / 2 + s.oy, dw, dh);

  // Darken everything outside the circular crop.
  ctx.save();
  ctx.beginPath();
  ctx.rect(0, 0, D, D);
  ctx.arc(D / 2, D / 2, D / 2 - 1, 0, Math.PI * 2, true);
  ctx.fillStyle = "rgba(4, 8, 20, 0.66)";
  ctx.fill("evenodd");
  ctx.restore();

  ctx.beginPath();
  ctx.arc(D / 2, D / 2, D / 2 - 1, 0, Math.PI * 2);
  ctx.strokeStyle = "rgba(255, 255, 255, 0.92)";
  ctx.lineWidth = 2;
  ctx.stroke();
}

function avatarCropSetZoom(value) {
  const s = avatarCropState;
  s.zoom = Math.min(s.maxZoom, Math.max(s.minZoom, Number(value) || 1));
  const input = $("#avatarCropZoom");
  if (input) input.value = String(Math.round(s.zoom * 100));
  avatarCropClamp();
  avatarCropDraw();
}

function avatarCropReset() {
  const s = avatarCropState;
  s.zoom = 1;
  s.ox = 0;
  s.oy = 0;
  const input = $("#avatarCropZoom");
  if (input) input.value = "100";
  avatarCropClamp();
  avatarCropDraw();
}

function avatarCropLoad(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const image = new Image();
    image.onload = () => {
      URL.revokeObjectURL(url);
      const iw = image.naturalWidth || image.width;
      const ih = image.naturalHeight || image.height;
      const ratio = Math.min(1, 1280 / Math.max(iw, ih));
      if (ratio >= 1) {
        resolve(image);
        return;
      }
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(iw * ratio));
      canvas.height = Math.max(1, Math.round(ih * ratio));
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
      const reduced = new Image();
      reduced.onload = () => resolve(reduced);
      reduced.onerror = () => resolve(image);
      reduced.src = canvas.toDataURL("image/jpeg", 0.9);
    };
    image.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("图片解码失败"));
    };
    image.src = url;
  });
}

async function openAvatarCrop(file) {
  if (avatarCropState.resolve) return null;
  let image;
  try {
    image = await avatarCropLoad(file);
  } catch (error) {
    console.error(error);
    toast("图片读取失败，请换一张");
    return null;
  }
  return new Promise((resolve) => {
    const s = avatarCropState;
    s.resolve = resolve;
    s.image = image;
    s.zoom = 1;
    s.ox = 0;
    s.oy = 0;
    s.pointers.clear();
    s.drag = null;
    s.pinch = null;
    $("#avatarCropOverlay").classList.remove("hidden");
    if (Bridge.setDarkNavigationBar) Bridge.setDarkNavigationBar(true);
    requestAnimationFrame(() => {
      avatarCropResize();
      avatarCropReset();
    });
  });
}

function finishAvatarCrop(dataUrl) {
  const s = avatarCropState;
  const resolve = s.resolve;
  s.resolve = null;
  s.image = null;
  s.pointers.clear();
  s.drag = null;
  s.pinch = null;
  $("#avatarCropOverlay").classList.add("hidden");
  if (Bridge.setDarkNavigationBar) Bridge.setDarkNavigationBar(false);
  if (resolve) resolve(dataUrl || null);
}

function cancelAvatarCrop() {
  if (!avatarCropState.resolve) return;
  finishAvatarCrop(null);
}

function applyAvatarCrop() {
  const s = avatarCropState;
  if (!s.image || !s.stage) {
    cancelAvatarCrop();
    return;
  }
  const size = 180;
  const D = s.stage;
  const k = size / D;
  const iw = s.image.naturalWidth || s.image.width;
  const ih = s.image.naturalHeight || s.image.height;
  const scale = avatarCropBaseScale() * s.zoom;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, size, size);
  const dw = iw * scale * k;
  const dh = ih * scale * k;
  ctx.drawImage(s.image, (size - dw) / 2 + s.ox * k, (size - dh) / 2 + s.oy * k, dw, dh);
  let dataUrl = "";
  try {
    dataUrl = canvas.toDataURL("image/jpeg", 0.86);
  } catch (error) {
    console.error(error);
    toast("头像处理失败，请换一张图片");
    finishAvatarCrop(null);
    return;
  }
  finishAvatarCrop(dataUrl);
}

function avatarCropPointerDown(event) {
  const canvas = $("#avatarCropCanvas");
  if (!canvas || !avatarCropState.image) return;
  event.preventDefault();
  canvas.classList.add("dragging");
  try {
    canvas.setPointerCapture(event.pointerId);
  } catch (error) {
    /* older WebView */
  }
  const s = avatarCropState;
  s.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
  if (s.pointers.size === 1) {
    s.drag = { x: event.clientX, y: event.clientY };
  } else if (s.pointers.size === 2) {
    s.drag = null;
    const [a, b] = [...s.pointers.values()];
    s.pinch = { distance: Math.hypot(a.x - b.x, a.y - b.y) || 1, zoom: s.zoom };
  }
}

function avatarCropPointerMove(event) {
  const s = avatarCropState;
  if (!s.pointers.has(event.pointerId)) return;
  event.preventDefault();
  s.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
  if (s.pointers.size >= 2 && s.pinch) {
    const [a, b] = [...s.pointers.values()];
    const distance = Math.hypot(a.x - b.x, a.y - b.y) || 1;
    avatarCropSetZoom(s.pinch.zoom * (distance / s.pinch.distance));
    return;
  }
  if (s.drag) {
    s.ox += event.clientX - s.drag.x;
    s.oy += event.clientY - s.drag.y;
    s.drag = { x: event.clientX, y: event.clientY };
    avatarCropClamp();
    avatarCropDraw();
  }
}

function avatarCropPointerUp(event) {
  const s = avatarCropState;
  s.pointers.delete(event.pointerId);
  if (s.pointers.size < 2) s.pinch = null;
  if (s.pointers.size === 0) {
    s.drag = null;
    const canvas = $("#avatarCropCanvas");
    if (canvas) canvas.classList.remove("dragging");
  } else if (s.pointers.size === 1) {
    const [point] = [...s.pointers.values()];
    s.drag = { x: point.x, y: point.y };
  }
}

function avatarCropWheel(event) {
  if (!avatarCropState.image) return;
  event.preventDefault();
  avatarCropSetZoom(avatarCropState.zoom * Math.exp(-event.deltaY * 0.0012));
}

function openAvatarSheet() {
  if (!state.account) return;
  pendingSheet = null;
  openSheet();
  renderAvatarSheet();
}

function renderAvatarSheet() {
  const account = state.account;
  if (!account) return;
  const current = String(account.avatar || "");
  $("#sheetContent").innerHTML = `
    <h2>设置头像</h2>
    <p class="hint" style="margin-top:8px">选一个图案，或从相册选图后拖动圆形裁剪</p>
    <div class="avatar-preview">
      <span class="account-avatar${adminAvatarClass(account)}">${avatarInner(account)}</span>
    </div>
    <div class="avatar-presets">
      ${AVATAR_PRESETS.map((emoji) => `
        <button class="avatar-preset ${current === emoji ? "active" : ""}" data-avatar-emoji="${escAttr(emoji)}">${emoji}</button>`).join("")}
    </div>
    <div class="row">
      <button id="avatarPick" class="btn primary grow">选图并裁剪</button>
      <button id="avatarReset" class="btn">用首字</button>
    </div>
    <div class="row" style="margin-top:10px">
      <button id="avatarClose" class="btn grow">取消</button>
    </div>`;
  $$("#sheetContent [data-avatar-emoji]").forEach((button) => {
    button.addEventListener("click", () => {
      setAccountAvatar(button.dataset.avatarEmoji);
      closeSheet();
    });
  });
  $("#avatarPick").addEventListener("click", () => $("#avatarPicker").click());
  $("#avatarReset").addEventListener("click", () => {
    setAccountAvatar("");
    closeSheet();
  });
  $("#avatarClose").addEventListener("click", closeSheet);
}

function accountStatusText() {
  const account = state.account;
  if (!account) return "未登录 · 点击登录";
  return isLoggedIn() ? `${account.username} · 已登录` : `${account.username} · 未登录`;
}

/* ------------------------------------------------------- check-in calendar */
let checkinMonth = null;
let checkinAnimating = false;

function currentCheckinMonth() {
  const today = checkinDate();
  return { year: today.getFullYear(), month: today.getMonth() };
}

function resetCheckinMonth() {
  checkinMonth = currentCheckinMonth();
}

function checkinMonthBounds() {
  // Months before CHECKIN_START can still be browsed; every dot there is grey.
  // Only the future is off limits.
  return { max: currentCheckinMonth() };
}

function shiftCheckinMonth(delta) {
  if (!checkinEnabled() || checkinAnimating) return;
  if (!checkinMonth) resetCheckinMonth();
  const bounds = checkinMonthBounds();
  const maxIndex = bounds.max.year * 12 + bounds.max.month;
  const currentIndex = checkinMonth.year * 12 + checkinMonth.month;
  const index = Math.min(maxIndex, currentIndex + delta);
  if (index === currentIndex) return;
  checkinMonth = { year: Math.floor(index / 12), month: index % 12 };
  // Moving to a later month slides in from the right; back slides in from
  // the left, matching the direction of the arrow the user tapped.
  renderCheckinCard(index > currentIndex ? 1 : -1);
}

/* Build one month pane.  It is kept as a separate element so the month
   switch can animate the outgoing and incoming panes side by side. */
function buildCheckinPane() {
  if (!checkinMonth) resetCheckinMonth();
  const bounds = checkinMonthBounds();
  const maxIndex = bounds.max.year * 12 + bounds.max.month;
  const index = Math.min(maxIndex, checkinMonth.year * 12 + checkinMonth.month);
  checkinMonth = { year: Math.floor(index / 12), month: index % 12 };
  const { year, month } = checkinMonth;
  const today = new Date();
  const todayKey = dateKey(today);
  const pad = (value) => String(value).padStart(2, "0");
  const monthDays = checkinDaysInMonth(year, month);
  const monthWords = monthDays.reduce((sum, key) => sum + (Number(state.checkins[key].count) || 0), 0);
  const firstWeekday = new Date(year, month, 1).getDay();
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  let cells = "";
  for (let blank = 0; blank < firstWeekday; blank += 1) {
    cells += `<span class="checkin-cell is-blank" aria-hidden="true"></span>`;
  }
  for (let day = 1; day <= daysInMonth; day += 1) {
    const key = `${year}-${pad(month + 1)}-${pad(day)}`;
    const record = state.checkins[key];
    const isToday = key === todayKey;
    const inRange = key >= CHECKIN_START && key <= todayKey;
    // Only records written after the missed-word feature know their words;
    // older blue dots stay decorative instead of opening an empty list.
    const tracked = Boolean(record && Array.isArray(record.wrong));
    const perfect = Boolean(record && record.perfect);
    let stateClass = "is-out";
    let label = key < CHECKIN_START ? "统计开始前" : "未来日期";
    if (isToday) {
      stateClass = record ? "is-today is-done" : "is-today is-todo";
      label = record ? `今天 · 已打卡 ${record.count} 词` : "今天 · 未打卡";
    } else if (inRange) {
      stateClass = record ? "is-done" : "is-missed";
      label = record ? `已打卡 ${record.count} 词` : "未打卡";
    }
    if (perfect) {
      stateClass += " is-perfect";
      label += " · 全部记住";
    }
    if (tracked) {
      stateClass += " is-tracked";
      label += " · 点按查看未记住的单词";
    }
    const dayAttrs = tracked
      ? ` data-checkin-day="${key}" role="button" tabindex="0"`
      : "";
    cells += `<span class="checkin-cell ${stateClass}" title="${year}年${month + 1}月${day}日 · ${label}"${dayAttrs}${isToday ? ' aria-current="date"' : ""}>
      <span class="checkin-slot"><span class="checkin-dot"></span></span><span class="checkin-date">${day}</span>
    </span>`;
  }
  const pane = document.createElement("div");
  pane.className = "checkin-pane";
  pane.innerHTML = `
    <div class="checkin-head">
      <button class="checkin-nav" id="checkinPrev" aria-label="上个月">‹</button>
      <div class="checkin-title">
        <b>${year}年${month + 1}月</b>
        <span>打卡 ${monthDays.length} 天 · 记词 ${monthWords} 个</span>
      </div>
      <button class="checkin-nav" id="checkinNext" aria-label="下个月" ${index >= maxIndex ? "disabled" : ""}>›</button>
    </div>
    <div class="checkin-week">
      <span>日</span><span>一</span><span>二</span><span>三</span><span>四</span><span>五</span><span>六</span>
    </div>
    <div class="checkin-grid">${cells}</div>
    <div class="checkin-legend">
      <span><i class="checkin-key is-done"></i>打卡</span>
      <span><i class="checkin-key is-done is-perfect"></i>全部记住</span>
      <span><i class="checkin-key is-missed"></i>未打卡</span>
      <span><i class="checkin-key is-today is-todo"></i>今天未打卡</span>
      <span><i class="checkin-key is-out"></i>统计外</span>
    </div>`;
  pane.querySelectorAll("[data-checkin-day]").forEach((cell) => {
    const open = () => openCheckinDaySheet(cell.dataset.checkinDay);
    cell.addEventListener("click", open);
    cell.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        open();
      }
    });
  });
  const prev = pane.querySelector("#checkinPrev");
  const next = pane.querySelector("#checkinNext");
  if (prev) prev.addEventListener("click", () => shiftCheckinMonth(-1));
  if (next) next.addEventListener("click", () => shiftCheckinMonth(1));
  return pane;
}

/* The day detail and the round review share one sheet style: the global
   bottom sheet, so they slide up exactly like every other sheet. */
function dayWordRows(day, record) {
  const words = Array.isArray(record.wrong) ? record.wrong : [];
  const book = state.books.find((item) => item && item.name === record.book) || currentBook();
  return words.map((word) => {
    const key = String(word || "").toLowerCase();
    const entry = book && book.entries.find((item) => item && String(item.word || "").toLowerCase() === key);
    const display = entry ? entry.word : word;
    const translation = String((entry && entry.translation) || "").replace(/\n+/g, " ").trim();
    return `<div class="sheet-word wrong-word" data-wrong-word="${escAttr(display)}"
      data-wrong-from="day" data-wrong-day="${escAttr(day)}" role="button" tabindex="0">
      <b>${esc(display)}</b>
      ${translation ? `<span class="sheet-translation">${esc(translation)}</span>` : ""}
      <span class="wrong-state ${entry && entry.mastered ? "is-mastered" : ""}">${entry && entry.mastered ? "已掌握" : "未掌握"}</span>
    </div>`;
  }).join("");
}

function openCheckinDaySheet(day) {
  const record = state.checkins[day];
  if (!record || !Array.isArray(record.wrong)) return;
  const rows = dayWordRows(day, record);
  $("#sheetContent").innerHTML = `
    <div class="sheet-word day-head">
      <h2>${esc(day)}</h2>
      <span class="phon">${esc(record.book || "打卡记录")}</span>
    </div>
    <p class="hint">已打卡 ${record.count} 词 · 未记住 ${record.wrong.length} 个</p>
    <div class="wrong-list">${rows || `<p class="hint">当天没有未记住的单词</p>`}</div>
    <div class="sheet-actions"><button class="btn" id="daySheetClose">关闭</button></div>`;
  $("#daySheetClose").addEventListener("click", closeSheet);
  openSheet();
}

function renderCheckinCard(direction) {
  const slot = $("#checkinCardSlot");
  if (!slot) return;
  if (!checkinEnabled()) {
    slot.remove();
    return;
  }
  const pane = buildCheckinPane();
  const current = slot.querySelector(".checkin-pane");
  const reduceMotion = window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!direction || !current || reduceMotion) {
    checkinAnimating = false;
    slot.replaceChildren(pane);
    return;
  }

  const stage = document.createElement("div");
  stage.className = "checkin-stage";
  stage.style.height = `${current.offsetHeight}px`;
  // Duplicate ids must not exist while both months are mounted.
  current.querySelectorAll("[id]").forEach((node) => node.removeAttribute("id"));
  pane.classList.add(direction > 0 ? "checkin-in-right" : "checkin-in-left");
  current.classList.add(direction > 0 ? "checkin-out-left" : "checkin-out-right");
  stage.append(pane, current);
  slot.replaceChildren(stage);
  checkinAnimating = true;

  // The two months can have a different number of week rows; animate the
  // stage height so the card does not jump when the taller one is mounted.
  requestAnimationFrame(() => {
    if (stage.isConnected) stage.style.height = `${pane.offsetHeight}px`;
  });

  let finished = false;
  const finish = () => {
    if (finished) return;
    finished = true;
    checkinAnimating = false;
    pane.classList.remove("checkin-in-right", "checkin-in-left");
    if (stage.isConnected) stage.replaceWith(pane);
    else current.remove();
  };
  pane.addEventListener("animationend", finish, { once: true });
  setTimeout(finish, 450);
}

function renderAccountPanel(mode) {
  const panel = $("#accountPanel");
  if (!panel) return;
  const account = state.account;
  const checkinSlot = checkinEnabled()
    ? `<div class="card checkin-card" id="checkinCardSlot"></div>`
    : "";
  if (isLoggedIn()) {
    accountMode = "profile";
    panel.innerHTML = `
      <div class="card">
        <div class="account-hero">
          <button class="account-avatar account-avatar-btn${adminAvatarClass(account)}" id="accountAvatarBtn" aria-label="更换头像">
            ${avatarInner(account)}<span class="avatar-edit">＋</span>
          </button>
          <div>
            <b>${esc(account.username)}</b>
            <p class="hint">云端账户 · 已登录</p>
          </div>
        </div>
        <div class="account-meta"><span>注册时间</span><b>${esc(String(account.created_at || "").slice(0, 10))}</b></div>
        <div class="account-meta"><span>上次登录</span><b>${esc(String(account.last_login_at || account.created_at || "").slice(0, 16))}</b></div>
        <div class="row" style="margin-top:14px">
          <button id="accountLogout" class="btn small grow">退出登录</button>
          <button id="accountDelete" class="btn small danger grow">删除云端账户</button>
        </div>
      </div>
      ${checkinSlot}`;
    $("#accountLogout").addEventListener("click", logoutAccount);
    $("#accountDelete").addEventListener("click", removeAccount);
    $("#accountAvatarBtn").addEventListener("click", openAvatarSheet);
    renderCheckinCard();
    return;
  }

  if (mode) accountMode = mode;
  else if (accountMode !== "register") accountMode = "login";

  if (accountMode === "login") {
    panel.innerHTML = `
      ${account ? `<div class="card">
        <div class="account-hero">
          <div class="account-avatar${adminAvatarClass(account)}">${avatarInner(account)}</div>
          <div>
            <b>${esc(account.username)}</b>
            <p class="hint">云端账户 · 未登录</p>
          </div>
        </div>
      </div>` : ""}
      <div class="card">
        <label class="field"><span>账号</span>
          <input id="accountUsername" class="input" value="${escAttr(account ? account.username : "")}"
            autocapitalize="off" spellcheck="false">
        </label>
        <label class="field"><span>密码</span>
          <input id="accountPassword" class="input" type="password" placeholder="输入密码">
        </label>
        <button id="accountLogin" class="btn primary block">登录</button>
        <div class="auth-switch"><a href="#" id="accountToRegister">没有账号？点击注册</a></div>
      </div>
      <p class="hint" style="margin-top:10px;text-align:center">不登录也可以正常使用全部功能。</p>
      ${checkinSlot}`;
    $("#accountLogin").addEventListener("click", loginAccount);
    const registerLink = $("#accountToRegister");
    if (registerLink) {
      registerLink.addEventListener("click", (event) => {
        event.preventDefault();
        renderAccountPanel("register");
      });
    }
    $("#accountPassword").addEventListener("keydown", (event) => {
      if (event.key === "Enter") loginAccount();
    });
    renderCheckinCard();
    return;
  }

  const username = account ? String(account.username || account.nickname || "") : "";
  const prefill = /^[A-Za-z0-9_\u4e00-\u9fff]{2,20}$/.test(username) ? username : "";
  panel.innerHTML = `
    <div class="card">
      <h2 class="section-title">创建云端账户</h2>
      <p class="card-sub">账号 + 密码 + 口令即可注册；账号和头像保存在云端。</p>
      <label class="field"><span>账号</span>
        <input id="accountUsername" class="input" maxlength="20" placeholder="2-20 位字母、数字、中文或下划线"
          value="${escAttr(prefill)}" autocapitalize="off" spellcheck="false">
      </label>
      <label class="field"><span>密码</span>
        <input id="accountPassword" class="input" type="password" maxlength="64" placeholder="至少 6 位">
      </label>
      <label class="field"><span>口令</span>
        <input id="accountInvite" class="input" maxlength="20" placeholder="口令由作者提供"
          autocapitalize="characters" spellcheck="false">
      </label>
      <button id="accountRegister" class="btn primary block">注册并登录</button>
      <div class="auth-switch"><a href="#" id="accountToLogin">已有账号？返回登录</a></div>
      <p class="hint" style="margin-top:10px">口令只在本机校验；不登录不影响现有功能。</p>
    </div>
    ${checkinSlot}`;
  $("#accountRegister").addEventListener("click", registerAccount);
  const loginLink = $("#accountToLogin");
  if (loginLink) {
    loginLink.addEventListener("click", (event) => {
      event.preventDefault();
      renderAccountPanel("login");
    });
  }
  $("#accountInvite").addEventListener("keydown", (event) => {
    if (event.key === "Enter") registerAccount();
  });
  renderCheckinCard();
}

function applyCloudLogin(data, fallbackUsername) {
  const username = String(data.username || fallbackUsername || "").trim();
  const token = String(data.token || "");
  if (!username || !token) throw new Error("服务器没有返回账号或令牌");
  const previousName = state.sync.username;
  if (previousName && previousName !== username) {
    state.sync.cursor = 0;
    state.sync.snapshot = {};
  }
  state.sync.server = cloudServer;
  state.sync.username = username;
  state.sync.token = token;
  state.sync.deviceId = state.sync.deviceId || randomId();

  const existing = state.account;
  const sameUser = Boolean(previousName) && previousName === username;
  const serverAvatar = String(data.avatar || "");
  const serverAvatarAt = String(data.avatar_updated_at || "");
  let avatar = serverAvatar;
  let avatarAt = serverAvatarAt;
  if (!serverAvatar && !serverAvatarAt && sameUser && existing && existing.avatar) {
    // Migrating an old local avatar to a brand-new cloud profile.
    avatar = existing.avatar;
    avatarAt = existing.avatarUpdatedAt || existing.updated_at || nowPrecise();
    if (!state.sync.snapshot || typeof state.sync.snapshot !== "object") state.sync.snapshot = {};
    delete state.sync.snapshot.profile;
  } else {
    if (!state.sync.snapshot || typeof state.sync.snapshot !== "object") state.sync.snapshot = {};
    state.sync.snapshot.profile = {
      fingerprint: syncAvatarFingerprint(avatar),
      updatedAt: avatarAt || nowPrecise(),
    };
  }
  state.sync.remoteAvatar = serverAvatar;
  state.sync.remoteAvatarUpdatedAt = serverAvatarAt;
  state.account = {
    username,
    avatar,
    avatarUpdatedAt: avatarAt || nowPrecise(),
    created_at: String(data.created_at || (sameUser && existing && existing.created_at) || now()),
    updated_at: now(),
    last_login_at: now(),
    isAdmin: !!data.is_admin,
  };
  state.session = { at: now() };
  persist();
  renderHeader();
  renderSettingsHome();
  renderAccountPanel();
  updateSyncSummary();
  startProfilePeriodic();
  if (state.sync.enabled) startSyncPeriodic();
  pushProfileNow();
  syncCheckins();
  if (state.sync.enabled) syncCycle(true);
}

async function registerAccount() {
  const username = $("#accountUsername").value.trim();
  const password = $("#accountPassword").value;
  const invite = $("#accountInvite").value;
  if (!/^[A-Za-z0-9_\u4e00-\u9fff]{2,20}$/.test(username)) return toast("账号需为 2-20 位字母、数字、中文或下划线");
  if (password.length < 6) return toast("密码至少 6 位");
  if (!invite.trim()) return toast("请输入口令");
  const button = $("#accountRegister");
  setBusy(button, true, "注册中…");
  try {
    const data = await syncHttp(cloudServer, "POST", "/api/v1/register", { username, password, invite }, "");
    // The login form is replaced by the profile view inside applyCloudLogin,
    // so clear the inputs *before* rendering.
    const passwordInput = $("#accountPassword");
    const inviteInput = $("#accountInvite");
    if (passwordInput) passwordInput.value = "";
    if (inviteInput) inviteInput.value = "";
    applyCloudLogin(data, username);
    toast("注册成功，已登录云端账户");
  } catch (error) {
    toast("注册失败：" + (error.message || error));
  } finally {
    setBusy(button, false);
  }
}

async function loginAccount() {
  const username = $("#accountUsername").value.trim();
  const password = $("#accountPassword").value;
  if (!username || !password) return toast("请输入账号和密码");
  const button = $("#accountLogin");
  setBusy(button, true, "登录中…");
  try {
    const data = await syncHttp(cloudServer, "POST", "/api/v1/login", { username, password }, "");
    const passwordInput = $("#accountPassword");
    if (passwordInput) passwordInput.value = "";
    applyCloudLogin(data, username);
    toast("已登录云端账户");
  } catch (error) {
    toast("登录失败：" + (error.message || error));
  } finally {
    setBusy(button, false);
  }
}

let authExpiredAt = 0;

/* Called from syncHttp on 401 while a bearer token was used. */
function handleAuthExpired() {
  if (Date.now() - authExpiredAt < 5000) return;
  authExpiredAt = Date.now();
  stopSyncPeriodic();
  state.session = null;
  state.account = null;
  state.sync.token = "";
  state.sync.enabled = false;
  state.sync.remoteAvatar = "";
  state.sync.remoteAvatarUpdatedAt = "";
  persist();  // keep cursor/snapshot so pending deletions are re-sent after login
  renderHeader();
  accountMode = "login";
  renderAccountPanel("login");
  renderSettingsHome();
  renderSyncPage();
  updateSyncSummary();
  toast("登录已失效，请重新登录", 4000);
}

function logoutAccount() {
  const token = state.sync.token;
  stopSyncPeriodic();
  state.session = null;
  state.account = null;
  state.sync.token = "";
  state.sync.enabled = false;
  state.sync.remoteAvatar = "";
  state.sync.remoteAvatarUpdatedAt = "";
  // Keep cursor/snapshot: an unsent deletion must not come back after the
  // next login.  applyCloudLogin resets them when the account changes.
  persist();
  renderHeader();
  accountMode = "login";
  renderAccountPanel("login");
  renderSettingsHome();
  updateSyncSummary();
  if (token) {
    syncHttp(cloudServer, "POST", "/api/v1/logout", {}, token).catch(() => {});
  }
  toast("已退出登录");
}

async function removeAccount() {
  const confirmed = await confirmAction("删除云端账户", "这会删除服务器上的账号、头像和同步数据，且不可恢复。确定删除吗？");
  if (!confirmed) return;
  const token = state.sync.token;
  if (token) {
    try {
      await syncHttp(cloudServer, "POST", "/api/v1/account/delete", {}, token);
    } catch (error) {
      toast("删除失败：" + (error.message || error));
      return;
    }
  }
  stopSyncPeriodic();
  state.account = null;
  state.session = null;
  state.sync.token = "";
  state.sync.enabled = false;
  state.sync.cursor = 0;
  state.sync.snapshot = {};
  state.sync.remoteAvatar = "";
  state.sync.remoteAvatarUpdatedAt = "";
  persist();
  renderHeader();
  accountMode = "login";
  renderAccountPanel("login");
  renderSettingsHome();
  updateSyncSummary();
  toast("云端账户已删除");
}

/* --------------------------------------------------------------- import/export */
async function exportBookAs(book) {
  if (!book) return;
  const payload = {
    format: BOOK_FORMAT,
    version: 1,
    name: book.name,
    created_at: book.created_at,
    updated_at: now(),
    entries: book.entries,
  };
  const fileName = String(book.name || "词库").replace(/[\\/:*?"<>|]/g, "_").slice(0, 80) + ".json";
  const result = await exportFile(fileName, "application/json", JSON.stringify(payload, null, 2));
  if (result.ok) toast(`已导出「${book.name}」`);
  else if (result.error && !String(result.error).includes("取消")) toast("导出失败：" + result.error);
}

async function importBookFile(file) {
  const name = String(file.name || "导入词库");
  const lower = name.toLowerCase();
  try {
    if (lower.endsWith(".json")) return await importJsonBook(file, name);
    if (lower.endsWith(".txt") || lower.endsWith(".csv")) {
      return await importTextWordList(await file.text(), name);
    }
    if (lower.endsWith(".docx")) {
      return await importDocxWordList(await file.arrayBuffer(), name);
    }
    if (lower.endsWith(".xlsx")) {
      return await importXlsxWordList(await file.arrayBuffer(), name);
    }
    toast("支持导入 .json / .txt / .csv / .docx / .xlsx");
  } catch (error) {
    console.error(error);
    toast("导入失败：" + (error.message || error));
  }
}

async function importJsonBook(file, fileName) {
  const text = await file.text();
  let data;
  try {
    data = JSON.parse(text);
  } catch (error) {
    return toast("不是有效的 JSON 文件");
  }
  // A plain array / {words:[...]} is treated as a word list, not a wordbook.
  const list = Array.isArray(data) ? data
    : (data && Array.isArray(data.words) ? data.words : null);
  if (list && !(data && Array.isArray(data.entries))) {
    const words = list.map((item) => (typeof item === "string" ? item : item && item.word))
      .filter(Boolean);
    return importWordList(fileName.replace(/\.json$/i, ""), words);
  }
  if (!data || !Array.isArray(data.entries)) return toast("不是 EngHelper 单词库文件");
  if (data.format && data.format !== BOOK_FORMAT) {
    return toast("不是 EngHelper 单词库文件");
  }
  const baseName = String(data.name || fileName.replace(/\.json$/i, "") || "导入词库");
  const name = uniqueBookName(baseName);
  const entries = [];
  const seenWords = new Set();
  for (const entry of data.entries) {
    if (!entry || typeof entry !== "object") continue;
    if (entries.length >= 50000) break;
    const word = String(entry.word == null ? "" : entry.word).trim();
    if (!word) continue;
    const key = word.toLowerCase();
    if (seenWords.has(key)) continue;
    seenWords.add(key);
    const addedAt = safeStamp(entry.added_at, entry.updated_at);
    entries.push({
      word,
      phonetic: String(entry.phonetic || ""),
      translation: String(entry.translation || ""),
      definition: String(entry.definition || ""),
      tag: String(entry.tag || ""),
      source: String(entry.source || "导入"),
      note: String(entry.note || ""),
      added_at: addedAt,
      updated_at: safeStamp(entry.updated_at, addedAt),
      mastered: !!entry.mastered,
    });
  }
  if (!entries.length) return toast("文件里没有可导入的单词");
  const book = { id: randomId(), name, created_at: now(), updated_at: now(), entries };
  state.books.push(book);
  setCurrentBook(book);
  libraryEditMode = false;
  persist();
  renderHeader();
  renderShelf();
  openBookDetail(book.id);
  toast(`已导入 ${entries.length} 个单词到「${name}」`);
}

function cleanImportedWord(raw) {
  let text = String(raw || "").replace(/\uFEFF/g, "").trim();
  text = text.replace(/^\d+[.、)．]\s*/, "");
  if (!text) return "";
  if (/^(word|words|单词|词汇|英文|word list|序号)$/i.test(text)) return "";
  if (!/^[A-Za-z][A-Za-z' .-]{0,40}$/.test(text)) return "";
  return text;
}

function wordsFromText(text) {
  const words = [];
  const seen = new Set();
  const lines = String(text || "").replace(/\r/g, "").split("\n");
  for (let line of lines) {
    line = line.replace(/\uFEFF/g, "").trim();
    if (!line || line.startsWith("#")) continue;
    let candidate = line;
    if (candidate.includes("\t")) {
      candidate = candidate.split("\t")[0];
    } else if (candidate.includes(",")) {
      candidate = candidate.match(/^\s*"([^"]*)"/)?.[1] ||
        candidate.split(",")[0];
    } else {
      // Generated TXT separates columns with two spaces.
      candidate = candidate.split(/\s{2,}/)[0];
    }
    candidate = cleanImportedWord(candidate);
    if (!candidate) continue;
    const key = candidate.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    words.push(candidate);
    if (words.length >= 50000) break;
  }
  return words;
}

async function importTextWordList(text, fileName) {
  const base = fileName.replace(/\.(txt|csv)$/i, "");
  return importWordList(base, wordsFromText(text));
}

async function importWordList(baseName, words) {
  const cleaned = [];
  const seen = new Set();
  for (const raw of words || []) {
    const word = cleanImportedWord(raw);
    if (!word) continue;
    const key = word.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    cleaned.push(word);
    if (cleaned.length >= 50000) break;
  }
  if (!cleaned.length) return toast("文件里没有可导入的单词");
  const resolved = await Dict.resolveMany(cleaned);
  const rows = [];
  let skipped = 0;
  for (const item of resolved.order) {
    const hit = resolved.map.get(item.key);
    if (!hit) {
      skipped += 1;
      continue;
    }
    rows.push({
      word: item.word,
      phonetic: hit.phonetic || "",
      translation: hit.translation || "",
      definition: hit.definition || "",
      tag: hit.tag || "",
      source: "词表导入",
    });
  }
  if (!rows.length) return toast("词表里的单词在本地词典中都查不到");
  const name = uniqueBookName(baseName || "导入词表");
  const book = createBookFromRows(name, rows);
  state.books.push(book);
  setCurrentBook(book);
  libraryEditMode = false;
  persist();
  renderHeader();
  renderShelf();
  openBookDetail(book.id);
  toast(`已从词表导入 ${book.entries.length} 个单词到「${name}」` +
    (skipped ? `，跳过 ${skipped} 个未收录词` : ""));
}

async function inflateRaw(bytes) {
  if (typeof DecompressionStream === "undefined") {
    throw new Error("当前系统不支持解压该文件");
  }
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

/* Minimal ZIP reader for the .docx/.xlsx files generated by EngHelper (stored)
   and common Office files (deflate). */
async function unzipEntries(buffer) {
  const bytes = new Uint8Array(buffer);
  const view = new DataView(buffer);
  let eocd = -1;
  for (let index = bytes.length - 22; index >= Math.max(0, bytes.length - 65557); index -= 1) {
    if (view.getUint32(index, true) === 0x06054b50) { eocd = index; break; }
  }
  if (eocd < 0) throw new Error("文件不是有效的 ZIP / Office 文档");
  const count = view.getUint16(eocd + 10, true);
  let offset = view.getUint32(eocd + 16, true);
  const decoder = new TextDecoder();
  const entries = new Map();
  for (let index = 0; index < count; index += 1) {
    if (view.getUint32(offset, true) !== 0x02014b50) break;
    const method = view.getUint16(offset + 10, true);
    const compressedSize = view.getUint32(offset + 20, true);
    const nameLength = view.getUint16(offset + 28, true);
    const extraLength = view.getUint16(offset + 30, true);
    const commentLength = view.getUint16(offset + 32, true);
    const localOffset = view.getUint32(offset + 42, true);
    const name = decoder.decode(bytes.subarray(offset + 46, offset + 46 + nameLength));
    const localNameLength = view.getUint16(localOffset + 26, true);
    const localExtraLength = view.getUint16(localOffset + 28, true);
    const dataStart = localOffset + 30 + localNameLength + localExtraLength;
    const data = bytes.subarray(dataStart, dataStart + compressedSize);
    if (method === 0) entries.set(name, data);
    else if (method === 8) entries.set(name, await inflateRaw(data));
    offset += 46 + nameLength + extraLength + commentLength;
  }
  return entries;
}

function xmlText(node) {
  return [...node.getElementsByTagName("w:t")].map((part) => part.textContent || "").join("");
}

async function importDocxWordList(buffer, fileName) {
  const entries = await unzipEntries(buffer);
  const xml = entries.get("word/document.xml");
  if (!xml) throw new Error("Word 文档缺少正文");
  const doc = new DOMParser().parseFromString(new TextDecoder().decode(xml), "application/xml");
  const rows = [...doc.getElementsByTagName("w:tr")];
  const words = [];
  if (rows.length) {
    for (const row of rows) {
      const first = row.getElementsByTagName("w:tc")[0];
      if (first) words.push(xmlText(first));
    }
  } else {
    const paragraphs = [...doc.getElementsByTagName("w:p")];
    const paragraphText = (paragraph) =>
      [...paragraph.getElementsByTagName("w:t")].map((part) => part.textContent || "");
    // Skip the generated title/count line, then take the first English run of
    // each row (the word); the number, POS and Chinese gloss are other runs.
    const hasMeta = paragraphs.some((paragraph) => paragraphText(paragraph).join("").includes("个单词"));
    let started = !hasMeta;
    for (const paragraph of paragraphs) {
      const texts = paragraphText(paragraph);
      if (!started) {
        if (texts.join("").includes("个单词")) started = true;
        continue;
      }
      for (const text of texts) {
        const word = cleanImportedWord(text);
        if (word) {
          words.push(word);
          break;
        }
      }
    }
  }
  return importWordList(fileName.replace(/\.docx$/i, ""), words);
}

async function importXlsxWordList(buffer, fileName) {
  const entries = await unzipEntries(buffer);
  const sheet = entries.get("xl/worksheets/sheet1.xml");
  if (!sheet) throw new Error("Excel 文件缺少第一个工作表");
  const parser = new DOMParser();
  const shared = [];
  const sharedXml = entries.get("xl/sharedStrings.xml");
  if (sharedXml) {
    const doc = parser.parseFromString(new TextDecoder().decode(sharedXml), "application/xml");
    for (const item of doc.getElementsByTagName("si")) {
      shared.push([...item.getElementsByTagName("t")].map((part) => part.textContent || "").join(""));
    }
  }
  const doc = parser.parseFromString(new TextDecoder().decode(sheet), "application/xml");
  const words = [];
  for (const row of doc.getElementsByTagName("row")) {
    const cell = row.getElementsByTagName("c")[0];
    if (!cell) continue;
    const inline = cell.getElementsByTagName("t")[0];
    let value = inline ? inline.textContent : "";
    if (!value) {
      const raw = cell.getElementsByTagName("v")[0];
      if (raw) value = cell.getAttribute("t") === "s" ? shared[Number(raw.textContent)] || "" : raw.textContent || "";
    }
    words.push(value);
  }
  return importWordList(fileName.replace(/\.xlsx$/i, ""), words);
}

/* -------------------------------------------------------------------- bind */
function bindStaticUI() {
  $("#cropCancel").addEventListener("click", cancelCrop);
  $("#cropApply").addEventListener("click", cropApply);
  $("#cropOriginal").addEventListener("click", cropUseOriginal);
  $("#cropRotate").addEventListener("click", cropRotate);
  $("#cropBox").addEventListener("pointerdown", cropPointerDown);
  window.addEventListener("pointermove", cropPointerMove, { passive: false });
  window.addEventListener("pointerup", cropPointerUp);
  window.addEventListener("pointercancel", cropPointerUp);

  $$(".nav-btn").forEach((button) => {
    button.addEventListener("click", () => switchTab(button.dataset.tab));
  });
  $("#settingsBtn").addEventListener("click", () => {
    if (currentTab === "settings") {
      if (settingsDetailOpen()) {
        showSettingsHome();
        return;
      }
      switchTab(previousTab || "lookup");
      return;
    }
    switchTab("settings");
  });
  $("#backdrop").addEventListener("click", closeSheet);

  $("#searchBtn").addEventListener("click", doSearch);
  $("#searchInput").addEventListener("focus", () => {
    // Tapping the docked search bar folds the results away and brings the
    // centered hero back, ready for the next query.
    if (lookupUi.mode === "active") setLookupIdle();
  });
  $("#searchInput").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      $("#searchInput").blur();
      doSearch();
    }
  });
  $$("#modeChips .chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      searchMode = chip.dataset.mode;
      $$("#modeChips .chip").forEach((item) => item.classList.toggle("active", item === chip));
    });
  });
  $$("#directionChips .chip").forEach((chip) => {
    chip.addEventListener("click", () => setTranslateDirection(chip.dataset.direction));
  });

  $("#aiConfigBar").addEventListener("click", openAiSheet);
  $("#translateCamera").addEventListener("click", translateFromCamera);

  $("#translateBtn").addEventListener("click", translateSentence);
  $("#translateInput").addEventListener("input", updateTranslateCount);
  $("#translateInput").addEventListener("focus", () => {
    // Tapping the docked input folds the result away and brings the
    // centered composer back, keeping whatever was typed.
    if (translateUi.mode === "result" || translateUi.mode === "loading") setTranslateIdle();
  });
  $("#clearTranslate").addEventListener("click", () => {
    $("#translateInput").value = "";
    updateTranslateCount();
    resetTranslateResult();
    setTranslateIdle();
    // Do not focus the field: pressing Clear should only clear, not open the IME.
  });
  $("#copyTranslation").addEventListener("click", () => {
    const text = $("#translateOutput").innerText.trim();
    if (!text || text.includes("翻译失败")) return toast("还没有译文");
    copyText(text);
  });
  $("#selectAllWords").addEventListener("click", () => {
    translateCandidates.forEach((row) => {
      if (row.status === "new") row.checked = true;
    });
    renderCandidates("translate");
  });
  $("#addTranslateWords").addEventListener("click", () => addSelectedCandidates("translate"));

  $("#pickImages").addEventListener("click", () => $("#imagePicker").click());
  $("#imagePicker").addEventListener("change", async (event) => {
    await addPickedImages(event.target.files);
    event.target.value = "";
  });
  $("#avatarPicker").addEventListener("change", async (event) => {
    const file = event.target.files && event.target.files[0];
    event.target.value = "";
    if (!file) return;
    if (!state.account) return toast("请先登录后再设置头像");
    if (!/^image\//.test(file.type || "")) return toast("请选择图片文件");
    try {
      const dataUrl = await openAvatarCrop(file);
      if (!dataUrl) return;
      setAccountAvatar(dataUrl);
      closeSheet();
      toast("头像已更新");
    } catch (error) {
      console.error(error);
      toast("头像处理失败");
    }
  });
  $("#takePhoto").addEventListener("click", takePhoto);
  $("#clearImages").addEventListener("click", () => {
    ocrImages.length = 0;
    ocrImagesRev += 1;
    resetOcrPhrases();
    resetOcrFuzzy();
    renderThumbs();
    refreshOcrStats();
  });
  $("#startOcr").addEventListener("click", recognizeImages);
  $("#selectAllOcr").addEventListener("click", () => {
    ocrCandidates.forEach((row) => {
      if (row.status === "new") row.checked = true;
    });
    ocrFuzzy.forEach((row) => {
      if (row.status === "new") row.checked = true;
    });
    renderCandidates("ocr");
    renderOcrFuzzy();
  });
  $("#addOcrWords").addEventListener("click", () => addSelectedCandidates("ocr"));
  $("#addOcrFuzzy").addEventListener("click", addSelectedFuzzy);
  $("#addOcrPhrases").addEventListener("click", addSelectedPhrases);
  $("#ocrWordList").addEventListener("click", () => openWordListSheet("ocr"));
  $("#addManual").addEventListener("click", addManualWords);
  $("#manualWords").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      addManualWords();
    }
  });

  $("#libImport").addEventListener("click", () => $("#jsonPicker").click());
  $("#libExport").addEventListener("click", () => openWordListSheet("library"));
  $("#libAttrs").addEventListener("click", openBookAttrs);
  $("#libRecite").addEventListener("click", openRecite);
  const checkinFab = $("#checkinFab");
  if (checkinFab) checkinFab.addEventListener("click", () => Recite.openCheckin());
  $("#shelfExitEdit").addEventListener("click", exitLibraryEditMode);
  $("#shelfGrid").addEventListener("click", shelfClick);
  $("#shelfGrid").addEventListener("pointerdown", shelfPointerDown);
  window.addEventListener("pointermove", shelfPointerMove, { passive: false });
  window.addEventListener("pointerup", shelfPointerUp);
  window.addEventListener("pointercancel", shelfPointerCancel);
  $("#attrsClose").addEventListener("click", closeBookAttrs);
  $("#attrsBody").addEventListener("click", (event) => {
    const button = event.target.closest("[data-delete-tag]");
    if (!button) return;
    showAttrConfirm(button.dataset.deleteTag, button.closest(".attr-tag"));
  });
  $("#attrConfirm").addEventListener("click", (event) => {
    if (event.target === $("#attrConfirm")) $("#attrConfirm").classList.add("hidden");
  });
  $("#reciteExit").addEventListener("click", () => Recite.close());
  $("#reciteBody").addEventListener("click", (event) => {
    const bookCard = event.target.closest("[data-checkin-book]");
    if (bookCard) {
      Recite.selectCheckinBook(bookCard.dataset.checkinBook);
      return;
    }
    const modeButton = event.target.closest("[data-recite-mode]");
    if (modeButton) {
      const checkbox = $("#reciteShowPos");
      Recite.showPos = Boolean(checkbox && checkbox.checked);
      state.settings.reciteShowPos = Recite.showPos;
      void Recite.begin(modeButton.dataset.reciteMode);
      return;
    }
    const action = event.target.closest("[data-rec-act]");
    if (action) Recite.action(action.dataset.recAct);
  });
  $("#reciteBody").addEventListener("change", (event) => {
    if (event.target && event.target.id === "reciteShowPos") {
      Recite.showPos = Boolean(event.target.checked);
      state.settings.reciteShowPos = Recite.showPos;
      persist();
      return;
    }
    if (event.target && event.target.id === "checkinCount") {
      Recite.readCheckinForm();
    }
  });
  $("#jsonPicker").addEventListener("change", async (event) => {
    const file = event.target.files[0];
    if (file) await importBookFile(file);
    event.target.value = "";
  });
  let libraryFilterTimer = 0;
  $("#libFilter").addEventListener("input", () => {
    clearTimeout(libraryFilterTimer);
    libraryFilterTimer = setTimeout(renderLibrary, 120);
  });
  $("#onlyUnmastered").addEventListener("change", renderLibrary);
  $("#libList").addEventListener("scroll", maybeLoadMoreLibrary, { passive: true });

  $$("#settingsHome [data-settings-page]").forEach((row) => {
    row.addEventListener("click", () => openSettingsPage(row.dataset.settingsPage));
  });
  bindAdmin();
  $("#settingsBack").addEventListener("click", () => {
    if (!adminBackIfNeeded()) showSettingsHome();
  });

  $("#syncEnabled").addEventListener("change", (event) => setSyncEnabled(event.target.checked));
  $("#avatarCropCancel").addEventListener("click", cancelAvatarCrop);
  $("#avatarCropDone").addEventListener("click", applyAvatarCrop);
  $("#avatarCropReset").addEventListener("click", avatarCropReset);
  $("#avatarCropZoom").addEventListener("input", (event) => {
    avatarCropSetZoom(Number(event.target.value) / 100);
  });
  const avatarCanvas = $("#avatarCropCanvas");
  if (avatarCanvas) {
    avatarCanvas.addEventListener("pointerdown", avatarCropPointerDown);
    avatarCanvas.addEventListener("pointermove", avatarCropPointerMove);
    avatarCanvas.addEventListener("pointerup", avatarCropPointerUp);
    avatarCanvas.addEventListener("pointercancel", avatarCropPointerUp);
    avatarCanvas.addEventListener("wheel", avatarCropWheel, { passive: false });
  }
  window.addEventListener("resize", () => {
    if (avatarCropOpen()) avatarCropResize();
  });
  $("#syncNow").addEventListener("click", () => syncCycle(true));
  const syncCloudDict = $("#syncCloudDict");
  if (syncCloudDict) syncCloudDict.addEventListener("click", () => { void syncCloudDictNow(); });
  $("#testOcr").addEventListener("click", testOcrAuth);
  $("#testAi").addEventListener("click", testAiConnection);
  $("#resetAi").addEventListener("click", resetAiFields);
  $("#saveSettings").addEventListener("click", saveSettings);
  $("#settingsModelPick").addEventListener("click", openModelSheet);
  $("#settingsModelRefresh").addEventListener("click", refreshSettingsModels);
  $("#filterStopwords").addEventListener("change", () => {
    state.settings.filterStopwords = $("#filterStopwords").checked;
    $("#settingFilterStopwords").checked = state.settings.filterStopwords;
    persist();
  });
  $("#ocrLocalToggle").addEventListener("change", () => {
    setLocalOcr($("#ocrLocalToggle").checked, true);
  });
  $("#ocrBookBar").addEventListener("click", openOcrBookSheet);
  $("#ocrEngineLink").addEventListener("click", () => {
    switchTab("settings");
    openSettingsPage("ocr");
  });
  $("#ocrComposer").addEventListener("click", (event) => {
    if (ocrUi.mode !== "result" && ocrUi.mode !== "loading") return;
    if (event.target.closest("button, input, select, textarea, label")) return;
    setOcrIdle();
  });

  document.addEventListener("change", (event) => {
    const input = event.target;
    if (input.matches("input[data-cand-kind]")) {
      const kind = input.dataset.candKind;
      const rows = kind === "translate" ? translateCandidates : ocrCandidates;
      const row = rows[Number(input.dataset.candIndex)];
      if (row) row.checked = input.checked;
    } else if (input.matches("input[data-phrase-index]")) {
      const row = ocrPhrases[Number(input.dataset.phraseIndex)];
      if (row) row.checked = input.checked;
    } else if (input.matches("input[data-fuzzy-check]")) {
      const row = ocrFuzzy[Number(input.dataset.fuzzyCheck)];
      if (row) row.checked = input.checked;
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    const node = event.target.closest && event.target.closest("[data-wrong-word]");
    if (!node) return;
    event.preventDefault();
    const from = node.dataset.wrongFrom;
    const day = node.dataset.wrongDay || "";
    openWrongWordDetail(node.dataset.wrongWord, {
      back: from === "day" ? () => openCheckinDaySheet(day) : null,
    });
  });
  document.addEventListener("click", async (event) => {
    const fuzzyOpen = event.target.closest("[data-fuzzy-open]");
    if (fuzzyOpen) {
      openOcrFuzzySheet(Number(fuzzyOpen.dataset.fuzzyOpen));
      return;
    }
    const fuzzyPick = event.target.closest("[data-fuzzy-pick]");
    if (fuzzyPick) {
      applyOcrFuzzyPick(Number(fuzzyPick.dataset.fuzzyRow), Number(fuzzyPick.dataset.fuzzyPick));
      return;
    }
    const pickBook = event.target.closest("[data-pick-book]");
    if (pickBook) {
      switchOcrBook(pickBook.dataset.pickBook);
      return;
    }
    const addWord = event.target.closest("[data-add-word]");
    if (addWord) {
      const entry = await findEntryByWord(addWord.dataset.addWord);
      if (entry) {
        const result = addEntries([entry], "查词");
        addWord.disabled = true;
        addWord.classList.add("added");
        addWord.textContent = "✓";
        toast(result.added.length ? `已加入「${currentBook().name}」` : "词库里已有这个单词");
      }
      return;
    }
    const openWord = event.target.closest("[data-open-word]");
    if (openWord) {
      const entry = await findEntryByWord(openWord.dataset.openWord);
      if (entry) openWordSheet(entry);
      return;
    }
    if (event.target.closest("#libMoreBtn")) {
      appendLibraryRows(LIBRARY_PAGE_SIZE);
      return;
    }
    const openLib = event.target.closest("[data-open-lib]");
    if (openLib) {
      const book = currentBook();
      const stored = book.entries.find((item) => item.word === openLib.dataset.openLib);
      if (stored) {
        openWordSheet({
          word: stored.word,
          phonetic: stored.phonetic,
          translation: stored.translation,
          tag: stored.tag,
          exchange: "",
        });
      }
      return;
    }
    const recropImage = event.target.closest("[data-recrop-image]");
    if (recropImage) {
      if (ocrUi.mode !== "idle") return;
      const image = ocrImages.find((item) => item.id === recropImage.dataset.recropImage);
      if (image) {
        enqueueCrops([{ dataUrl: image.dataUrl, name: image.name, existingId: image.id }]);
      }
      return;
    }
    const wrongWord = event.target.closest("[data-wrong-word]");
    if (wrongWord) {
      const from = wrongWord.dataset.wrongFrom;
      const day = wrongWord.dataset.wrongDay || "";
      openWrongWordDetail(wrongWord.dataset.wrongWord, {
        back: from === "day" ? () => openCheckinDaySheet(day) : null,
      });
      return;
    }
    const removeImage = event.target.closest("[data-remove-image]");
    if (removeImage) {
      const index = ocrImages.findIndex((image) => image.id === removeImage.dataset.removeImage);
      if (index >= 0) {
        ocrImages.splice(index, 1);
        ocrImagesRev += 1;
      }
      renderThumbs();
      refreshOcrStats();
      return;
    }
    const toggleMaster = event.target.closest("[data-toggle-master]");
    if (toggleMaster) {
      const book = currentBook();
      const toggleWord = String(toggleMaster.dataset.toggleMaster || "").toLowerCase();
      const entry = book.entries.find((item) => String(item.word).toLowerCase() === toggleWord);
      if (entry) {
        entry.mastered = !entry.mastered;
        entry.updated_at = now();
        persist();
        if ($("#onlyUnmastered").checked && entry.mastered) {
          const row = toggleMaster.closest(".lib-item");
          if (row) row.remove();
          const index = libraryRows.findIndex((item) => item.word === entry.word);
          if (index >= 0) {
            libraryRows.splice(index, 1);
            libraryRendered = Math.max(0, libraryRendered - 1);
          }
          appendLibraryRows(1);
          renderUnmasteredLabel(book);
        } else {
          toggleMaster.classList.toggle("mastered", entry.mastered);
          toggleMaster.setAttribute("aria-label", entry.mastered ? "取消掌握" : "标记掌握");
        }
        renderHeader();
      }
      return;
    }
    const deleteWord = event.target.closest("[data-delete-word]");
    if (deleteWord) {
      const book = currentBook();
      const word = deleteWord.dataset.deleteWord;
      const confirmed = await confirmAction("删除单词", `从「${book.name}」删除「${word}」？`);
      if (!confirmed) return;
      const deleteKey = String(word || "").toLowerCase();
      book.entries = book.entries.filter((item) => String(item.word).toLowerCase() !== deleteKey);
      invalidateBookIndex(book);
      const index = libraryRows.findIndex((item) => String(item.word).toLowerCase() === deleteKey);
      const row = deleteWord.closest(".lib-item");
      if (row) row.remove();
      if (index >= 0) {
        libraryRows.splice(index, 1);
        libraryRendered = Math.max(0, libraryRendered - 1);
      }
      appendLibraryRows(1);
      persist();
      renderUnmasteredLabel(book);
      renderHeader();
      toast("已删除");
      return;
    }
    const askClose = event.target.closest("[data-ask-close]");
    if (askClose) closeSheet();
  });
}

async function addManualWords() {
  const input = $("#manualWords");
  const words = input.value.split(/[\s,，、;；]+/).map((item) => item.trim()).filter(Boolean);
  if (!words.length) return;
  const resolved = await Dict.resolveMany(words);
  const rows = resolved.order.map((item) => resolved.map.get(item.key) || { word: item.word });
  const result = addEntries(rows, "手动");
  input.value = "";
  toast(`已加入 ${result.added.length} 个单词` +
    (result.skipped.length ? `，${result.skipped.length} 个已存在` : ""));
}

/* ------------------------------------------------------------- test handle */

const debugApi = {
  state,
  Dict,
  CloudDict,
  addEntries,
  bookHasWord,
  wordIndexFor,
  setCurrentBook,
  isCurrentBook,
  dedupeBookEntries,
  saveNow: saveStateNow,
  switchTab,
  renderLibrary,
  openWordSheet,
  save: persist,
  extractWords,
  matchPhrasesInLine,
  collectPhraseHits,
  layoutOcrLines,
  phraseCoreWord,
  PhraseIndex,
  Fuzzy,
  applyPhraseHits,
  ocrPhrases,
  renderOcrPhrases,
  setTranslateDirection,
  renderCloudDictInfo,
  renderShelf,
  openBookDetail,
  showLibraryShelf,
  syncCloudDict: syncCloudDictNow,
  renderHeader,
  renderSettingsHome,
  setAccountAvatar,
  logoutAccount,
  openAvatarCrop,
  avatarCropState,
  Recite,
  openRecite,
  openCheckin: () => Recite.openCheckin(),
  dateKey,
  buildExamRows,
  renderCheckinCard,
  shiftCheckinMonth,
  checkinMonth: () => checkinMonth,
  sync: {
    cycle: syncCycle,
    setEnabled: setSyncEnabled,
    collect: collectSyncChanges,
    state: () => state.sync,
    setServer: (url) => {
      cloudServer = String(url || CLOUD_SERVER).replace(/\/+$/, "");
      state.sync.server = cloudServer;
    },
    server: () => cloudServer,
  },
  openWordListSheet,
  buildWordList,
  buildDocx,
  buildXlsx,
  bytesToBase64,
  admin: {
    available: adminAvailable,
    open: openAdminView,
    state: () => ({
      view: adminView,
      pending: adminPending.slice(),
      results: adminResults.slice(),
      selected: adminSelected,
    }),
    invites: () => adminInvites.slice(),
    refreshInvites: refreshAdminInvites,
    rotateInvite: rotateAdminInvite,
  },
  VERSION: APP_VERSION,
  VARIANT: PRODUCT_VARIANT,
  checkinEnabled,
};

if (location.protocol.startsWith("http")) {
  window.__enghelper = debugApi;
  window.__enghelper.previewTranslation = async (source, markdown, direction) => {
    if (direction) setTranslateDirection(direction, false);
    translateUi.requestId += 1;
    $("#translateInput").blur();
    setBusy($("#translateBtn"), false);
    $("#translateInput").value = source;
    updateTranslateCount();
    $("#translateOutput").innerHTML = renderMarkdown(stripTranslationLabel(markdown));
    const candidateText = translateDirection === "zh2en" ? markdown : source;
    const rows = await buildCandidates(extractWords(candidateText, true), false);
    translateCandidates.length = 0;
    translateCandidates.push(...rows);
    renderCandidates("translate");
    $("#wordCount").textContent = `${rows.length} 个可查词，${rows.filter((row) => row.status === "new").length} 个待加入`;
    showTranslateResult(false);
  };
  window.__enghelper.previewTranslateLoading = (source) => {
    translateUi.requestId += 1;
    $("#translateInput").blur();
    if (typeof source === "string") {
      $("#translateInput").value = source;
      updateTranslateCount();
    }
    setBusy($("#translateBtn"), true, "翻译中…");
    showTranslateLoading();
  };
  window.__enghelper.previewOcr = async (words, images) => {
    ocrUi.requestId += 1;
    setBusy($("#startOcr"), false);
    const { rows, fuzzyRows } = await resolveOcrWords(words);
    ocrCandidates.length = 0;
    ocrCandidates.push(...rows);
    ocrFuzzy.length = 0;
    ocrFuzzy.push(...fuzzyRows);
    resetOcrPhrases();
    renderCandidates("ocr");
    renderOcrFuzzy();
    rememberOcrStats(images || ocrImages.length || 2, words.length);
    showOcrResult();
  };
  window.__enghelper.previewOcrLoading = () => {
    ocrUi.requestId += 1;
    setBusy($("#startOcr"), true, "识别中…");
    const loadingText = $("#ocrLoadingText");
    if (loadingText) loadingText.textContent = "正在识别…";
    showOcrLoading();
  };
}
