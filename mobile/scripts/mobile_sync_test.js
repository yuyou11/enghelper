#!/usr/bin/env node
/*
 * End-to-end test for mobile internet sync.
 *
 * Starts a throwaway sync server + static server, drives the real mobile UI
 * with Puppeteer, registers a sync account, uploads a word and verifies it
 * through the pull API.  Requires the dev-only Puppeteer install:
 *
 *   cd .cache/pptr && npm install puppeteer@23
 */
const path = require("path");
const os = require("os");
const fs = require("fs");
const { spawn } = require("child_process");

const ROOT = path.resolve(__dirname, "..", "..");  // repository root
const WWW = path.join(ROOT, "mobile", "www");
const PUPPETEER_DIR = path.join(ROOT, ".cache", "pptr");
const INVITE = "TESTCODE12";
const INVITE_HASH = require("crypto").createHash("sha256").update(INVITE).digest("hex");
const STATIC_PORT = 8766;
const SYNC_PORT = 8791;

process.env.PUPPETEER_CACHE_DIR = path.join(PUPPETEER_DIR, ".puppeteer");
const puppeteer = require(path.join(PUPPETEER_DIR, "node_modules", "puppeteer"));

const LOCAL_CHROME = path.join(PUPPETEER_DIR, "chrome-linux64", "chrome");
const CHROME_EXECUTABLE = process.env.PUPPETEER_EXECUTABLE_PATH ||
  (fs.existsSync(LOCAL_CHROME) ? LOCAL_CHROME : undefined);

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function waitForUrl(url, timeoutMs, init) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(url, init);
      if (response.ok) return response;
    } catch (error) {
      /* retry */
    }
    await sleep(150);
  }
  return null;
}

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "enghelper-sync-test-"));
  const syncServer = spawn(
    "python3",
    [
      path.join(ROOT, "server", "enghelper_sync.py"),
      "--host", "127.0.0.1",
      "--port", String(SYNC_PORT),
      "--db", path.join(tmp, "sync.db"),
      "--invite-hash", INVITE_HASH,
    ],
    { stdio: ["ignore", "ignore", "pipe"] }
  );
  const staticServer = spawn(
    "python3",
    ["-m", "http.server", String(STATIC_PORT), "--bind", "127.0.0.1", "--directory", WWW],
    { stdio: "ignore" }
  );
  const cleanup = () => {
    for (const child of [syncServer, staticServer]) {
      try { child.kill("SIGTERM"); } catch (error) { /* ignore */ }
    }
    fs.rmSync(tmp, { recursive: true, force: true });
  };
  process.on("exit", cleanup);

  let browser = null;
  try {
    const health = await waitForUrl(`http://127.0.0.1:${SYNC_PORT}/health`, 8000);
    if (!health) throw new Error("同步服务端启动失败");
    const staticReady = await waitForUrl(`http://127.0.0.1:${STATIC_PORT}/index.html`, 8000);
    if (!staticReady) throw new Error("静态服务器启动失败");

    browser = await puppeteer.launch({
      headless: "new",
      executablePath: CHROME_EXECUTABLE,
      args: ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu", "--password-store=basic"],
      env: { ...process.env, HOME: path.join(PUPPETEER_DIR, ".home") },
    });
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", (error) => errors.push("pageerror: " + error.message));
    page.on("console", (message) => {
      if (message.type() === "error") errors.push("console: " + message.text());
    });
    await page.setViewport({ width: 390, height: 844, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
    await page.goto(`http://127.0.0.1:${STATIC_PORT}/index.html`, { waitUntil: "networkidle0" });
    await page.waitForFunction(() => document.querySelector("#bookHint").textContent !== "加载中…", { timeout: 15000 });

    // Point the hard-coded cloud address at the throwaway local server.
    await page.evaluate((url) => window.__enghelper.sync.setServer(url), `http://127.0.0.1:${SYNC_PORT}`);

    // Register a cloud account through the account page.
    await page.click("#settingsBtn");
    await page.click('[data-settings-page="account"]');
    await page.click("#accountToRegister");
    await page.waitForSelector("#accountInvite", { visible: true, timeout: 3000 });
    await page.type("#accountUsername", "mobtest");
    await page.type("#accountPassword", "secret1");
    await page.type("#accountInvite", INVITE);
    await page.click("#accountRegister");
    await page.waitForFunction(
      () => !!window.__enghelper.sync.state().token &&
        window.__enghelper.state.account &&
        window.__enghelper.state.account.username === "mobtest",
      { timeout: 15000 }
    );
    await page.click("#settingsBack");

    // A regression check for the post-login DOM error toast.
    await page.click('[data-settings-page="account"]');
    await page.click("#accountLogout");
    await page.waitForFunction(() => !!document.querySelector("#accountLogin"), { timeout: 5000 });
    await page.$eval("#accountUsername", (input) => { input.value = "mobtest"; });
    await page.type("#accountPassword", "secret1");
    await page.click("#accountLogin");
    await page.waitForFunction(
      () => !!window.__enghelper.sync.state().token &&
        window.__enghelper.state.account &&
        window.__enghelper.state.account.username === "mobtest",
      { timeout: 15000 }
    );
    const loginToast = await page.evaluate(() => document.querySelector("#toast").textContent);
    if (/失败|Cannot set/.test(loginToast)) throw new Error("登录成功但出现错误提示：" + loginToast);
    console.log("login toast:", loginToast);
    await page.click("#settingsBack");

    await page.click('[data-settings-page="sync"]');
    await page.waitForFunction(() => document.querySelector("#settingsDetailTitle").textContent === "互联网数据同步", { timeout: 3000 });
    const connected = await page.evaluate(() => ({
      token: window.__enghelper.sync.state().token.slice(0, 4),
      server: window.__enghelper.sync.state().server,
      enabled: window.__enghelper.sync.state().enabled,
    }));
    console.log("connected:", connected);

    await page.click("#syncEnabled");
    await page.waitForFunction(
      () => window.__enghelper.sync.state().enabled && !!window.__enghelper.sync.state().lastSync,
      { timeout: 15000 }
    );

    // Add one word through the normal app path; the debounce should upload it.
    await page.evaluate(async () => {
      const api = window.__enghelper;
      const entry = await api.Dict.lookup("abandon");
      api.addEntries([entry], "查词");
    });
    await sleep(2500);

    const token = await page.evaluate(() => window.__enghelper.sync.state().token);
    const pull = await waitForUrl(
      `http://127.0.0.1:${SYNC_PORT}/api/v1/sync/pull?since=0&limit=300`,
      5000,
      { headers: { Authorization: "Bearer " + token } }
    );
    if (!pull) throw new Error("拉取云端数据失败");
    const data = await pull.json();
    const words = (data.changes || [])
      .filter((change) => change.type === "entry" && !change.deleted)
      .map((change) => (change.payload && change.payload.word || "").toLowerCase());
    console.log("cloud words:", words);
    if (!words.includes("abandon")) throw new Error("词条没有同步到服务器");

    // Avatar: change the cloud account avatar, then apply one changed by
    // another device.
    await page.evaluate(() => {
      const api = window.__enghelper;
      const stamp = "2026-11-17 19:00:00.123";
      api.state.account.avatar = "🦊";
      api.state.account.avatarUpdatedAt = stamp;
      api.save();
    });
    await page.evaluate(() => window.__enghelper.sync.cycle(false));
    await sleep(1200);
    const profilePull = await waitForUrl(
      `http://127.0.0.1:${SYNC_PORT}/api/v1/sync/pull?since=0&limit=300`,
      5000,
      { headers: { Authorization: "Bearer " + token } }
    );
    const profileData = await profilePull.json();
    const profile = (profileData.changes || []).find((change) => change.type === "profile");
    if (!profile || profile.avatar !== "🦊") throw new Error("头像没有同步到服务器");
    console.log("cloud avatar:", profile.avatar);

    await fetch(`http://127.0.0.1:${SYNC_PORT}/api/v1/sync/push`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
      body: JSON.stringify({
        device_id: "other-device-avatar",
        books: [],
        entries: [],
        profile: { avatar: "🐼", updated_at: "2099-01-01 00:00:00" },
      }),
    });
    await page.evaluate(() => window.__enghelper.sync.cycle(true));
    await page.waitForFunction(
      () => window.__enghelper.state.account && window.__enghelper.state.account.avatar === "🐼",
      { timeout: 15000 }
    );
    console.log("remote avatar applied: true");

    // Pull a remote deletion with a tiny second client and apply it here.
    await fetch(`http://127.0.0.1:${SYNC_PORT}/api/v1/sync/push`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
      body: JSON.stringify({
        device_id: "other-device",
        books: [],
        entries: [{ book_id: data.changes.find((c) => c.type === "book").id, word: "abandon", deleted: true, updated_at: "2099-01-01 00:00:00", payload: null }],
      }),
    });
    await page.evaluate(() => window.__enghelper.sync.cycle(true));
    await page.waitForFunction(
      () => !window.__enghelper.state.books.some((book) => book.entries.some((entry) => entry.word === "abandon")),
      { timeout: 15000 }
    );
    console.log("remote deletion applied: true");

    const status = await page.evaluate(() => document.querySelector("#syncStatus").textContent);
    console.log("sync status:", status);

    // The engine must go idle after a cycle.  Its own persist() used to call
    // scheduleSyncUpload(), which set syncAgain and re-ran the cycle forever
    // (the status line flickered every ~1.5 s and lastSync kept moving).
    await sleep(2500);
    const idleBefore = await page.evaluate(() => document.querySelector("#syncStatus").textContent);
    await sleep(4000);
    const idleAfter = await page.evaluate(() => document.querySelector("#syncStatus").textContent);
    if (idleAfter !== idleBefore) {
      throw new Error(`同步状态仍在自触发：${idleBefore} -> ${idleAfter}`);
    }
    console.log("sync idle: true");

    if (errors.length) throw new Error("页面错误：" + errors.join(" | "));
    console.log("mobile sync test OK");
  } finally {
    if (browser) await browser.close();
    cleanup();
  }
})().catch((error) => {
  console.error("FAILED:", error.message);
  process.exit(1);
});
