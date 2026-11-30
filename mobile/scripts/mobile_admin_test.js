#!/usr/bin/env node
/*
 * End-to-end test for the mobile administrator tools (设置 → 管理员).
 *
 * Starts a throwaway sync server (with an administrator invite and a private
 * dictionary overlay), drives the real mobile UI with Puppeteer, then checks
 * 词库扩容 / 词库修改 against the server API.  Requires the dev-only install:
 *
 *   cd .cache/pptr && npm install puppeteer@23
 *
 * The real ECDICT database is used read-only when present, so base-dictionary
 * editing is covered too; overlay writes always land in a temp file.
 */
const path = require("path");
const os = require("os");
const fs = require("fs");
const crypto = require("crypto");
const { spawn } = require("child_process");

const ROOT = path.resolve(__dirname, "..", "..");  // repository root
const WWW = path.join(ROOT, "mobile", "www");
const OUT = path.join(ROOT, "docs", "mobile-screenshots");
const PUPPETEER_DIR = path.join(ROOT, ".cache", "pptr");
const BASE_DB = path.join(ROOT, "data", "ecdict.db");

const INVITE = "TESTCODE12";
const ADMIN_INVITE = "ADMINTEST12";
const INVITE_HASH = crypto.createHash("sha256").update(INVITE).digest("hex");
const ADMIN_INVITE_HASH = crypto.createHash("sha256").update(ADMIN_INVITE).digest("hex");
const STATIC_PORT = 8768;
const SYNC_PORT = 8793;

process.env.PUPPETEER_CACHE_DIR = path.join(PUPPETEER_DIR, ".puppeteer");
const puppeteer = require(path.join(PUPPETEER_DIR, "node_modules", "puppeteer"));

const LOCAL_CHROME = path.join(PUPPETEER_DIR, "chrome-linux64", "chrome");
const CHROME_EXECUTABLE = process.env.PUPPETEER_EXECUTABLE_PATH ||
  (fs.existsSync(LOCAL_CHROME) ? LOCAL_CHROME : undefined);

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

let failedChecks = 0;

