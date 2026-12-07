#!/usr/bin/env node
/*
 * Headless test for the mobile state layer (wordbook storage v2).
 *
 *   node mobile/scripts/mobile_state_test.js
 *
 * Covers: v1 -> v2 migration (currentId + entry dedupe), the WeakMap word
 * index, snapshot/cloud-dict separation into auxiliary storage, no-op saves,
 * and persistence across reloads.  Uses the browser preview shim, so no
 * Android device is required.
 */
const path = require("path");
const { spawn } = require("child_process");
const fs = require("fs");

const ROOT = path.resolve(__dirname, "..", "..");
const WWW = path.join(ROOT, "mobile", "www");
const PUPPETEER_DIR = path.join(ROOT, ".cache", "pptr");
process.env.PUPPETEER_CACHE_DIR = path.join(PUPPETEER_DIR, ".puppeteer");

const puppeteer = require(path.join(PUPPETEER_DIR, "node_modules", "puppeteer"));
const LOCAL_CHROME = path.join(PUPPETEER_DIR, "chrome-linux64", "chrome");
const CHROME = process.env.PUPPETEER_EXECUTABLE_PATH ||
  (fs.existsSync(LOCAL_CHROME) ? LOCAL_CHROME : undefined);
const PORT = 8769;

let failed = 0;
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function check(name, ok, detail) {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? " " + JSON.stringify(detail) : ""}`);
  if (!ok) failed += 1;
}

async function waitForServer(url, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(url);
      if (response.ok) return true;
    } catch (error) {
      /* retry */
    }
    await sleep(150);
  }
  return false;
}

(async () => {
  const server = spawn("python3", ["-m", "http.server", String(PORT), "--bind", "127.0.0.1", "--directory", WWW], {
    stdio: "ignore",
  });
  const cleanup = () => {
    try { server.kill("SIGTERM"); } catch (error) { /* ignore */ }
  };
  process.on("exit", cleanup);

  try {
    if (!(await waitForServer(`http://127.0.0.1:${PORT}/index.html`, 8000))) {
      throw new Error("本地静态服务器启动失败");
    }
    const browser = await puppeteer.launch({
      headless: "new",
      executablePath: CHROME,
      args: ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu", "--password-store=basic"],
      env: { ...process.env, HOME: path.join(PUPPETEER_DIR, ".home") },
    });
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text());
    });
    await page.setViewport({ width: 390, height: 844, deviceScaleFactor: 2, isMobile: true, hasTouch: true });

    const boot = async () => {
      await page.goto(`http://127.0.0.1:${PORT}/index.html`, { waitUntil: "networkidle0" });
      await page.waitForFunction(
        () => document.querySelector("#bookHint").textContent !== "加载中…",
        { timeout: 20000 },
      );
      await sleep(300);
    };

    await boot();

    // A v1 state: duplicate word (case-only), current stored by name, and the
    // sync snapshot / cloud-dict cache still inside the main file.
    await page.evaluate(() => {
      const legacy = {
        version: 1,
        books: [{
          id: "b1", name: "旧词库", created_at: "2026-01-01 00:00:00", updated_at: "2026-01-01 00:00:00",
          entries: [
            { word: "apple", translation: "苹果", added_at: "2026-01-01 00:00:00", updated_at: "2026-01-01 00:00:00", mastered: false },
            { word: "Apple", translation: "苹果（新）", added_at: "2026-01-02 00:00:00", updated_at: "2026-01-02 00:00:00", mastered: true },
            { word: "banana", translation: "香蕉", added_at: "2026-01-01 00:00:00", updated_at: "2026-01-01 00:00:00", mastered: false },
          ],
        }],
        current: "旧词库",
        settings: {},
        sync: { snapshot: { books: { b1: { name: "旧词库", entries: { apple: "abc12345" } } } }, token: "", deviceId: "d1" },
        dict: { version: 5, entries: { apple: ["apple", "", "苹果", "", "", 0] }, deleted: {}, syncedAt: "2026-01-01 00:00:00" },
        checkins: {}, checkinSeen: {},
      };
      localStorage.setItem("enghelper.data", JSON.stringify(legacy));
      localStorage.removeItem("enghelper.aux.sync-snapshot");
      localStorage.removeItem("enghelper.aux.dict-cache");
    });
    await page.reload({ waitUntil: "networkidle0" });
    await page.waitForFunction(
      () => document.querySelector("#bookHint").textContent !== "加载中…",
      { timeout: 20000 },
    );
    await sleep(400);

    const migrated = await page.evaluate(() => {
      const api = window.__enghelper;
      const book = api.state.books[0];
      const main = JSON.parse(localStorage.getItem("enghelper.data") || "{}");
      return {
        version: api.state.version,
        currentId: api.state.currentId,
        current: api.state.current,
        bookId: book && book.id,
        words: book ? book.entries.map((entry) => [entry.word, entry.mastered]) : [],
        hasApple: api.bookHasWord(book, "APPLE"),
        hasMissing: api.bookHasWord(book, "missing"),
        indexSize: api.wordIndexFor(book).size,
        mainHasDict: Object.prototype.hasOwnProperty.call(main, "dict"),
        mainHasSnapshot: Boolean(main.sync && main.sync.snapshot),
        auxSnapshot: localStorage.getItem("enghelper.aux.sync-snapshot"),
        auxDict: localStorage.getItem("enghelper.aux.dict-cache"),
        dictVersion: api.state.dict.version,
      };
    });

    check("v1 state migrates to v2", migrated.version === 2, migrated.version);
    check("current wordbook is stored by id",
      migrated.currentId === "b1" && migrated.current === "旧词库" && migrated.bookId === "b1",
      { currentId: migrated.currentId, current: migrated.current, bookId: migrated.bookId });
    check("load deduplicates by lower-case word (keeps newer copy)",
      JSON.stringify(migrated.words) === JSON.stringify([["Apple", true], ["banana", false]]),
      migrated.words);
    check("word index answers case-insensitively",
      migrated.hasApple === true && migrated.hasMissing === false && migrated.indexSize === 2,
      { hasApple: migrated.hasApple, hasMissing: migrated.hasMissing, indexSize: migrated.indexSize });
    check("sync snapshot and dict cache leave the main state file",
      migrated.mainHasDict === false && migrated.mainHasSnapshot === false &&
        Boolean(migrated.auxSnapshot) && Boolean(migrated.auxDict) && migrated.dictVersion === 5,
      migrated);

    const writes = await page.evaluate(async () => {
      const api = window.__enghelper;
      const calls = { main: 0, aux: 0 };
      const originalMain = Bridge.saveData.bind(Bridge);
      const originalAux = Bridge.saveAux.bind(Bridge);
      Bridge.saveData = (json) => { calls.main += 1; return originalMain(json); };
      Bridge.saveAux = (name, json) => { calls.aux += 1; return originalAux(name, json); };

      const book = api.state.books[0];
      const duplicate = api.addEntries([{ word: "APPLE", translation: "重复" }], "测试");
      const added = api.addEntries([{ word: "cherry", translation: "樱桃" }], "测试");
      await api.saveNow();
      const first = { ...calls };
      await api.saveNow();
      const second = { ...calls };
      const main = JSON.parse(localStorage.getItem("enghelper.data") || "{}");
      return {
        duplicate: duplicate.added,
        skipped: added.skipped.concat(duplicate.skipped),
        added: added.added,
        words: book.entries.map((entry) => entry.word),
        indexSize: api.wordIndexFor(book).size,
        first,
        second,
        mainHasDict: Object.prototype.hasOwnProperty.call(main, "dict"),
        mainHasSnapshot: Boolean(main.sync && main.sync.snapshot),
      };
    });

    check("adding a duplicate is skipped by the index",
      writes.duplicate.length === 0 && writes.skipped.length === 1 && writes.added.length === 1 &&
        writes.indexSize === 3,
      writes);
    check("a no-op save does not rewrite the state file",
      writes.second.main === writes.first.main && writes.second.aux === writes.first.aux,
      { first: writes.first, second: writes.second });
    check("main state stays free of caches after an edit",
      writes.mainHasDict === false && writes.mainHasSnapshot === false, writes);

    const renamed = await page.evaluate(async () => {
      const api = window.__enghelper;
      const book = api.state.books[0];
      book.name = "改名词库";
      api.setCurrentBook(book);
      await api.saveNow();
      return {
        currentId: api.state.currentId,
        current: api.state.current,
        isCurrent: api.isCurrentBook(book),
        main: JSON.parse(localStorage.getItem("enghelper.data") || "{}"),
      };
    });
    check("renaming the current book keeps its id",
      renamed.currentId === "b1" && renamed.current === "改名词库" &&
        renamed.isCurrent === true && renamed.main.currentId === "b1",
      renamed);

    await page.reload({ waitUntil: "networkidle0" });
    await page.waitForFunction(
      () => document.querySelector("#bookHint").textContent !== "加载中…",
      { timeout: 20000 },
    );
    await sleep(300);
    const reloaded = await page.evaluate(() => {
      const api = window.__enghelper;
      const book = api.state.books[0];
      return {
        version: api.state.version,
        currentId: api.state.currentId,
        current: api.state.current,
        words: book.entries.map((entry) => entry.word),
        dictVersion: api.state.dict.version,
        snapshotBooks: Object.keys(api.state.sync.snapshot.books || {}),
      };
    });
    check("state, aux caches and currentId survive a reload",
      reloaded.version === 2 && reloaded.currentId === "b1" &&
        reloaded.current === "改名词库" &&
        JSON.stringify(reloaded.words) === JSON.stringify(["Apple", "banana", "cherry"]) &&
        reloaded.dictVersion === 5 && reloaded.snapshotBooks.includes("b1"),
      reloaded);
    check("no page errors", errors.length === 0, errors.slice(0, 3));

    await browser.close();
    if (failed) {
      console.log(`${failed} state check(s) failed`);
      process.exitCode = 1;
    } else {
      console.log("all state checks passed");
    }
  } finally {
    cleanup();
  }
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
