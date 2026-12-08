#!/usr/bin/env node
/*
 * Headless test for OCR typo recovery:
 *  - visual substitutions (clrone -> drone) stay in 识别结果 with an amber tag,
 *  - r=2 fuzzy matches get their own 模糊匹配 list with the original token,
 *  - glued tokens ("liveperformance") are split into dictionary words,
 *  - no-match rows are grey but selectable as English-only entries,
 *  - clicking a row opens the candidate sheet and picking replaces the word,
 *  - 加入选中的匹配词 adds the chosen entries to the current wordbook.
 *
 *   node mobile/scripts/mobile_ocr_fuzzy_test.js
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
const PORT = 8815;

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
    console.log("SKIP OCR fuzzy test: mobile/www/fuzzy.bin 不存在");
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

    await page.evaluate(async () => {
      window.__enghelper.switchTab("ocr");
      await window.__enghelper.previewOcr(
        ["receive", "clrone", "recieve", "definately", "qzxqzx", "liveperformance"], 2);
    });
    await sleep(800);

    const state = await page.evaluate(() => {
      const main = Array.from(document.querySelectorAll("#ocrCandidates .cand")).map((row) => ({
        word: row.querySelector(".cand-word").textContent.replace(/\[.*$/, "").trim(),
        status: row.querySelector(".cand-status").textContent.trim(),
        classes: row.querySelector(".cand-status").className,
        color: getComputedStyle(row.querySelector(".cand-status")).backgroundColor,
      }));
      const fuzzy = Array.from(document.querySelectorAll("#ocrFuzzyList .cand")).map((row) => ({
        word: row.querySelector(".cand-word").textContent.replace(/\[.*$/, "").trim(),
        original: row.querySelector(".ocr-fuzzy-original")?.textContent.trim() || "",
        status: row.querySelector(".cand-status").textContent.trim(),
        disabled: row.querySelector("input").disabled,
        middleDisabled: row.querySelector(".ocr-fuzzy-main").disabled,
      }));
      return {
        main,
        fuzzy,
        visible: !document.querySelector("#ocrFuzzyBlock").hidden,
        count: document.querySelector("#ocrFuzzyCount").textContent.trim(),
      };
    });

    const drone = state.main.find((row) => row.word === "drone");
    check("visual substitution clrone -> drone stays in 识别结果",
      Boolean(drone) && drone.classes.includes("corrected"), drone);
    check("substituted word keeps 新词 with an amber tag",
      Boolean(drone) && drone.status === "新词" && drone.color === "rgb(254, 243, 199)", drone);

    const recieve = state.fuzzy.find((row) => row.original.includes("recieve"));
    const definately = state.fuzzy.find((row) => row.original.includes("definately"));
    const unmatched = state.fuzzy.find((row) => row.original === "");
    check("r=2 matches get the 模糊匹配 list", state.visible && Boolean(recieve) && Boolean(definately), state.fuzzy);
    check("fuzzy rows show the original OCR word in grey",
      recieve.word === "receive" && recieve.original === "原词 recieve" &&
        definately.word === "definitely" && definately.original === "原词 definately", state.fuzzy);
    check("unmatched token stays grey but can be selected for an English-only import",
      Boolean(unmatched) && unmatched.status === "无匹配" && !unmatched.disabled && unmatched.middleDisabled,
      unmatched);
    check("fuzzy count includes the English-only fallback",
      state.count.startsWith("3 个待加入"), state.count);

    const live = state.main.find((row) => row.word === "live");
    const performance = state.main.find((row) => row.word === "performance");
    check("glued OCR token splits into dictionary words",
      Boolean(live) && Boolean(performance), state.main.map((row) => row.word));

    await page.evaluate(() => document.querySelector("#ocrFuzzyList .ocr-fuzzy-main").click());
    await page.waitForFunction(() => !document.querySelector("#sheet").classList.contains("hidden"), { timeout: 5000 });
    await sleep(250);
    const options = await page.evaluate(() =>
      Array.from(document.querySelectorAll("#sheetContent .fuzzy-option")).map((node) => ({
        word: node.querySelector("b").textContent,
        active: node.classList.contains("active"),
      })));
    check("clicking the middle opens every r=2 candidate",
      options.length > 2 && options[0].word === "receive" && options[0].active, options.slice(0, 4));

    await page.evaluate(() => {
      const options = document.querySelectorAll("#sheetContent .fuzzy-option");
      if (options.length > 1) options[1].click();
    });
    await sleep(400);
    const replaced = await page.evaluate(() =>
      Array.from(document.querySelectorAll("#ocrFuzzyList .cand"))
        .map((row) => row.querySelector(".cand-word").textContent.replace(/\[.*$/, "").trim()));
    check("picking a candidate replaces the row", replaced[0] === "believe", replaced);

    await page.evaluate(() => document.querySelector("#addOcrFuzzy").click());
    await sleep(500);
    const added = await page.evaluate(() => ({
      words: window.__enghelper.state.books[0].entries.map((entry) => entry.word.toLowerCase()),
      fuzzy: Array.from(document.querySelectorAll("#ocrFuzzyList .cand"))
        .map((row) => row.querySelector(".cand-status").textContent.trim()),
      main: Array.from(document.querySelectorAll("#ocrCandidates .cand"))
        .map((row) => row.querySelector(".cand-status").textContent.trim()),
    }));
    check("加入选中的匹配词 adds only the checked fuzzy rows",
      added.words.includes("believe") && added.words.includes("definitely") && !added.words.includes("drone"), added.words);
    check("added fuzzy rows switch to 已加入 and stay visible",
      added.fuzzy[0] === "已加入" && added.fuzzy[1] === "已加入", added.fuzzy);

    await page.evaluate(() => document.querySelector("#ocrWordList").click());
    await page.waitForSelector("#wlBuild", { timeout: 5000 });
    await page.click("#wlBuild");
    await sleep(600);
    const wordList = await page.evaluate(() => document.querySelector("#wlOutput").value);
    await page.evaluate(() => {
      const row = Array.from(document.querySelectorAll("#ocrFuzzyList .cand"))
        .find((node) => node.querySelector(".cand-status").textContent.trim() === "无匹配");
      const input = row && row.querySelector("input");
      if (input && !input.disabled) input.click();
    });
    await page.evaluate(() => document.querySelector("#addOcrFuzzy").click());
    await sleep(500);
    const englishOnly = await page.evaluate(() =>
      window.__enghelper.state.books[0].entries
        .filter((entry) => entry.word === "qzxqzx")
        .map((entry) => ({ word: entry.word, translation: entry.translation })));
    check("unmatched token imports as an English-only entry",
      englishOnly.length === 1 && englishOnly[0].translation === "", englishOnly);

    check("识别词表 includes the fuzzy-matched words",
      wordList.includes("believe") && wordList.includes("definitely") && wordList.includes("drone"),
      wordList.split("\n").slice(0, 8));

    check("no page errors", errors.length === 0, errors.slice(0, 3));

    await browser.close();
    if (failed) {
      console.log(`${failed} OCR fuzzy check(s) failed`);
      process.exitCode = 1;
    } else {
      console.log("all OCR fuzzy checks passed");
    }
  } finally {
    cleanup();
  }
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