function check(name, ok, detail) {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail !== undefined ? " " + JSON.stringify(detail) : ""}`);
  if (!ok) failedChecks += 1;
  process.exitCode = failedChecks ? 1 : 0;
}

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

async function waitText(page, selector, needle, timeoutMs = 8000) {
  await page.waitForFunction(
    (sel, text) => {
      const node = document.querySelector(sel);
      return Boolean(node) && node.textContent.includes(text);
    },
    { timeout: timeoutMs },
    selector,
    needle
  );
}

async function setValue(page, selector, value) {
  await page.$eval(
    selector,
    (node, next) => {
      node.value = next;
      node.dispatchEvent(new Event("input", { bubbles: true }));
    },
    value
  );
}

async function tap(page, selector) {
  await page.$eval(selector, (node) => node.scrollIntoView({ block: "center" }));
  await sleep(200);
  await page.click(selector);
}

async function waitToastGone(page) {
  await page.waitForFunction(
    () => {
      const toast = document.querySelector("#toast");
      return !toast || !toast.classList.contains("show");
    },
    { timeout: 8000 }
  );
  await sleep(300);
}

async function apiJson(url, token, init) {
  const headers = Object.assign({ Accept: "application/json" }, (init && init.headers) || {});
  if (token) headers.Authorization = "Bearer " + token;
  const response = await fetch(url, Object.assign({}, init, { headers }));
  let data = {};
  try {
    data = await response.json();
  } catch (error) {
    data = {};
  }
  return { status: response.status, data };
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "enghelper-admin-test-"));
  const syncArgs = [
    path.join(ROOT, "server", "enghelper_sync.py"),
    "--host", "127.0.0.1",
    "--port", String(SYNC_PORT),
    "--db", path.join(tmp, "sync.db"),
    "--invite-hash", INVITE_HASH,
    "--admin-invite-hash", ADMIN_INVITE_HASH,
    "--dict-overlay", path.join(tmp, "dict-overlay.db"),
  ];
  if (fs.existsSync(BASE_DB)) syncArgs.push("--dict-db", BASE_DB);
  const syncServer = spawn("python3", syncArgs, { stdio: ["ignore", "ignore", "pipe"] });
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
    const ready = await waitForUrl(`http://127.0.0.1:${STATIC_PORT}/index.html`, 8000);
    if (!ready) throw new Error("本地静态服务器启动失败");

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
    await page.waitForFunction(
      () => document.querySelector("#bookHint").textContent !== "加载中…",
      { timeout: 15000 }
    );
    await page.evaluate((url) => window.__enghelper.sync.setServer(url), `http://127.0.0.1:${SYNC_PORT}`);

    // -- register an administrator through the account page ------------------
    await page.click("#settingsBtn");
    await page.click('[data-settings-page="account"]');
    await page.click("#accountToRegister");
    await page.waitForSelector("#accountInvite", { visible: true, timeout: 3000 });
    await page.type("#accountUsername", "boss");
    await page.type("#accountPassword", "secret1");
    await page.type("#accountInvite", ADMIN_INVITE);
    await tap(page, "#accountRegister");
    await page.waitForFunction(
      () => !!window.__enghelper.sync.state().token &&
        window.__enghelper.state.account &&
        window.__enghelper.state.account.username === "boss" &&
        window.__enghelper.state.account.isAdmin === true,
      { timeout: 15000 }
    );
    const token = await page.evaluate(() => window.__enghelper.sync.state().token);
    check("administrator registration sets isAdmin", Boolean(token));

    await page.click("#settingsBack");
    await page.waitForFunction(
      () => !document.querySelector("#adminSettingsRow").hidden,
      { timeout: 5000 }
    );
    check("admin row is visible for an administrator", true);
    await waitToastGone(page);
    await page.screenshot({ path: path.join(OUT, "17-admin-settings.png") });

    // -- 词库扩容: stage two entries, update one, then save -------------------
    await page.click('[data-settings-page="admin"]');
    await page.waitForFunction(
      () => document.querySelector("#settingsDetailTitle").textContent === "管理员",
      { timeout: 5000 }
    );
    await sleep(600);
    await page.screenshot({ path: path.join(OUT, "18-admin-home.png") });
    await page.click("#adminAddOpen");
    await page.waitForFunction(
      () => document.querySelector("#settingsDetailTitle").textContent === "词库扩容",
      { timeout: 5000 }
    );

    await page.type("#adminAdd-word", "zymurgy");
    await page.type("#adminAdd-phonetic", "'zaimә:dʒi");
    await page.type("#adminAdd-pos", "n.");
    await page.type("#adminAdd-tag", "gre");
    await setValue(page, "#adminAdd-translation", "n. 酿造学\nn. 酿造工艺");
    await setValue(page, "#adminAdd-collins", "3");
    await page.click("#adminStageBtn");
    await waitText(page, "#adminStageStatus", "已加入列表：zymurgy");

    await page.type("#adminAdd-word", "zymurgical");
    await setValue(page, "#adminAdd-translation", "a. 酿造学的");
    await page.type("#adminAdd-tag", "gre");
    await page.click("#adminStageBtn");
    await waitText(page, "#adminStageStatus", "已加入列表：zymurgical");

    let staged = await page.evaluate(() => window.__enghelper.admin.state().pending);
    check("two staged entries", staged.length === 2, staged.map((item) => item.word));

    // Tap the first row, edit it in the form and use 更新选中.
    await page.click('[data-admin-row="0"]');
    check(
      "tapping a staged row fills the form",
      (await page.$eval("#adminAdd-word", (node) => node.value)) === "zymurgy"
    );
    await setValue(page, "#adminAdd-translation", "n. 酿造学（已更新）");
    await setValue(page, "#adminAdd-oxford", "4");
    await page.click("#adminUpdateBtn");
    await waitText(page, "#adminStageStatus", "已更新「zymurgy」");
    staged = await page.evaluate(() => window.__enghelper.admin.state().pending);
    check(
      "update keeps one row and rewrites its fields",
      staged.length === 2 &&
        staged[0].translation === "n. 酿造学（已更新）" &&
        staged[0].oxford === 4,
      staged[0]
    );

    // 删除选中 removes the second row; add it back before saving.
    await page.click('[data-admin-row="1"]');
    await page.click("#adminRemoveBtn");
    await waitText(page, "#adminStageStatus", "已从列表移除「zymurgical」");
    staged = await page.evaluate(() => window.__enghelper.admin.state().pending);
    check("remove drops the selected row", staged.length === 1, staged.length);
    await page.type("#adminAdd-word", "zymurgical");
    await setValue(page, "#adminAdd-translation", "a. 酿造学的");
    await page.type("#adminAdd-tag", "gre");
    await page.click("#adminStageBtn");

    await waitToastGone(page);
    await sleep(400);
    await page.screenshot({ path: path.join(OUT, "19-admin-add.png") });
    await tap(page, "#adminSaveStaged");
    await waitText(page, "#adminSaveStatus", "已写入云端词典", 15000);
    const stagedAfterSave = await page.evaluate(() => window.__enghelper.admin.state().pending);
    check("staged list clears after saving", stagedAfterSave.length === 0);

    const added = await apiJson(
      `http://127.0.0.1:${SYNC_PORT}/api/v1/dict/admin/entry?word=zymurgy`, token
    );
    check(
      "server stored every field of the new entry",
      added.status === 200 &&
        added.data.found === true &&
        added.data.source === "overlay" &&
        added.data.entry.translation.includes("已更新") &&
        added.data.entry.pos === "n." &&
        added.data.entry.tag === "gre" &&
        added.data.entry.collins === 3 &&
        added.data.entry.oxford === 4,
      added.data.entry
    );

    // -- 词库修改: search the overlay entry, edit and save --------------------
    await page.click("#settingsBack");
    await page.waitForFunction(
      () => document.querySelector("#settingsDetailTitle").textContent === "管理员",
      { timeout: 5000 }
    );
    check("back arrow returns to the admin home", true);
    await page.click("#adminEditOpen");
    await page.waitForFunction(
      () => document.querySelector("#settingsDetailTitle").textContent === "词库修改",
      { timeout: 5000 }
    );
    await page.type("#adminSearchInput", "zymurgy");
    await page.click("#adminSearchBtn");
    await page.waitForFunction(
      () => window.__enghelper.admin.state().results.length > 0,
      { timeout: 15000 }
    );
    const results = await page.evaluate(() => window.__enghelper.admin.state().results);
    check(
      "search finds the new entry",
      results.some((item) => item.word === "zymurgy" && item.source === "云端"),
      results.slice(0, 3)
    );

    await page.click('[data-admin-word="zymurgy"]');
    await waitText(page, "#adminSource", "云端覆盖层", 15000);
    const loaded = await page.evaluate(() => ({
      word: document.querySelector("#adminEdit-word").value,
      translation: document.querySelector("#adminEdit-translation").value,
      collins: document.querySelector("#adminEdit-collins").value,
      readOnly: document.querySelector("#adminEdit-word").readOnly,
    }));
    check(
      "editor loads the full server record",
      loaded.word === "zymurgy" &&
        loaded.translation.includes("已更新") &&
        loaded.collins === "3" &&
        loaded.readOnly === true,
      loaded
    );

    await setValue(page, "#adminEdit-translation", "n. 酿造学；酿造工艺（手机端修改）");
    await setValue(page, "#adminEdit-frq", "12000");
    await waitToastGone(page);
    await sleep(400);
    await page.screenshot({ path: path.join(OUT, "20-admin-edit.png") });
    await tap(page, "#adminSaveEdit");
    await waitText(page, "#adminEditStatus", "已保存", 15000);

    const edited = await apiJson(
      `http://127.0.0.1:${SYNC_PORT}/api/v1/dict/admin/entry?word=zymurgy`, token
    );
    check(
      "modification is written back with untouched fields preserved",
      edited.status === 200 &&
        edited.data.entry.translation.includes("手机端修改") &&
        edited.data.entry.frq === 12000 &&
        edited.data.entry.collins === 3 &&
        edited.data.entry.phonetic === "'zaimә:dʒi",
      edited.data.entry
    );

    // -- editing a base-dictionary word (requires data/ecdict.db) -----------
    if (fs.existsSync(BASE_DB)) {
      await setValue(page, "#adminSearchInput", "abandon");
      await page.click("#adminSearchBtn");
      await page.waitForFunction(
        () => window.__enghelper.admin.state().results.some((item) => item.word === "abandon"),
        { timeout: 20000 }
      );
      await page.click('[data-admin-word="abandon"]');
      await waitText(page, "#adminSource", "ECDICT 基础库", 15000);
      const base = await page.evaluate(() => ({
        word: document.querySelector("#adminEdit-word").value,
        translation: document.querySelector("#adminEdit-translation").value,
        definition: document.querySelector("#adminEdit-definition").value,
      }));
      check(
        "base entries load every field for editing",
        base.word === "abandon" && base.translation.length > 0 && base.definition.length > 0,
        { word: base.word, translation: base.translation.slice(0, 30) }
      );
    } else {
      console.log("SKIP base-dictionary editing (data/ecdict.db missing)");
    }

    // -- invite management: generate a user code, then a custom admin code --
    await page.click("#settingsBack");
    await page.waitForFunction(
      () => document.querySelector("#settingsDetailTitle").textContent === "管理员",
      { timeout: 5000 }
    );
    await page.waitForFunction(
      () => /内置|自定义|未启用/.test(document.querySelector("#inviteUserStatus").textContent),
      { timeout: 8000 }
    );
    check(
      "invite status lists both kinds",
      (await page.$eval("#inviteUserStatus", (n) => n.textContent)).includes("内置") &&
        (await page.$eval("#inviteAdminStatus", (n) => n.textContent)).includes("内置")
    );

    await tap(page, '[data-invite-generate="user"]');
    await page.waitForSelector("#inviteCodeValue", { visible: true, timeout: 8000 });
    const userCode = await page.$eval("#inviteCodeValue", (n) => n.textContent.trim());
    await tap(page, "#inviteDone");
    await page.waitForFunction(
      () => document.querySelector("#sheet").classList.contains("hidden"),
      { timeout: 5000 }
    );
    check("generated a user invite", /^[A-Z0-9]{12}$/.test(userCode), userCode);
    check(
      "invite status switches to custom",
      (await page.$eval("#inviteUserStatus", (n) => n.textContent)).includes("自定义")
    );

    const newUser = await apiJson(
      `http://127.0.0.1:${SYNC_PORT}/api/v1/register`, "", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: "newbie", password: "secret1", invite: userCode }),
      }
    );
    check("rotated user invite works", newUser.status === 200 && newUser.data.is_admin === false, newUser.status);
    const oldUser = await apiJson(
      `http://127.0.0.1:${SYNC_PORT}/api/v1/register`, "", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: "oldie", password: "secret1", invite: INVITE }),
      }
    );
    check("old user invite is rejected", oldUser.status === 403, oldUser.data);

    await tap(page, '[data-invite-custom="admin"]');
    await page.waitForSelector("#askInput", { visible: true, timeout: 5000 });
    await page.$eval("#askInput", (node) => { node.value = "adm-in-new-1"; });
    await tap(page, "#askOk");
    await page.waitForSelector("#inviteCodeValue", { visible: true, timeout: 8000 });
    const adminCode = await page.$eval("#inviteCodeValue", (n) => n.textContent.trim());
    await tap(page, "#inviteDone");
    await page.waitForFunction(
      () => document.querySelector("#sheet").classList.contains("hidden"),
      { timeout: 5000 }
    );
    check("custom admin invite is normalised", adminCode === "ADMINNEW1", adminCode);

    const newAdmin = await apiJson(
      `http://127.0.0.1:${SYNC_PORT}/api/v1/register`, "", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: "boss2", password: "secret1", invite: adminCode }),
      }
    );
    check("rotated admin invite creates an admin", newAdmin.status === 200 && newAdmin.data.is_admin === true, newAdmin.status);
    const oldAdmin = await apiJson(
      `http://127.0.0.1:${SYNC_PORT}/api/v1/register`, "", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: "boss3", password: "secret1", invite: ADMIN_INVITE }),
      }
    );
    check("old admin invite is rejected", oldAdmin.status === 403, oldAdmin.data);

    // -- non-administrators never see the page ------------------------------
    await page.click("#settingsBack");
    await page.evaluate(() => {
      window.__enghelper.state.account.isAdmin = false;
      window.__enghelper.renderSettingsHome();
    });
    const hiddenForUser = await page.evaluate(() => ({
      rowHidden: document.querySelector("#adminSettingsRow").hidden,
      available: window.__enghelper.admin.available(),
    }));
    check(
      "admin row disappears for a normal account",
      hiddenForUser.rowHidden === true && hiddenForUser.available === false,
      hiddenForUser
    );
    await page.evaluate(() => {
      window.__enghelper.state.account.isAdmin = true;
      window.__enghelper.renderSettingsHome();
    });

    const unexpected = errors.filter(
      (line) => !/Failed to load resource/.test(line)
    );
    check("no unexpected browser errors", unexpected.length === 0, unexpected.slice(0, 4));
  } catch (error) {
    console.error(error);
    check("test run completed", false, String(error && error.stack ? error.stack : error));
  } finally {
    if (browser) {
      try {
        await browser.close();
      } catch (error) {
        /* ignore */
      }
    }
    await sleep(200);
    cleanup();
  }
})();
