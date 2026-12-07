#!/usr/bin/env node
/*
 * Headless test for fuzzy lookup (BK-tree index + miss UI).
 *
 *   node mobile/scripts/mobile_fuzzy_test.js
 *
 * Serves mobile/www, loads the generated fuzzy.bin, and checks spelling
 * suggestions for a few typos plus the "猜你想找" rows on a real miss.
 * Skipped when fuzzy.bin is absent so a fresh checkout can run the rest.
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
const PORT = 8812;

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
    } catch (error) { /* retry */ }
    await sleep(150);
  }
  return false;
}

(async () => {
  if (!fs.existsSync(path.join(WWW, "fuzzy.bin"))) {
    console.log("SKIP fuzzy test: mobile/www/fuzzy.bin 不存在");
    console.log("     先运行 python3 mobile/scripts/build_fuzzy_index.py");
    return;
  }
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
    page.on("pageerror", (error) => errors.push("pageerror: " + error.message));
    page.on("console", (message) => {
      if (message.type() !== "error") return;
      const text = message.text();
      if (text.includes("Failed to load resource") || text.includes("ERR_CERT")) return;
      errors.push("console: " + text);
    });
    await page.setViewport({ width: 390, height: 844, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
    await page.goto(`http://127.0.0.1:${PORT}/index.html`, { waitUntil: "networkidle0" });
    await page.waitForFunction(() => document.querySelector("#bookHint").textContent !== "加载中…", { timeout: 20000 });

    const data = await page.evaluate(async () => {
      const api = window.__enghelper;
      const ok = await api.Fuzzy.ensure();
      const suggest = async (word) => (await api.Fuzzy.suggest(word, 6)).map((entry) => entry.word);
      return {
        ok,
        recieve: await suggest("recieve"),
        definately: await suggest("definately"),
        acommodate: await suggest("acommodate"),
        seperate: await suggest("seperate"),
        shortTypo: await suggest("apx"),
        junk: await suggest("qzxqzx"),
        chinese: await suggest("你好"),
      };
    });
    check("fuzzy index loads", data.ok === true, data.ok);
    check("recieve -> receive", data.recieve[0] === "receive", data.recieve);
    check("definately -> definitely", data.definately[0] === "definitely", data.definately);
    check("acommodate -> accommodate", data.acommodate[0] === "accommodate", data.acommodate);
    check("seperate -> separate", data.seperate[0] === "separate", data.seperate);
    check("no suggestions for junk", data.junk.length === 0, data.junk);
    check("no suggestions for Chinese", data.chinese.length === 0, data.chinese);
    check("short typos stay meaningful (one edit)", data.shortTypo.length <= 6, data.shortTypo);

    await page.evaluate(() => {
      const input = document.querySelector("#searchInput");
      input.value = "recieve";
      input.dispatchEvent(new Event("input", { bubbles: true }));
      document.querySelector("#searchBtn").click();
    });
    await page.waitForFunction(
      () => Boolean(document.querySelector("#lookupResults .suggest-title")),
      { timeout: 15000 });
    await sleep(350);
    const ui = await page.evaluate(() => ({
      title: document.querySelector("#lookupResults .suggest-title").textContent.trim(),
      words: Array.from(document.querySelectorAll("#lookupResults .word-item .word"))
        .map((node) => node.textContent.replace(/\[.*$/, "").trim()),
      message: document.querySelector("#lookupResults .empty-block").textContent.replace(/\s+/g, " ").trim(),
      status: document.querySelector("#searchStatus").textContent.trim(),
    }));
    check("miss shows the 猜你想找 heading", ui.title === "猜你想找", ui.title);
    check("miss lists receive first", ui.words[0] === "receive", ui.words.slice(0, 4));
    check("miss message stays on one line",
      ui.message === "词典里没有找到「recieve」", ui.message);

    await page.click("#lookupResults .word-item [data-open-word]");
    await page.waitForFunction(
      () => !document.querySelector("#sheet").classList.contains("hidden"),
      { timeout: 5000 });
    await sleep(250);
    const detail = await page.evaluate(() =>
      document.querySelector("#sheetContent").textContent.replace(/\s+/g, " ").trim());
    check("clicking a suggestion opens its word card", detail.includes("receive"), detail.slice(0, 80));
    await page.evaluate(() => document.querySelector("#sheetClose").click());
    await sleep(200);

    await page.evaluate(() => {
      const input = document.querySelector("#searchInput");
      input.value = "receive";
      input.dispatchEvent(new Event("input", { bubbles: true }));
      document.querySelector("#searchBtn").click();
    });
    await page.waitForFunction(
      () => document.querySelector("#searchStatus").textContent.includes("找到"),
      { timeout: 10000 });
    const exact = await page.evaluate(() => ({
      hasSuggestTitle: Boolean(document.querySelector("#lookupResults .suggest-title")),
      rows: document.querySelectorAll("#lookupResults .word-item").length,
    }));
    check("exact lookup is unchanged (no suggestion block)",
      exact.hasSuggestTitle === false && exact.rows > 0, exact);

    /* ------------------------------- explicit 模糊 mode (peer of prefix) */
    await page.evaluate(() => {
      const input = document.querySelector("#searchInput");
      input.value = "";
      input.dispatchEvent(new Event("input", { bubbles: true }));
      document.querySelector("#searchBtn").click();
    });
    await page.waitForFunction(
      () => document.querySelector("#tab-lookup").dataset.lookup === "idle",
      { timeout: 5000 });
    await sleep(300);
    await page.evaluate(() => document.querySelector('[data-mode="fuzzy"]').click());
    const chipActive = await page.evaluate(() =>
      document.querySelector('[data-mode="fuzzy"]').classList.contains("active"));
    check("模糊 is a fourth mode chip", chipActive === true, chipActive);

    const fuzzyMode = async (word) => {
      await page.evaluate((value) => {
        const input = document.querySelector("#searchInput");
        input.value = value;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        document.querySelector("#searchBtn").click();
      }, word);
      await sleep(500);
      return page.evaluate(() => ({
        status: document.querySelector("#searchStatus").textContent.trim(),
        words: Array.from(document.querySelectorAll("#lookupResults .word-item .word"))
          .map((node) => node.textContent.replace(/\[.*$/, "").trim()),
        empty: (document.querySelector("#lookupResults .empty-block") || {}).textContent?.replace(/\s+/g, " ").trim() || "",
      }));
    };

    const fuzzyMiss = await fuzzyMode("recieve");
    check("模糊 mode lists near words",
      fuzzyMiss.status.includes("拼写相近") && fuzzyMiss.words[0] === "receive",
      fuzzyMiss);
    const fuzzyExact = await fuzzyMode("receive");
    check("模糊 mode keeps the exact word first",
      fuzzyExact.status.includes("拼写相近") && fuzzyExact.words[0] === "receive",
      fuzzyExact);
    const fuzzyChinese = await fuzzyMode("你好");
    check("模糊 mode explains that Chinese is unsupported",
      fuzzyChinese.empty.includes("只支持英文"), fuzzyChinese);

    check("no page errors", errors.length === 0, errors.slice(0, 3));

    await browser.close();
    if (failed) {
      console.log(`${failed} fuzzy check(s) failed`);
      process.exitCode = 1;
    } else {
      console.log("all fuzzy checks passed");
    }
  } finally {
    cleanup();
  }
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
