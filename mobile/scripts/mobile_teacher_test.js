#!/usr/bin/env node
/*
 * Teacher-edition smoke test.
 *
 * Copies mobile/www to a temporary directory, switches the build variant to
 * "teacher" exactly like scripts/build_apk.sh does, and verifies that the
 * check-in feature is gone: no floating button, no calendar on the account
 * page, and the check-in entry point is a no-op.
 *
 *   node scripts/mobile_teacher_test.js
 */
const path = require("path");
const { spawn } = require("child_process");
const fs = require("fs");
const os = require("os");

const ROOT = path.resolve(__dirname, "..", "..");  // repository root
const WWW = path.join(ROOT, "mobile", "www");
const OUT = path.join(ROOT, "docs", "mobile-screenshots");
const PUPPETEER_DIR = path.join(ROOT, ".cache", "pptr");

process.env.PUPPETEER_CACHE_DIR = path.join(PUPPETEER_DIR, ".puppeteer");

const puppeteer = require(path.join(PUPPETEER_DIR, "node_modules", "puppeteer"));

const LOCAL_CHROME = path.join(PUPPETEER_DIR, "chrome-linux64", "chrome");
const CHROME_EXECUTABLE = process.env.PUPPETEER_EXECUTABLE_PATH ||
  (fs.existsSync(LOCAL_CHROME) ? LOCAL_CHROME : undefined);

let failedChecks = 0;

function check(name, ok, detail) {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? " " + JSON.stringify(detail) : ""}`);
  if (!ok) {
    failedChecks += 1;
    process.exitCode = 1;
  }
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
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
  fs.mkdirSync(OUT, { recursive: true });
  const stage = fs.mkdtempSync(path.join(os.tmpdir(), "enghelper-teacher-"));
  fs.cpSync(WWW, stage, { recursive: true });
  fs.writeFileSync(
    path.join(stage, "variant.js"),
    'window.ENGHELPER_VARIANT = "teacher";\n' +
      'document.documentElement.classList.add("variant-teacher");\n'
  );

  const server = spawn("python3", [
    "-m", "http.server", "8766", "--bind", "127.0.0.1", "--directory", stage,
  ], { stdio: "ignore" });
  const cleanup = () => {
    try { server.kill("SIGTERM"); } catch (error) { /* ignore */ }
    try { fs.rmSync(stage, { recursive: true, force: true }); } catch (error) { /* ignore */ }
  };
  process.on("exit", cleanup);

  try {
    const ready = await waitForServer("http://127.0.0.1:8766/index.html", 8000);
    if (!ready) throw new Error("本地静态服务器启动失败");

    const browser = await puppeteer.launch({
      headless: "new",
      executablePath: CHROME_EXECUTABLE,
      args: ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu", "--password-store=basic"],
      env: { ...process.env, HOME: path.join(PUPPETEER_DIR, ".home") },
    });
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", (error) => errors.push("pageerror: " + error.message));
    page.on("console", (message) => {
      if (message.type() !== "error") return;
      const text = message.text();
      if (text.includes("Failed to load resource") && text.includes("ERR_CERT")) return;
      errors.push("console: " + text);
    });
    await page.setViewport({ width: 390, height: 844, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
    await page.goto("http://127.0.0.1:8766/index.html", { waitUntil: "networkidle0" });
    await page.waitForFunction(() => document.querySelector("#bookHint").textContent !== "加载中…", { timeout: 15000 });

    const variantState = await page.evaluate(() => ({
      variant: window.__enghelper.VARIANT,
      version: window.__enghelper.VERSION,
      title: document.title,
      brand: document.querySelector("#brandName").textContent,
      hasFab: Boolean(document.querySelector("#checkinFab")),
      checkinEnabled: window.__enghelper.checkinEnabled(),
      openResult: window.__enghelper.openCheckin(),
      overlayHidden: document.querySelector("#reciteOverlay").classList.contains("hidden"),
    }));
    check("teacher build reports the teacher variant",
      variantState.variant === "teacher" && variantState.title.includes("教师版") &&
        variantState.brand.includes("教师版"), variantState);
    check("teacher build removes the check-in entry point",
      !variantState.hasFab && variantState.checkinEnabled === false &&
        variantState.openResult === false && variantState.overlayHidden, variantState);

    await page.click('.nav-btn[data-tab="library"]');
    await sleep(300);
    await page.screenshot({ path: path.join(OUT, "24-teacher-library.png") });

    // Pretend the teacher is logged in so the account page renders its
    // calendar slot _if_ the variant still had one.
    await page.evaluate(() => {
      const api = window.__enghelper;
      api.state.account = {
        username: "teacher_demo",
        created_at: "2026-09-01 08:00:00",
        last_login_at: "2026-11-24 09:00:00",
        avatar: "",
      };
      api.state.session = { at: "2026-11-24 09:00:00" };
      api.state.sync.token = "teacher-test-token";
      api.state.sync.username = "teacher_demo";
      api.renderHeader();
    });
    await page.evaluate(() => document.querySelector("#settingsBtn").click());
    await sleep(300);
    await page.evaluate(() => document.querySelector('[data-settings-page="account"]').click());
    await sleep(400);

    const accountState = await page.evaluate(() => {
      const panel = document.querySelector("#accountPanel");
      return {
        title: document.querySelector("#settingsDetailTitle").textContent,
        hasCalendar: Boolean(panel.querySelector(".checkin-card, #checkinCardSlot")),
        mentionsCheckin: panel.textContent.includes("打卡"),
        hasLogout: Boolean(document.querySelector("#accountLogout")),
        avatar: Boolean(document.querySelector("#accountAvatarBtn")),
      };
    });
    check("teacher account page has no check-in calendar or records",
      accountState.title === "账户" && !accountState.hasCalendar &&
        !accountState.mentionsCheckin, accountState);
    check("teacher account page still shows the normal profile controls",
      accountState.hasLogout && accountState.avatar, accountState);

    await page.screenshot({ path: path.join(OUT, "25-teacher-account.png") });

    check("teacher build has no page errors", errors.length === 0, errors);
    await browser.close();
  } finally {
    cleanup();
  }

  console.log(failedChecks ? `\n${failedChecks} check(s) failed` : "\nall teacher checks passed");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
