#!/usr/bin/env node
/*
 * Headless mobile-UI test + screenshots.
 *
 * Serves mobile/www, drives it with Puppeteer (Chromium), exercises the
 * dictionary / wordbook / candidate flows and writes screenshots to
 * docs/mobile-screenshots/.  Requires the dev-only install in .cache/pptr:
 *
 *   cd .cache/pptr && npm install puppeteer@23
 *
 * KDE's OSCrypt backend talks to KWallet, and a locked wallet makes every
 * launch stall 25-50 s, so force the basic password store: headless runs must
 * not depend on whether the desktop session happens to be unlocked.  Set
 * PUPPETEER_EXECUTABLE_PATH to override the browser.
 *
 * Not needed to build the APK.
 */
const path = require("path");
const { spawn } = require("child_process");
const fs = require("fs");

const ROOT = path.resolve(__dirname, "..", "..");  // repository root
const WWW = path.join(ROOT, "mobile", "www");
const OUT = path.join(ROOT, "docs", "mobile-screenshots");
const PUPPETEER_DIR = path.join(ROOT, ".cache", "pptr");

process.env.PUPPETEER_CACHE_DIR = path.join(PUPPETEER_DIR, ".puppeteer");

const puppeteer = require(path.join(PUPPETEER_DIR, "node_modules", "puppeteer"));

// The download in puppeteer's own cache never finished on this machine, so the
// browser usually lives in .cache/pptr/chrome-linux64; let puppeteer resolve
// its pinned build only when that copy is missing.
const LOCAL_CHROME = path.join(PUPPETEER_DIR, "chrome-linux64", "chrome");
const CHROME_EXECUTABLE = process.env.PUPPETEER_EXECUTABLE_PATH ||
  (fs.existsSync(LOCAL_CHROME) ? LOCAL_CHROME : undefined);
// Chrome 132+ dropped --headless=old; the dev cache now ships a current build,
// so new headless is the default.  ENGHELPER_HEADLESS=old is only useful with
// an older Chrome for Testing (131 and below).
const OLD_HEADLESS = (process.env.ENGHELPER_HEADLESS || "new") === "old";

const SENTENCE = "It is never too late to abandon a habit that no longer serves you.";
const DEMO_MARKDOWN = [
  "**译文**",
  "放弃一个不再适合你的习惯，永远都不算晚。",
  "",
  "**要点**",
  "- **abandon**：放弃、抛弃，比 give up 更书面。",
  "- **habit**：习惯；常用搭配 break a habit。",
  "- **serve**：此处指“对……有用、适合”。",
].join("\n");
const OCR_WORDS = ["benefit", "curious", "delicate", "enormous", "fragile", "generous", "genuine", "hesitate", "abandon", "running", "studies"];
const SEED_WORDS = ["abandon", "abundant", "accumulate", "accurate", "achieve", "adapt", "adequate", "advocate", "aesthetic", "ambiguous"];

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

let failedChecks = 0;

function check(name, ok, detail) {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? " " + JSON.stringify(detail) : ""}`);
  if (!ok) {
    failedChecks += 1;
    process.exitCode = 1;
  }
}

async function switchTo(page, tab) {
  await page.click(`.nav-btn[data-tab="${tab}"]`);
  await page.waitForFunction((name) => {
    const active = document.querySelector(".tab.active");
    return active && active.id === "tab-" + name;
  }, { timeout: 5000 }, tab);
  await sleep(200);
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
  const server = spawn("python3", ["-m", "http.server", "8765", "--bind", "127.0.0.1", "--directory", WWW], {
    stdio: "ignore",
  });
  const cleanup = () => {
    try { server.kill("SIGTERM"); } catch (error) { /* ignore */ }
  };
  process.on("exit", cleanup);

  try {
    const ready = await waitForServer("http://127.0.0.1:8765/index.html", 8000);
    if (!ready) throw new Error("本地静态服务器启动失败");

    const browser = await puppeteer.launch({
      headless: OLD_HEADLESS ? false : "new",
      executablePath: CHROME_EXECUTABLE,
      args: [
        ...(OLD_HEADLESS ? ["--headless=old"] : []),
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--disable-gpu",
        "--password-store=basic",  // skip KWallet: a hung kwalletd6 blocks startup
      ],
      env: { ...process.env, HOME: path.join(PUPPETEER_DIR, ".home") },
    });
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", (error) => errors.push("pageerror: " + error.message));
    page.on("console", (message) => {
      if (message.type() !== "error") return;
      const text = message.text();
      // The pinned self-signed CA cannot be verified by Chromium, so the
      // opportunistic cloud requests log a resource error; that is expected.
      if (text.includes("Failed to load resource") && text.includes("ERR_CERT")) return;
      errors.push("console: " + text);
    });
    await page.setViewport({ width: 390, height: 844, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
    await page.goto("http://127.0.0.1:8765/index.html", { waitUntil: "networkidle0" });
    await page.waitForFunction(() => document.querySelector("#bookHint").textContent !== "加载中…", { timeout: 15000 });

    // Seed a realistic library through the same code path the UI uses.
    const seedResult = await page.evaluate(async (words) => {
      const api = window.__enghelper;
      const book = api.state.books[0];
      book.name = "四级核心词";
      api.setCurrentBook(book);
      const rows = [];
      for (const word of words) {
        const entry = await api.Dict.lookup(word);
        if (entry) rows.push(entry);
      }
      const result = api.addEntries(rows, "查词");
      book.entries[2].mastered = true;
      book.entries[4].mastered = true;
      api.save();
      return { added: result.added.length, total: book.entries.length };
    }, SEED_WORDS);
    console.log("seeded library:", seedResult);

    // --- dictionary sanity checks -------------------------------------
    const dictChecks = await page.evaluate(async () => {
      const api = window.__enghelper;
      const abandon = await api.Dict.lookup("abandon");
      const running = await api.Dict.lookup("running");
      const studies = await api.Dict.lookup("studies");
      const unknown = await api.Dict.lookup("qxzzvbnm");
      const prefix = await api.Dict.search("aban", "prefix");
      const chinese = await api.Dict.search("放弃", "exact");
      const historySearch = await api.Dict.search("历史", "prefix");
      return {
        chineseFirst: historySearch.length ? historySearch[0].word : "",
        chineseTotal: historySearch.total,
        abandon: abandon && abandon.translation.includes("放弃"),
        runningLemma: running && running.lemma,
        studiesLemma: studies && studies.lemma,
        unknown: unknown === null,
        prefixCount: prefix.length,
        prefixWords: prefix.slice(0, 5).map((item) => item.word),
        chineseCount: chinese.length,
        chineseHasAbandon: chinese.some((item) => item.word === "abandon"),
        extraction: api.extractWords("It is never too late to abandon a habit, curious!", true),
      };
    });
    console.log("dict checks:", JSON.stringify(dictChecks, null, 2));

    // --- 0. lookup idle: centered hero, card outline hidden --------------
    // Headless Chromium holds the initial CSS animation until the first input;
    // nudge it so the tab's fade-in has finished before the screenshot.
    await page.mouse.move(195, 300);
    await sleep(300);
    const idleHero = await page.evaluate(() => {
      const hero = document.querySelector("#lookupHero");
      const panel = document.querySelector("#searchPanel");
      const content = document.querySelector("#lookupContent");
      const stage = document.querySelector(".lookup-stage");
      const greeting = document.querySelector("#lookupGreeting");
      const name = greeting.querySelector(".greeting-name");
      const h = hero.getBoundingClientRect();
      const s = stage.getBoundingClientRect();
      return {
        mode: document.querySelector("#tab-lookup").dataset.lookup,
        contentDisplay: getComputedStyle(content).display,
        cardBg: getComputedStyle(panel).backgroundColor,
        cardBorder: getComputedStyle(panel).borderTopColor,
        chipsHeight: Math.round(document.querySelector("#modeChips").getBoundingClientRect().height),
        centerDelta: Math.round((h.top + h.height / 2) - (s.top + s.height / 2)),
        stageHeight: Math.round(s.height),
        greeting: greeting.textContent.trim(),
        greetingHeight: Math.round(greeting.getBoundingClientRect().height),
        nameColor: name ? getComputedStyle(name).color : "",
      };
    });
    await page.screenshot({ path: path.join(OUT, "00-lookup-idle.png") });
    check("lookup idle: centered hero, guest greeting, outline hidden",
      idleHero.mode === "idle" && idleHero.contentDisplay === "none" &&
        idleHero.cardBg === "rgba(0, 0, 0, 0)" && idleHero.cardBorder === "rgba(0, 0, 0, 0)" &&
        idleHero.chipsHeight > 20 && Math.abs(idleHero.centerDelta) <= 2 &&
        idleHero.stageHeight > 500 && idleHero.greeting === "Hello, 游客" &&
        idleHero.greetingHeight > 20 && idleHero.nameColor === "rgb(37, 99, 235)", idleHero);

    const greetings = await page.evaluate(() => {
      const api = window.__enghelper;
      const read = () => {
        const name = document.querySelector("#lookupGreeting .greeting-name");
        return {
          text: document.querySelector("#lookupGreeting").textContent.trim(),
          color: name ? getComputedStyle(name).color : "",
        };
      };
      api.state.account = { username: "小明", avatar: "", isAdmin: false };
      api.state.session = { at: "2026-11-20 12:00:00" };
      api.state.sync.token = "demo-token";
      api.renderHeader();
      const normal = read();
      api.state.account.isAdmin = true;
      api.renderHeader();
      const admin = read();
      api.state.account = null;
      api.state.session = null;
      api.state.sync.token = "";
      api.renderHeader();
      const guest = read();
      return { normal, admin, guest };
    });
    check("lookup greeting: blue user, gold admin, guest fallback",
      greetings.normal.text === "Hello, 小明" && greetings.normal.color === "rgb(37, 99, 235)" &&
        greetings.admin.text === "Hello, admin 小明" && greetings.admin.color === "rgb(200, 150, 22)" &&
        greetings.guest.text === "Hello, 游客", greetings);

    // --- 1. lookup tab: dock to the top, results card appears -----------
    await page.type("#searchInput", "abandon");
    await page.click("#searchBtn");
    await page.waitForSelector(".word-item", { timeout: 10000 });
    await sleep(500);
    const activeDock = await page.evaluate(() => {
      const panel = document.querySelector("#searchPanel");
      const content = document.querySelector("#lookupContent");
      const p = panel.getBoundingClientRect();
      const c = content.getBoundingClientRect();
      return {
        mode: document.querySelector("#tab-lookup").dataset.lookup,
        chipsHeight: Math.round(document.querySelector("#modeChips").getBoundingClientRect().height),
        greetingHeight: Math.round(document.querySelector("#lookupGreeting").getBoundingClientRect().height),
        contentShown: content.classList.contains("is-shown"),
        panelTop: Math.round(p.top),
        contentTop: Math.round(c.top),
        cardBg: getComputedStyle(panel).backgroundColor,
        rows: content.querySelectorAll("#lookupResults .word-item").length,
      };
    });
    check("lookup active: docked, greeting and chips hidden, result card visible",
      activeDock.mode === "active" && activeDock.chipsHeight <= 1 && activeDock.greetingHeight <= 1 &&
        activeDock.contentShown && activeDock.cardBg !== "rgba(0, 0, 0, 0)" &&
        activeDock.contentTop > activeDock.panelTop && activeDock.rows > 0, activeDock);
    await page.screenshot({ path: path.join(OUT, "01-lookup.png") });

    // --- 2. word detail sheet ------------------------------------------
    await page.click(".word-item .main");
    await page.waitForFunction(() => !document.querySelector("#sheet").classList.contains("hidden"));
    await sleep(350);
    await page.screenshot({ path: path.join(OUT, "02-word-sheet.png") });
    await page.click("#sheetClose");
    await page.waitForFunction(() => document.querySelector("#sheet").classList.contains("hidden"));
    await sleep(320);

    // --- 2b. Chinese -> English search (history should be first) ---------
    await page.evaluate(() => { document.querySelector("#searchInput").value = "历史"; });
    await page.click("#searchBtn");
    await page.waitForFunction(
      () => document.querySelector(".word-item .word") &&
        document.querySelector(".word-item .word").textContent.includes("history"),
      { timeout: 10000 }
    );
    await sleep(250);
    console.log("chinese first result:", await page.$eval(".word-item .word", (node) => node.textContent.trim()));
    await page.screenshot({ path: path.join(OUT, "08-search-zh.png") });

    // --- 2c. tapping the docked input folds back to the centered hero ----
    await page.click("#searchInput");
    await page.waitForFunction(
      () => document.querySelector("#tab-lookup").dataset.lookup === "idle",
      { timeout: 3000 }
    );
    await sleep(650);
    const heroAgain = await page.evaluate(() => {
      const hero = document.querySelector("#lookupHero");
      const panel = document.querySelector("#searchPanel");
      const content = document.querySelector("#lookupContent");
      const stage = document.querySelector(".lookup-stage");
      const h = hero.getBoundingClientRect();
      const s = stage.getBoundingClientRect();
      return {
        mode: document.querySelector("#tab-lookup").dataset.lookup,
        contentDisplay: getComputedStyle(content).display,
        chipsHeight: Math.round(document.querySelector("#modeChips").getBoundingClientRect().height),
        greetingHeight: Math.round(document.querySelector("#lookupGreeting").getBoundingClientRect().height),
        cardBg: getComputedStyle(panel).backgroundColor,
        centerDelta: Math.round((h.top + h.height / 2) - (s.top + s.height / 2)),
      };
    });
    check("lookup returns to idle hero with greeting",
      heroAgain.mode === "idle" && heroAgain.contentDisplay === "none" &&
        heroAgain.chipsHeight > 20 && heroAgain.greetingHeight > 20 &&
        heroAgain.cardBg === "rgba(0, 0, 0, 0)" &&
        Math.abs(heroAgain.centerDelta) <= 2, heroAgain);
    await page.evaluate(() => {
      const input = document.querySelector("#searchInput");
      input.value = "";
      input.blur();
    });

    // --- 3. AI translation: idle → loading → result → back to idle -------
    await switchTo(page, "translate");
    await sleep(300);
    const translateIdle = await page.evaluate(() => {
      const tab = document.getElementById("tab-translate");
      const hero = document.getElementById("translateHero");
      const stage = document.querySelector(".translate-stage");
      const composer = document.getElementById("translateComposer");
      const input = document.getElementById("translateInput");
      const ai = document.getElementById("translateAiRow");
      const content = document.getElementById("translateContent");
      const h = hero.getBoundingClientRect();
      const s = stage.getBoundingClientRect();
      return {
        mode: tab.dataset.translate,
        aiHeight: Math.round(ai.getBoundingClientRect().height),
        composerBg: getComputedStyle(composer).backgroundColor,
        inputHeight: Math.round(input.getBoundingClientRect().height),
        contentDisplay: getComputedStyle(content).display,
        centerDelta: Math.round((h.top + h.height / 2) - (s.top + s.height / 2)),
      };
    });
    check("translate idle: centered composer with its card",
      translateIdle.mode === "idle" && translateIdle.aiHeight > 20 &&
        translateIdle.composerBg !== "rgba(0, 0, 0, 0)" &&
        translateIdle.inputHeight > 100 && translateIdle.contentDisplay === "none" &&
        Math.abs(translateIdle.centerDelta) <= 2, translateIdle);

    await page.evaluate((sentence) => {
      window.__enghelper.previewTranslateLoading(sentence);
    }, SENTENCE);
    await sleep(450);
    const translateLoading = await page.evaluate(() => {
      const tab = document.getElementById("tab-translate");
      const input = document.getElementById("translateInput");
      const ai = document.getElementById("translateAiRow");
      const loading = document.getElementById("translateLoading");
      const content = document.getElementById("translateContent");
      return {
        mode: tab.dataset.translate,
        aiHeight: Math.round(ai.getBoundingClientRect().height),
        inputHeight: Math.round(input.getBoundingClientRect().height),
        loadingDisplay: getComputedStyle(loading).display,
        spinner: Boolean(loading.querySelector(".spinner")),
        contentOpen: content.classList.contains("is-open"),
        tabScroll: document.querySelector("main").scrollTop,
      };
    });
    check("translate loading: docked, one-line input, spinner",
      translateLoading.mode === "active" && translateLoading.aiHeight === 0 &&
        translateLoading.inputHeight <= 50 && translateLoading.loadingDisplay === "flex" &&
        translateLoading.spinner && translateLoading.contentOpen, translateLoading);

    await page.click("#translateInput");
    await page.waitForFunction(
      () => document.getElementById("tab-translate").dataset.translate === "idle",
      { timeout: 3000 }
    );
    await sleep(650);
    const translateBack = await page.evaluate(() => ({
      input: document.getElementById("translateInput").value,
      inputHeight: Math.round(document.getElementById("translateInput").getBoundingClientRect().height),
      aiHeight: Math.round(document.getElementById("translateAiRow").getBoundingClientRect().height),
      contentDisplay: getComputedStyle(document.getElementById("translateContent")).display,
    }));
    check("translate back to idle keeps the input",
      translateBack.input === SENTENCE && translateBack.inputHeight > 100 &&
        translateBack.aiHeight > 20 && translateBack.contentDisplay === "none", translateBack);

    await page.evaluate(async (sentence, markdown) => {
      await window.__enghelper.previewTranslation(sentence, markdown);
    }, SENTENCE, DEMO_MARKDOWN);
    await sleep(650);
    const translateResult = await page.evaluate(() => ({
      mode: document.getElementById("tab-translate").dataset.translate,
      input: document.getElementById("translateInput").value,
      inputHeight: Math.round(document.getElementById("translateInput").getBoundingClientRect().height),
      aiHeight: Math.round(document.getElementById("translateAiRow").getBoundingClientRect().height),
      cards: Array.from(document.querySelectorAll(".translate-card"))
        .filter((card) => getComputedStyle(card).display !== "none").length,
      candidates: document.querySelectorAll("#translateCandidates .cand").length,
      outputLength: document.getElementById("translateOutput").innerText.trim().length,
    }));
    check("translate result: two cards, input preserved",
      translateResult.mode === "active" && translateResult.input === SENTENCE &&
        translateResult.inputHeight <= 50 && translateResult.aiHeight === 0 &&
        translateResult.cards === 2 && translateResult.candidates > 0 &&
        translateResult.outputLength > 0, translateResult);
    await page.screenshot({ path: path.join(OUT, "03-translate.png") });

    // Back to the centered composer so the model bar is tappable again.
    await page.click("#translateInput");
    await page.waitForFunction(
      () => document.getElementById("tab-translate").dataset.translate === "idle",
      { timeout: 3000 }
    );
    await sleep(500);

    // --- 3b. AI provider / model picker ----------------------------------
    await page.evaluate(() => {
      const provider = window.__enghelper.state.settings.ai.providers.deepseek;
      provider.modelList = ["deepseek-chat", "deepseek-reasoner"];
    });
    await page.click("#aiConfigBar");
    await page.waitForFunction(
      () => !document.querySelector("#sheet").classList.contains("hidden") &&
        document.querySelectorAll("[data-provider]").length === 3,
      { timeout: 5000 }
    );
    await sleep(350);
    await page.screenshot({ path: path.join(OUT, "13-ai-sheet.png") });
    const providerCount = await page.$$eval("[data-provider]", (nodes) => nodes.length);
    await page.click('[data-provider="opencode"]');
    await sleep(250);
    const switchedProvider = await page.evaluate(() => window.__enghelper.state.settings.ai.active);
    await page.click('[data-provider="deepseek"]');
    await sleep(250);
    await page.click('[data-model="deepseek-reasoner"]');
    await sleep(250);
    const pickedModel = await page.evaluate(() => window.__enghelper.state.settings.ai.providers.deepseek.model);
    await page.evaluate(() => window.__handleBack());
    await page.waitForFunction(() => document.querySelector("#sheet").classList.contains("hidden"), { timeout: 5000 });
    await sleep(300);
    console.log("ai picker:", { providerCount, switchedProvider, pickedModel });

    // Clearing the translation input must not focus the field (and open the IME).
    const clearState = await page.evaluate(() => {
      const input = document.querySelector("#translateInput");
      input.value = "abandon";
      input.blur();
      document.querySelector("#clearTranslate").click();
      return { value: input.value, focused: document.activeElement === input };
    });
    check("translation clear only clears (no focus/IME)",
      clearState.value === "" && !clearState.focused, clearState);

    // --- 4. OCR: wordbook bar, local switch controls engine, card, strip, results
    await switchTo(page, "ocr");

    const ocrBookBar = await page.evaluate(() => ({
      title: document.getElementById("ocrBookTitle").textContent,
      label: document.getElementById("ocrBookLabel").textContent,
      engine: document.getElementById("ocrEngineLink").textContent.trim(),
      barText: document.getElementById("ocrBookBar").textContent,
    }));
    check("ocr: recognition page switches wordbooks, not engines",
      ocrBookBar.title === "四级核心词" && ocrBookBar.label.includes("词") &&
        ocrBookBar.engine.includes("识别引擎") && !ocrBookBar.barText.includes("PP-OCRv6"),
      ocrBookBar);

    await page.evaluate(() => {
      const api = window.__enghelper;
      api.state.books.push({
        id: "ocr-pick-test", name: "OCR 测试词库",
        created_at: "2026-11-20 10:00:00", updated_at: "2026-11-20 10:00:00", entries: [],
      });
      api.save();
      api.renderShelf();
    });
    await page.click("#ocrBookBar");
    await page.waitForFunction(
      () => Boolean(document.querySelector('[data-pick-book="ocr-pick-test"]')),
      { timeout: 5000 }
    );
    await sleep(300);
    await page.click('[data-pick-book="ocr-pick-test"]');
    await page.waitForFunction(
      () => window.__enghelper.state.current === "OCR 测试词库",
      { timeout: 5000 }
    );
    await sleep(250);
    const ocrBookSwitched = await page.evaluate(() => ({
      current: window.__enghelper.state.current,
      closed: document.getElementById("sheet").classList.contains("hidden"),
      title: document.getElementById("ocrBookTitle").textContent,
      hint: document.getElementById("bookHint").textContent,
    }));
    check("ocr: picking a wordbook in the sheet switches the current book",
      ocrBookSwitched.current === "OCR 测试词库" && ocrBookSwitched.closed &&
        ocrBookSwitched.title === "OCR 测试词库" &&
        ocrBookSwitched.hint.includes("OCR 测试词库"), ocrBookSwitched);
    await page.evaluate(() => {
      const api = window.__enghelper;
      const current = api.state.books.find((book) => book.name === "四级核心词");
      if (current) api.setCurrentBook(current);
      api.state.books = api.state.books.filter((book) => book.name !== "OCR 测试词库");
      api.save();
      api.renderShelf();
      api.renderHeader();
    });
    await sleep(150);

    const toggledOff = await page.evaluate(() => {
      const input = document.querySelector("#ocrLocalToggle");
      input.checked = false;
      input.dispatchEvent(new Event("change", { bubbles: true }));
      return {
        localEnabled: window.__enghelper.state.settings.ocr.localEnabled,
        label: document.querySelector("#ocrEngineLink").textContent,
        summary: document.querySelector("#ocrSummaryRow").textContent,
      };
    });
    const toggledOn = await page.evaluate(() => {
      const input = document.querySelector("#ocrLocalToggle");
      input.checked = true;
      input.dispatchEvent(new Event("change", { bubbles: true }));
      return {
        localEnabled: window.__enghelper.state.settings.ocr.localEnabled,
        label: document.querySelector("#ocrEngineLink").textContent,
      };
    });
    const settingsOcr = await page.evaluate(() => {
      const text = document.querySelector('[data-settings-body="ocr"]').textContent;
      return {
        hasSwitch: Boolean(document.querySelector("#ocrLocalToggle")),
        hasOptionalLabel: text.includes("百度 OCR（可选）"),
      };
    });
    check("ocr local switch controls the engine",
      toggledOff.localEnabled === false && toggledOff.label.includes("未配置") &&
        toggledOn.localEnabled === true && toggledOn.label.includes("本地") &&
        settingsOcr.hasSwitch && !settingsOcr.hasOptionalLabel,
      { toggledOff, toggledOn, settingsOcr });
    console.log("ocr switch:", { toggledOff, toggledOn, settingsOcr });

    const picker = await page.$("#imagePicker");
    await picker.uploadFile(
      path.join(ROOT, "docs", "mobile-demo", "ocr-sample-1.png"),
      path.join(ROOT, "docs", "mobile-demo", "ocr-sample-2.png")
    );
    await page.waitForFunction(
      () => !document.querySelector("#cropOverlay").classList.contains("hidden") &&
        document.querySelector("#cropTitle").textContent.includes("1/2"),
      { timeout: 15000 }
    );
    await sleep(450);

    // drag the bottom-right handle a little, then capture the crop screen
    const handle = await page.$(".crop-handle.se");
    const handleBox = await handle.boundingBox();
    const boxBefore = await page.$eval("#cropBox", (node) => node.getBoundingClientRect().width);
    if (handleBox) {
      await page.mouse.move(handleBox.x + handleBox.width / 2, handleBox.y + handleBox.height / 2);
      await page.mouse.down();
      await page.mouse.move(handleBox.x + handleBox.width / 2 - 36, handleBox.y + handleBox.height / 2 - 28, { steps: 6 });
      await page.mouse.up();
    }
    await sleep(250);
    const boxAfter = await page.$eval("#cropBox", (node) => node.getBoundingClientRect().width);
    console.log("crop drag:", { before: Math.round(boxBefore), after: Math.round(boxAfter) });
    await page.screenshot({ path: path.join(OUT, "07-crop.png") });

    await page.click("#cropApply");
    await page.waitForFunction(
      () => !document.querySelector("#cropOverlay").classList.contains("hidden") &&
        document.querySelector("#cropTitle").textContent.includes("2/2"),
      { timeout: 15000 }
    );
    await sleep(400);
    await page.click("#cropApply");
    await page.waitForFunction(() => document.querySelectorAll(".thumb").length === 2, { timeout: 15000 });

    // re-crop an existing thumbnail, then cancel to keep the current crop
    await page.click(".thumb img");
    await page.waitForFunction(
      () => !document.querySelector("#cropOverlay").classList.contains("hidden"),
      { timeout: 10000 }
    );
    await sleep(350);
    await page.click("#cropCancel");
    await page.waitForFunction(
      () => document.querySelector("#cropOverlay").classList.contains("hidden"),
      { timeout: 5000 }
    );
    console.log("recrop cancel keeps thumbs:", await page.$$eval(".thumb", (nodes) => nodes.length));

    const ocrIdle = await page.evaluate(() => {
      const tab = document.getElementById("tab-ocr");
      const hero = document.getElementById("ocrHero");
      const stage = document.querySelector(".ocr-stage");
      const top = document.getElementById("ocrTop");
      const bottom = document.getElementById("ocrBottom");
      const content = document.getElementById("ocrContent");
      const thumbs = Array.from(document.querySelectorAll("#thumbs .thumb"));
      const h = hero.getBoundingClientRect();
      const s = stage.getBoundingClientRect();
      return {
        mode: tab.dataset.ocr,
        topHeight: Math.round(top.getBoundingClientRect().height),
        bottomHeight: Math.round(bottom.getBoundingClientRect().height),
        contentDisplay: getComputedStyle(content).display,
        thumbs: thumbs.length,
        thumbWidth: thumbs.length ? Math.round(thumbs[0].getBoundingClientRect().width) : 0,
        centerDelta: Math.round((h.top + h.height / 2) - (s.top + s.height / 2)),
      };
    });
    check("ocr idle: centered image card",
      ocrIdle.mode === "idle" && ocrIdle.topHeight > 20 && ocrIdle.bottomHeight > 100 &&
        ocrIdle.contentDisplay === "none" && ocrIdle.thumbs === 2 &&
        ocrIdle.thumbWidth >= 60 && Math.abs(ocrIdle.centerDelta) <= 2, ocrIdle);

    await page.evaluate(() => window.__enghelper.previewOcrLoading());
    await sleep(450);
    const ocrLoading = await page.evaluate(() => {
      const tab = document.getElementById("tab-ocr");
      const top = document.getElementById("ocrTop");
      const bottom = document.getElementById("ocrBottom");
      const thumbs = Array.from(document.querySelectorAll("#thumbs .thumb"));
      const loading = document.getElementById("ocrLoading");
      const content = document.getElementById("ocrContent");
      return {
        mode: tab.dataset.ocr,
        topHeight: Math.round(top.getBoundingClientRect().height),
        bottomHeight: Math.round(bottom.getBoundingClientRect().height),
        thumbWidth: thumbs.length ? Math.round(thumbs[0].getBoundingClientRect().width) : 0,
        loadingDisplay: getComputedStyle(loading).display,
        spinner: Boolean(loading.querySelector(".spinner")),
        contentOpen: content.classList.contains("is-open"),
      };
    });
    check("ocr loading: compact strip + spinner",
      ocrLoading.mode === "active" && ocrLoading.topHeight <= 1 && ocrLoading.bottomHeight <= 1 &&
        ocrLoading.thumbWidth >= 52 && ocrLoading.thumbWidth <= 60 &&
        ocrLoading.loadingDisplay === "flex" && ocrLoading.spinner && ocrLoading.contentOpen, ocrLoading);

    await page.click("#ocrComposer");
    await page.waitForFunction(
      () => document.getElementById("tab-ocr").dataset.ocr === "idle",
      { timeout: 3000 }
    );
    await sleep(650);
    const ocrBack = await page.evaluate(() => {
      const tab = document.getElementById("tab-ocr");
      const content = document.getElementById("ocrContent");
      const thumbs = Array.from(document.querySelectorAll("#thumbs .thumb"));
      return {
        mode: tab.dataset.ocr,
        contentDisplay: getComputedStyle(content).display,
        thumbs: thumbs.length,
        thumbWidth: thumbs.length ? Math.round(thumbs[0].getBoundingClientRect().width) : 0,
        topHeight: Math.round(document.getElementById("ocrTop").getBoundingClientRect().height),
        bottomHeight: Math.round(document.getElementById("ocrBottom").getBoundingClientRect().height),
      };
    });
    check("ocr back to idle keeps images",
      ocrBack.mode === "idle" && ocrBack.contentDisplay === "none" && ocrBack.thumbs === 2 &&
        ocrBack.thumbWidth >= 60 && ocrBack.topHeight > 20 && ocrBack.bottomHeight > 100, ocrBack);

    await page.evaluate(async (words) => {
      await window.__enghelper.previewOcr(words, 2);
    }, OCR_WORDS);
    await sleep(500);
    const ocrResultState = await page.evaluate(() => {
      const content = document.getElementById("ocrContent");
      const manual = document.getElementById("manualWords");
      const thumbs = Array.from(document.querySelectorAll("#thumbs .thumb"));
      return {
        mode: document.getElementById("tab-ocr").dataset.ocr,
        thumbWidth: thumbs.length ? Math.round(thumbs[0].getBoundingClientRect().width) : 0,
        contentResult: content.classList.contains("is-result"),
        candidates: document.querySelectorAll("#ocrCandidates .cand").length,
        manualVisible: manual.getBoundingClientRect().height > 0,
        manualInCard: Boolean(manual.closest(".card")),
        count: document.getElementById("ocrCount").textContent,
      };
    });
    check("ocr result: compact strip + bare manual input",
      ocrResultState.mode === "active" && ocrResultState.thumbWidth >= 52 &&
        ocrResultState.thumbWidth <= 60 && ocrResultState.contentResult &&
        ocrResultState.candidates > 0 && ocrResultState.manualVisible &&
        !ocrResultState.manualInCard && ocrResultState.count.length > 0, ocrResultState);
    await page.screenshot({ path: path.join(OUT, "04-ocr.png") });

    // --- 4b. recognition word list: standard forms + options --------------
    await page.click("#ocrWordList");
    await page.waitForFunction(() => {
      const node = document.querySelector("#wlOutput");
      return node && node.value.trim().length > 0;
    }, { timeout: 15000 });
    await sleep(400);
    const ocrList = await page.evaluate(() => ({
      lines: document.querySelector("#wlOutput").value.split("\n").filter(Boolean),
      status: document.querySelector("#wlStatus").textContent,
    }));
    console.log("ocr word list:", ocrList.status, "|", ocrList.lines.join(" / "));

    await page.click("#wlPos");
    await page.click("#wlTrans");
    await page.waitForFunction(
      () => /  [a-z]+\./.test(document.querySelector("#wlOutput").value),
      { timeout: 10000 }
    );
    const ocrDetailed = await page.$eval("#wlOutput", (node) => node.value.split("\n").slice(0, 3));
    console.log("ocr word list + pos/gloss:", ocrDetailed);
    await page.screenshot({ path: path.join(OUT, "09-wordlist.png") });

    // --- 4c. unified export button -> format picker -----------------------
    await page.click("#wlExport");
    await page.waitForFunction(() => document.querySelectorAll("[data-export-format]").length === 3, { timeout: 5000 });
    await sleep(300);
    const exportFormats = await page.$$eval("[data-export-format]", (nodes) => nodes.map((node) => node.dataset.exportFormat));
    console.log("export formats:", exportFormats);
    await page.screenshot({ path: path.join(OUT, "11-export.png") });
    await page.click('[data-export-format="docx"]');
    await page.waitForFunction(() => document.querySelector("#toast").textContent.includes("已导出"), { timeout: 10000 });
    console.log("docx export toast:", await page.$eval("#toast", (node) => node.textContent));

    // Build real binaries for offline validation (unzip + XML) outside the browser.
    const binaries = await page.evaluate(async () => {
      const api = window.__enghelper;
      const options = { pos: true, translation: true, shuffle: false, includeMastered: true };
      const { rows } = await api.buildWordList("ocr", options);
      return {
        docx: api.bytesToBase64(api.buildDocx(rows, options, "识别词表")),
        xlsx: api.bytesToBase64(api.buildXlsx(rows, options, "词表")),
        rows: rows.length,
      };
    });
    const verifyDir = path.join(ROOT, ".cache", "verify");
    fs.mkdirSync(verifyDir, { recursive: true });
    fs.writeFileSync(path.join(verifyDir, "wordlist.docx"), Buffer.from(binaries.docx, "base64"));
    fs.writeFileSync(path.join(verifyDir, "wordlist.xlsx"), Buffer.from(binaries.xlsx, "base64"));
    console.log("binary exports written:", binaries.rows, "rows");

    await page.evaluate(() => window.__handleBack());
    await page.waitForFunction(() => document.querySelector("#sheet").classList.contains("hidden"), { timeout: 5000 });
    await sleep(400);

    // --- 4d. tapping the compact image card after results ----------------
    await page.click("#ocrComposer");
    await page.waitForFunction(
      () => document.getElementById("tab-ocr").dataset.ocr === "idle",
      { timeout: 3000 }
    );
    await sleep(650);
    const ocrAfterResultBack = await page.evaluate(() => {
      const tab = document.getElementById("tab-ocr");
      const content = document.getElementById("ocrContent");
      const thumbs = Array.from(document.querySelectorAll("#thumbs .thumb"));
      return {
        mode: tab.dataset.ocr,
        contentDisplay: getComputedStyle(content).display,
        thumbs: thumbs.length,
        thumbWidth: thumbs.length ? Math.round(thumbs[0].getBoundingClientRect().width) : 0,
        topHeight: Math.round(document.getElementById("ocrTop").getBoundingClientRect().height),
        bottomHeight: Math.round(document.getElementById("ocrBottom").getBoundingClientRect().height),
      };
    });
    check("ocr result card tap returns centered with images",
      ocrAfterResultBack.mode === "idle" && ocrAfterResultBack.contentDisplay === "none" &&
        ocrAfterResultBack.thumbs === 2 && ocrAfterResultBack.thumbWidth >= 60 &&
        ocrAfterResultBack.topHeight > 20 && ocrAfterResultBack.bottomHeight > 100, ocrAfterResultBack);

    // Removing a picture after a run must not leave the old summary behind.
    const statsBeforeRemoval = await page.evaluate(
      () => document.getElementById("ocrStatus").textContent
    );
    await page.evaluate(() => document.querySelector("[data-remove-image]").click());
    await sleep(250);
    const statsAfterRemoval = await page.evaluate(() => ({
      thumbs: document.querySelectorAll("#thumbs .thumb").length,
      status: document.getElementById("ocrStatus").textContent,
      total: document.getElementById("imageCount").textContent,
    }));
    check("ocr: removing an image updates the recognition summary",
      statsBeforeRemoval.includes("2 张图片") && statsAfterRemoval.thumbs === 1 &&
        statsAfterRemoval.total === "1 张" &&
        statsAfterRemoval.status.includes("重新识别") &&
        !statsAfterRemoval.status.includes("2 张图片"),
      { statsBeforeRemoval, statsAfterRemoval });

    // --- 5. library shelf: two-column rack + edit mode --------------------
    await page.evaluate(() => {
      const api = window.__enghelper;
      api.state.books.push({
        id: "shelf-test-1", name: "考研高频词",
        created_at: "2026-11-20 10:00:00", updated_at: "2026-11-20 10:00:00", entries: [],
      });
      api.state.books.push({
        id: "shelf-test-2", name: "托福听力生词",
        created_at: "2026-11-20 10:00:00", updated_at: "2026-11-20 10:00:00", entries: [],
      });
      api.save();
      api.renderShelf();
    });
    await switchTo(page, "library");
    await sleep(450);
    const shelfState = await page.evaluate(() => {
      const tab = document.getElementById("tab-library");
      const cards = Array.from(document.querySelectorAll("[data-shelf-book]"));
      const newCard = document.getElementById("shelfNew");
      const rects = cards.slice(0, 4).map((card) => {
        const r = card.getBoundingClientRect();
        return { left: Math.round(r.left), top: Math.round(r.top), width: Math.round(r.width), height: Math.round(r.height) };
      });
      return {
        view: tab.dataset.view,
        count: cards.length,
        names: cards.map((card) => card.textContent.trim()),
        twoColumns: rects.length >= 2 && Math.abs(rects[0].top - rects[1].top) <= 2 &&
          Math.abs(rects[0].left - rects[1].left) > 50,
        cardSize: rects[0],
        newCard: newCard ? {
          background: getComputedStyle(newCard).backgroundColor,
          text: newCard.textContent.trim(),
          svg: Boolean(newCard.querySelector("svg")),
          width: Math.round(newCard.getBoundingClientRect().width),
          height: Math.round(newCard.getBoundingClientRect().height),
        } : null,
        summary: document.getElementById("shelfSummary").textContent,
        current: window.__enghelper.state.current,
      };
    });
    check("library shelf: two columns, gray new-book card",
      shelfState.view === "shelf" && shelfState.count === 3 && shelfState.twoColumns &&
        shelfState.names.includes("四级核心词") && Boolean(shelfState.newCard) &&
        shelfState.newCard.svg && shelfState.newCard.text === "" &&
        shelfState.newCard.background === "rgb(229, 231, 235)" &&
        Math.abs(shelfState.newCard.width - shelfState.cardSize.width) <= 1, shelfState);
    await page.screenshot({ path: path.join(OUT, "05-library.png") });

    // Long press enters edit mode; red dots and the exit FAB appear.
    const pressBox = await page.$eval('[data-shelf-book="shelf-test-1"]', (card) => {
      const r = card.getBoundingClientRect();
      return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
    });
    await page.mouse.move(pressBox.x, pressBox.y);
    await page.mouse.down();
    await sleep(650);
    await page.mouse.up();
    await sleep(500);
    const editState = await page.evaluate(() => ({
      edit: document.getElementById("tab-library").dataset.edit,
      red: document.querySelectorAll(".shelf-delete").length,
      fabHidden: document.getElementById("shelfExitEdit").hidden,
      newRed: Boolean(document.querySelector("#shelfNew .shelf-delete")),
      cards: document.querySelectorAll("[data-shelf-book]").length,
    }));
    check("library edit mode: red dots + exit FAB, new card exempt",
      editState.edit === "1" && editState.red === editState.cards &&
        !editState.fabHidden && !editState.newRed, editState);

    // Copy: name gets " 2"; the copy also shows a red dot because edit mode stays.
    await page.evaluate(() => document.querySelector('[data-shelf-book="shelf-test-1"]').click());
    await page.waitForFunction(
      () => !document.querySelector("#sheet").classList.contains("hidden") && Boolean(document.querySelector("#bookActCopy")),
      { timeout: 5000 }
    );
    await sleep(350); // let the bottom sheet finish sliding in
    await page.click("#bookActCopy");
    await page.waitForFunction(
      () => window.__enghelper.state.books.some((book) => book.name === "考研高频词 2"),
      { timeout: 5000 }
    );
    await page.waitForFunction(() => document.querySelector("#sheet").classList.contains("hidden"), { timeout: 5000 });
    await sleep(350);
    const copyState = await page.evaluate(() => {
      const cards = Array.from(document.querySelectorAll("[data-shelf-book]"));
      const copy = cards.find((card) => card.textContent.includes("考研高频词 2"));
      return {
        names: window.__enghelper.state.books.map((book) => book.name),
        copyHasRed: Boolean(copy && copy.querySelector(".shelf-delete")),
        edit: document.getElementById("tab-library").dataset.edit,
      };
    });
    check("library copy: suffix 2, stays in edit mode with red dot",
      copyState.names.includes("考研高频词 2") && copyState.copyHasRed && copyState.edit === "1", copyState);

    // Copy an already-numbered book -> number + 1.
    await page.evaluate(() => {
      const cards = Array.from(document.querySelectorAll("[data-shelf-book]"));
      const copy = cards.find((card) => card.textContent.includes("考研高频词 2"));
      if (copy) copy.click();
    });
    await page.waitForFunction(
      () => Boolean(document.querySelector("#bookActCopy")) && !document.querySelector("#sheet").classList.contains("hidden"),
      { timeout: 5000 }
    );
    await sleep(350);
    await page.click("#bookActCopy");
    await page.waitForFunction(
      () => window.__enghelper.state.books.some((book) => book.name === "考研高频词 3"),
      { timeout: 5000 }
    );
    await page.waitForFunction(() => document.querySelector("#sheet").classList.contains("hidden"), { timeout: 5000 });
    const numberedCopy = await page.evaluate(() => window.__enghelper.state.books.map((book) => book.name));
    check("library copy: trailing number increments", numberedCopy.includes("考研高频词 3"), numberedCopy);

    // Rename a book from the edit-mode action sheet.
    await page.evaluate(() => document.querySelector('[data-shelf-book="shelf-test-1"]').click());
    await page.waitForFunction(
      () => Boolean(document.querySelector("#bookActRename")) && !document.querySelector("#sheet").classList.contains("hidden"),
      { timeout: 5000 }
    );
    await sleep(350);
    await page.click("#bookActRename");
    await page.waitForFunction(() => Boolean(document.querySelector("#askInput")), { timeout: 5000 });
    await sleep(250);
    await page.evaluate(() => { document.querySelector("#askInput").value = "考研密训词库"; });
    await page.click("#askOk");
    await page.waitForFunction(
      () => window.__enghelper.state.books.some((book) => book.name === "考研密训词库"),
      { timeout: 5000 }
    );
    await page.waitForFunction(() => document.querySelector("#sheet").classList.contains("hidden"), { timeout: 5000 });
    const renamed = await page.evaluate(() => ({
      names: window.__enghelper.state.books.map((book) => book.name),
      edit: document.getElementById("tab-library").dataset.edit,
    }));
    check("library rename keeps edit mode", renamed.names.includes("考研密训词库") && renamed.edit === "1", renamed);

    // Delete via the red dot -> red confirm.
    await page.evaluate(() => document.querySelector('[data-delete-book="shelf-test-2"]').click());
    await page.waitForFunction(() => Boolean(document.querySelector("#confirmOk")), { timeout: 5000 });
    await sleep(350);
    const deleteConfirm = await page.$eval("#confirmOk", (button) => ({
      danger: button.classList.contains("danger"),
      label: button.textContent.trim(),
    }));
    await page.click("#confirmOk");
    await page.waitForFunction(
      () => !window.__enghelper.state.books.some((book) => book.name === "托福听力生词"),
      { timeout: 5000 }
    );
    await page.waitForFunction(() => document.querySelector("#sheet").classList.contains("hidden"), { timeout: 5000 });
    check("library delete: red confirm removes the book",
      deleteConfirm.danger && deleteConfirm.label === "确定", deleteConfirm);

    // Drag the first card over the second: the order changes and edit mode stays.
    const orderBefore = await page.evaluate(() => window.__enghelper.state.books.map((book) => book.name));
    const dragCards = await page.$$("[data-shelf-book]");
    const firstBox = await dragCards[0].boundingBox();
    const secondBox = await dragCards[1].boundingBox();
    await page.mouse.move(firstBox.x + firstBox.width / 2, firstBox.y + firstBox.height / 2);
    await page.mouse.down();
    await page.mouse.move(secondBox.x + secondBox.width / 2, secondBox.y + secondBox.height / 2, { steps: 12 });
    await sleep(180);
    const liveOrder = await page.evaluate(() => window.__enghelper.state.books.map((book) => book.name));
    check("library drag auto-reorders while dragging",
      liveOrder.join("|") !== orderBefore.join("|"), { before: orderBefore, live: liveOrder });
    await page.mouse.up();
    await sleep(700);
    const orderAfter = await page.evaluate(() => ({
      names: window.__enghelper.state.books.map((book) => book.name),
      edit: document.getElementById("tab-library").dataset.edit,
    }));
    check("library drag reorder changes the order",
      orderAfter.names.join("|") !== orderBefore.join("|") && orderAfter.edit === "1",
      { before: orderBefore, after: orderAfter.names });

    // Exit edit mode.
    await page.evaluate(() => document.getElementById("shelfExitEdit").click());
    await sleep(350);
    const editOff = await page.evaluate(() => ({
      edit: document.getElementById("tab-library").dataset.edit,
      red: document.querySelectorAll(".shelf-delete").length,
      fabHidden: document.getElementById("shelfExitEdit").hidden,
    }));
    check("library edit mode exits", editOff.edit === "0" && editOff.red === 0 && editOff.fabHidden, editOff);

    // Open the main book's detail (same enter animation as the settings pages).
    const openAnimation = await page.evaluate(() => {
      const cards = Array.from(document.querySelectorAll("[data-shelf-book]"));
      const card = cards.find((item) => item.textContent.includes("四级核心词"));
      if (card) card.click();
      return getComputedStyle(document.getElementById("libraryDetail")).animationName;
    });
    await page.waitForFunction(
      () => document.getElementById("tab-library").dataset.view === "detail" &&
        window.__enghelper.state.current === "四级核心词",
      { timeout: 3000 }
    );
    await sleep(350);
    const detailState = await page.evaluate(() => {
      const main = document.querySelector("main");
      const list = document.getElementById("libList");
      return {
        view: document.getElementById("tab-library").dataset.view,
        current: window.__enghelper.state.current,
        actions: Array.from(document.querySelectorAll(".library-actions .btn")).map((button) => button.textContent.trim()),
        filter: Boolean(document.getElementById("libFilter")),
        checkbox: Boolean(document.getElementById("onlyUnmastered")),
        mainOverflow: getComputedStyle(main).overflowY,
        listOverflow: getComputedStyle(list).overflowY,
        listScrollable: list.scrollHeight > list.clientHeight,
      };
    });
    check("library detail: toolbar + filter, scrollable list, synced open animation",
      detailState.view === "detail" && detailState.current === "四级核心词" &&
        detailState.actions.join("|") === "导入|导出|属性|记词" &&
        detailState.filter && detailState.checkbox &&
        detailState.mainOverflow === "hidden" && detailState.listOverflow === "auto" &&
        detailState.listScrollable && openAnimation.includes("settings-enter"), {
          ...detailState, openAnimation,
        });
    await page.evaluate(() => { document.getElementById("libList").scrollTop = 260; });
    await sleep(200);
    const scrolled = await page.evaluate(() => ({
      list: document.getElementById("libList").scrollTop,
      main: document.querySelector("main").scrollTop,
    }));
    console.log("library scroll:", scrolled);
    await page.evaluate(() => { document.getElementById("libList").scrollTop = 0; });

    // --- 5b. library word list (whole book; mastered toggle) --------------
    await page.click("#libExport");
    await page.waitForFunction(() => {
      const node = document.querySelector("#wlOutput");
      return node && node.value.trim().length > 0;
    }, { timeout: 15000 });
    await sleep(400);
    const libAll = await page.evaluate(() => ({
      count: document.querySelector("#wlOutput").value.split("\n").filter(Boolean).length,
      status: document.querySelector("#wlStatus").textContent,
    }));
    await page.click("#wlMastered");
    await page.waitForFunction(
      () => document.querySelector("#wlOutput").value.split("\n").filter(Boolean).length === 8,
      { timeout: 10000 }
    );
    const libUnmastered = await page.evaluate(() => ({
      count: document.querySelector("#wlOutput").value.split("\n").filter(Boolean).length,
      words: document.querySelector("#wlOutput").value.split("\n").filter(Boolean),
    }));
    console.log("library word list:", libAll, "-> without mastered:", libUnmastered);
    await page.evaluate(() => window.__handleBack());
    await page.waitForFunction(() => document.querySelector("#sheet").classList.contains("hidden"), { timeout: 5000 });
    await sleep(400);

    // System back from the detail returns to the shelf.
    const closeAnimation = await page.evaluate(() => {
      const shelf = document.getElementById("libraryShelf");
      const handled = window.__handleBack();
      return {
        handled,
        view: document.getElementById("tab-library").dataset.view,
        animated: shelf.classList.contains("library-back-enter"),
        animation: getComputedStyle(shelf).animationName,
      };
    });
    check("library close animation uses the settings back animation",
      closeAnimation.handled && closeAnimation.view === "shelf" &&
        closeAnimation.animated && closeAnimation.animation.includes("settings-back-enter"),
      closeAnimation);
    await page.waitForFunction(
      () => document.getElementById("tab-library").dataset.view === "shelf",
      { timeout: 3000 }
    );
    await sleep(500);
    const backToShelf = await page.evaluate(() => ({
      view: document.getElementById("tab-library").dataset.view,
      edit: document.getElementById("tab-library").dataset.edit,
    }));
    check("library system back returns to the shelf",
      backToShelf.view === "shelf" && backToShelf.edit === "0", backToShelf);

    // The gray plus card creates a new wordbook and opens it.
    await page.evaluate(() => document.getElementById("shelfNew").click());
    await page.waitForFunction(() => Boolean(document.querySelector("#askInput")), { timeout: 5000 });
    await sleep(250);
    await page.evaluate(() => { document.querySelector("#askInput").value = "新概念词库"; });
    await page.click("#askOk");
    await page.waitForFunction(
      () => window.__enghelper.state.books.some((book) => book.name === "新概念词库"),
      { timeout: 5000 }
    );
    await page.waitForFunction(() => document.querySelector("#sheet").classList.contains("hidden"), { timeout: 5000 });
    await sleep(300);
    const newBookState = await page.evaluate(() => {
      const cards = Array.from(document.querySelectorAll("[data-shelf-book]"));
      return {
        created: window.__enghelper.state.books.some((book) => book.name === "新概念词库"),
        current: window.__enghelper.state.current,
        view: document.getElementById("tab-library").dataset.view,
        card: cards.some((card) => card.textContent.includes("新概念词库")),
      };
    });
    check("library plus card creates a book and stays on the shelf",
      newBookState.created && newBookState.current === "新概念词库" &&
        newBookState.view === "shelf" && newBookState.card, newBookState);

    // --- 5e. new wordbook from a full exam vocabulary list -----------------
    await page.evaluate(() => document.getElementById("shelfNew").click());
    await page.waitForFunction(() => document.querySelectorAll(".exam-pick").length === 4, { timeout: 5000 });
    await sleep(300);
    const examPicks = await page.evaluate(() =>
      Array.from(document.querySelectorAll(".exam-pick")).map((node) => ({
        tag: node.dataset.examTag,
        text: node.textContent.replace(/\s+/g, " ").trim(),
      })));
    check("new wordbook offers the four exam lists",
      examPicks.map((pick) => pick.tag).join(",") === "cet4,cet6,zk,gk", examPicks);
    check("CET-6 picker shows the cumulative CET-4 + CET-6 count",
      examPicks.find((pick) => pick.tag === "cet6").text.includes("8,006 词"), examPicks);
    const newBookFocus = await page.evaluate(() => ({
      active: document.activeElement ? document.activeElement.id : "",
      inputFocused: document.activeElement === document.querySelector("#askInput"),
    }));
    check("new wordbook does not focus the name input on open",
      !newBookFocus.inputFocused && newBookFocus.active !== "askInput", newBookFocus);
    await page.click('[data-exam-tag="cet4"]');
    await page.click('[data-exam-tag="cet6"]');
    await sleep(250);
    const multiPicks = await page.evaluate(() => ({
      active: Array.from(document.querySelectorAll(".exam-pick.active"))
        .map((node) => node.dataset.examTag),
      pressed: Array.from(document.querySelectorAll(".exam-pick"))
        .map((node) => node.getAttribute("aria-pressed")),
      count: document.querySelector("#examPickedCount").textContent,
      clearVisible: !document.querySelector("#examClear").hidden,
      checkOpacity: getComputedStyle(document.querySelector(".exam-pick.active .exam-check")).opacity,
      hint: document.querySelector("#examHint").textContent,
      placeholder: document.querySelector("#askInput").placeholder,
    }));
    const cet6OnlyRows = await page.evaluate(async () =>
      (await window.__enghelper.buildExamRows(["cet6"])).length);
    check("CET-6 alone builds a cumulative CET-4 + CET-6 word list",
      cet6OnlyRows === 8006, { cet6Only: cet6OnlyRows });
    check("exam lists can be selected together (CET-4 + CET-6)",
      multiPicks.active.join(",") === "cet4,cet6" &&
        multiPicks.pressed.join(",") === "true,true,false,false" &&
        multiPicks.count.includes("已选 2") && multiPicks.clearVisible &&
        multiPicks.checkOpacity === "1" &&
        multiPicks.hint.includes("2 个词表") && multiPicks.hint.includes("8,006") &&
        multiPicks.placeholder === "四级+六级词库", multiPicks);
    await page.waitForFunction(() => !document.querySelector("#toast").classList.contains("show"), { timeout: 5000 });
    await sleep(350);
    await page.screenshot({ path: path.join(OUT, "21-new-book-exam.png") });
    await page.click("#askOk");
    await page.waitForFunction(
      () => window.__enghelper.state.books.some((book) => book.name === "四级+六级词库"),
      { timeout: 120000 });
    await page.waitForFunction(() => document.querySelector("#sheet").classList.contains("hidden"), { timeout: 5000 });
    await sleep(300);
    const batchState = await page.evaluate(() => {
      const book = window.__enghelper.state.books.find((item) => item.name === "四级+六级词库");
      const hasTag = (entry, tag) => String(entry.tag || "").split(/\s+/).includes(tag);
      return {
        name: book.name,
        count: book.entries.length,
        cet4: book.entries.filter((entry) => hasTag(entry, "cet4")).length,
        cet6: book.entries.filter((entry) => hasTag(entry, "cet6")).length,
        unique: new Set(book.entries.map((entry) => entry.word.toLowerCase())).size,
        tagged: book.entries.filter((entry) => hasTag(entry, "cet4") || hasTag(entry, "cet6")).length,
        current: window.__enghelper.state.current,
        withTranslation: book.entries.filter((entry) => entry.translation).length,
      };
    });
    check("multi-list wordbook merges both lists and de-duplicates",
      batchState.count >= 6288 && batchState.count < 8011 &&
        batchState.unique === batchState.count &&
        batchState.cet4 === 6288 && batchState.cet6 === 1723 &&
        batchState.tagged === batchState.count &&
        batchState.withTranslation === batchState.count &&
        batchState.current === batchState.name, batchState);

    // --- 5e-2. a large book must not build every row at once ---------------
    const batchBookId = await page.evaluate(() =>
      window.__enghelper.state.books.find((book) => book.name === "四级+六级词库").id);
    await page.evaluate((id) => window.__enghelper.openBookDetail(id), batchBookId);
    await sleep(300);
    const firstBatch = await page.evaluate(() => ({
      rows: document.querySelectorAll("#libList .lib-item").length,
      more: Boolean(document.querySelector("#libMore")),
      label: document.querySelector("#libMore span") ? document.querySelector("#libMore span").textContent : "",
      total: window.__enghelper.state.books.find((book) => book.name === "四级+六级词库").entries.length,
    }));
    check("large wordbook renders only the first batch",
      firstBatch.rows === 80 && firstBatch.more &&
        firstBatch.label.includes("80") && firstBatch.label.includes(firstBatch.total.toLocaleString()), firstBatch);
    await page.evaluate(() => {
      const list = document.querySelector("#libList");
      list.scrollTop = list.scrollHeight;
      list.dispatchEvent(new Event("scroll"));
    });
    await sleep(300);
    const secondBatch = await page.evaluate(() => ({
      rows: document.querySelectorAll("#libList .lib-item").length,
      label: document.querySelector("#libMore span") ? document.querySelector("#libMore span").textContent : "",
    }));
    check("scrolling near the bottom appends the next batch",
      secondBatch.rows === 160 && secondBatch.label.includes("160"), secondBatch);

    // --- 5f. check-in: FAB -> wordbook + count -> congrats screen ----------
    const fabState = await page.evaluate(() => {
      const fab = document.querySelector("#checkinFab");
      const rect = fab.getBoundingClientRect();
      return {
        visible: getComputedStyle(fab).display !== "none",
        circle: getComputedStyle(fab).borderRadius,
        width: Math.round(rect.width),
        rightGap: Math.round(window.innerWidth - rect.right),
        bottomGap: Math.round(window.innerHeight - rect.bottom),
      };
    });
    check("library shows a round blue check-in button bottom-right",
      fabState.visible && fabState.circle === "50%" && fabState.width === 62 &&
        fabState.rightGap > 0 && fabState.rightGap < 40 && fabState.bottomGap > 40, fabState);
    const fabGeometry = await page.evaluate(() => {
      const read = (selector) => {
        const style = getComputedStyle(document.querySelector(selector));
        return {
          width: style.width,
          height: style.height,
          right: style.right,
          bottom: style.bottom,
          radius: style.borderRadius,
        };
      };
      return { checkin: read("#checkinFab"), edit: read("#shelfExitEdit") };
    });
    check("edit-mode check button uses the same slot and size as the check-in FAB",
      JSON.stringify(fabGeometry.checkin) === JSON.stringify(fabGeometry.edit), fabGeometry);
    const checkinOpenAnimation = await page.evaluate(() => {
      const tabAnimation = getComputedStyle(document.querySelector(".tab.active")).animationName;
      const overlay = document.querySelector("#reciteOverlay");
      document.getElementById("checkinFab").click();
      const style = getComputedStyle(overlay);
      return {
        overlay: style.animationName,
        tab: tabAnimation,
        duration: style.animationDuration,
      };
    });
    check("opening check-in uses the same page animation as the tabs",
      checkinOpenAnimation.overlay === "fade" &&
        checkinOpenAnimation.overlay === checkinOpenAnimation.tab,
      checkinOpenAnimation);
    await page.waitForFunction(
      () => Boolean(document.querySelector("#checkinBooks [data-checkin-book]")),
      { timeout: 5000 });
    const pickerState = await page.evaluate(() => ({
      hasSelect: Boolean(document.querySelector("#checkinBook")),
      cards: document.querySelectorAll("#checkinBooks [data-checkin-book]").length,
      selected: document.querySelectorAll("#checkinBooks .checkin-book.active").length,
      overflow: getComputedStyle(document.querySelector("#checkinBooks")).overflowX,
      label: document.querySelector("#checkinBooks .checkin-book.active")?.textContent.replace(/\s+/g, " ").trim() || "",
    }));
    check("check-in wordbook picker is a card strip, not a dropdown",
      !pickerState.hasSelect && pickerState.cards > 1 && pickerState.selected === 1 &&
        pickerState.overflow === "auto" && pickerState.label.includes("未掌握"), pickerState);
    const checkinBookId = await page.evaluate(() =>
      window.__enghelper.state.books.find((book) => book.name === "四级核心词").id);
    await page.evaluate((id) => {
      document.querySelector(`[data-checkin-book="${id}"]`).click();
    }, checkinBookId);
    await page.evaluate(() => {
      const input = document.querySelector("#checkinCount");
      input.value = "5";
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await sleep(300);
    const checkinStart = await page.evaluate(() => ({
      count: document.querySelector("#checkinCount").value,
      left: document.querySelector("#checkinLeft").textContent,
      modes: document.querySelectorAll("#reciteBody [data-recite-mode]").length,
      selectedName: document.querySelector("#checkinBooks .checkin-book.active .checkin-book-name").textContent,
      selectedCount: document.querySelectorAll("#checkinBooks .checkin-book.active").length,
    }));
    check("check-in start lets the user pick a wordbook and word count",
      checkinStart.count === "5" && checkinStart.left.includes("未掌握") &&
        checkinStart.modes === 2 && checkinStart.selectedName === "四级核心词" &&
        checkinStart.selectedCount === 1, checkinStart);
    await page.screenshot({ path: path.join(OUT, "22-checkin-start.png") });
    await page.click('[data-recite-mode="zh"]');
    await page.waitForFunction(() => Boolean(document.querySelector('[data-rec-act="remembered"]')), { timeout: 20000 });
    for (let step = 0; step < 5; step += 1) {
      await page.click('[data-rec-act="remembered"]');
      await sleep(140);
      await page.waitForSelector('[data-rec-act="correct"]', { timeout: 5000 });
      await page.click('[data-rec-act="correct"]');
      await sleep(180);
    }
    await page.waitForFunction(
      () => document.querySelector("#reciteBody").textContent.includes("本次统计"),
      { timeout: 5000 });
    const checkinDone = await page.evaluate(() => {
      const record = window.__enghelper.state.checkins[window.__enghelper.dateKey()];
      return {
        text: document.querySelector("#reciteBody").textContent.replace(/\s+/g, " ").trim(),
        record,
        queue: window.__enghelper.Recite.queue.length,
        queueWords: window.__enghelper.Recite.queue.map((item) => item.word),
        count: window.__enghelper.Recite.count,
        note: Boolean(document.querySelector(".recite-end-note")),
        ratio: document.querySelector(".checkin-end .recite-statline")?.textContent || "",
      };
    });
    check("check-in ends with the statistics screen and records today",
      checkinDone.text.includes("本次统计") && checkinDone.text.includes("已全部掌握") &&
        checkinDone.note && checkinDone.queue === 5 && checkinDone.count === 5 &&
        checkinDone.record && checkinDone.record.count === 5 &&
        checkinDone.record.perfect === true, checkinDone);
    await page.screenshot({ path: path.join(OUT, "23-checkin-done.png") });
    await page.click('[data-rec-act="exit"]');
    await sleep(300);
    check("check-in overlay closes back to the library",
      await page.evaluate(() => document.querySelector("#reciteOverlay").classList.contains("hidden")));

    // --- 5g. no-repeat check-in cycle ------------------------------------
    await page.evaluate(() => window.__enghelper.Recite.openCheckin());
    // The day already has a finished round, so check-in reopens its day
    // summary; "再记一轮" leads back to the start page.
    await page.waitForFunction(
      () => Boolean(document.querySelector('[data-rec-act="again"]')),
      { timeout: 5000 });
    await page.click('[data-rec-act="again"]');
    await page.waitForFunction(
      () => Boolean(document.querySelector("#checkinBooks [data-checkin-book]")),
      { timeout: 5000 });
    await page.evaluate((id) => {
      document.querySelector(`[data-checkin-book="${id}"]`).click();
      const input = document.querySelector("#checkinCount");
      input.value = "5";
      input.dispatchEvent(new Event("change", { bubbles: true }));
      document.querySelector('[data-recite-mode="zh"]').click();
    }, checkinBookId);
    await page.waitForFunction(
      () => Boolean(document.querySelector('[data-rec-act="remembered"]')),
      { timeout: 20000 });
    const secondQueue = await page.evaluate(() => window.__enghelper.Recite.queue.map((item) => item.word));
    await page.evaluate(() => window.__enghelper.Recite.close());
    await sleep(250);
    const firstWords = new Set(checkinDone.queueWords || []);
    check("a second check-in does not repeat words before the cycle completes",
      secondQueue.length === 3 &&
        secondQueue.every((word) => !firstWords.has(word)), {
          first: checkinDone.queueWords, second: secondQueue,
        });

    // --- 5h. wordbook attributes + delete-all-with-tag --------------------
    await page.evaluate(() => {
      const api = window.__enghelper;
      const stamp = "2026-11-24 14:00:00";
      api.state.books.push({
        id: "attrs-source",
        name: "属性测试",
        created_at: stamp,
        updated_at: stamp,
        entries: [
          ["alpha", "cet4", true],
          ["beta", "cet4", false],
          ["gamma", "gk", false],
          ["delta", "gk cet4", false],
          ["epsilon", "", false],
        ].map(([word, tag, mastered]) => ({
          word,
          phonetic: "",
          translation: "测试释义 " + word,
          definition: "",
          tag,
          source: "测试",
          note: "",
          added_at: stamp,
          updated_at: stamp,
          mastered,
        })),
      });
      api.setCurrentBook(api.state.books.find((book) => book.id === "attrs-source"));
      api.renderHeader();
      api.renderShelf();
      api.openBookDetail("attrs-source");
    });
    await sleep(300);
    await page.click("#libAttrs");
    await page.waitForFunction(
      () => !document.querySelector("#bookAttrs").classList.contains("hidden"),
      { timeout: 3000 });
    const attrsState = await page.evaluate(() => ({
      pie: document.querySelector(".attrs-pie-center b").textContent,
      summary: document.querySelector(".attrs-summary").textContent.replace(/\s+/g, " ").trim(),
      cards: document.querySelectorAll(".attr-tag").length,
      tags: Array.from(document.querySelectorAll(".attr-tag[data-attr-tag]"))
        .map((card) => [card.dataset.attrTag, card.querySelector(".attr-tag-meta").textContent.trim()]),
      hasExit: Boolean(document.querySelector("#attrsClose")),
    }));
    check("wordbook attributes show mastery pie and tag percentages",
      attrsState.pie === "20%" && attrsState.cards === 3 &&
        attrsState.tags.length === 2 &&
        attrsState.tags.some(([tag, text]) => tag === "cet4" && text.includes("3 词") && text.includes("60.0%")) &&
        attrsState.hasExit, attrsState);
    await sleep(300);
    await page.screenshot({ path: path.join(OUT, "26-book-attrs.png") });
    await page.click('[data-delete-tag="cet4"]');
    await page.waitForFunction(
      () => !document.querySelector("#attrConfirm").classList.contains("hidden"),
      { timeout: 3000 });
    const confirmText = await page.$eval("#attrConfirm", (node) =>
      node.textContent.replace(/\s+/g, " ").trim());
    await page.click("#attrConfirmDelete");
    const deleting = await page.evaluate(() => ({
      spinner: Boolean(document.querySelector(".attr-tag.is-deleting .attr-spin")),
    }));
    await page.waitForFunction(
      () => !document.querySelector('#attrsBody [data-delete-tag="cet4"]'),
      { timeout: 5000 });
    const afterDelete = await page.evaluate(() => {
      const book = window.__enghelper.state.books.find((item) => item.id === "attrs-source");
      return {
        count: book.entries.length,
        words: book.entries.map((entry) => entry.word),
        cards: Array.from(document.querySelectorAll(".attr-tag[data-attr-tag]"))
          .map((card) => card.dataset.attrTag),
      };
    });
    check("deleting a tag removes every word carrying it",
      confirmText.includes("删除 3 个单词") &&
        afterDelete.count === 2 &&
        afterDelete.words.join(",") === "gamma,epsilon" &&
        !afterDelete.cards.includes("cet4"), { confirmText, deleting, ...afterDelete });
    await page.click("#attrsClose");
    await sleep(200);
    check("attribute window closes from the top-left exit button",
      await page.evaluate(() => document.querySelector("#bookAttrs").classList.contains("hidden")));

    // --- 5i. merged export + direct word-list import -----------------------
    await page.click("#libExport");
    await page.waitForFunction(
      () => !document.querySelector("#sheet").classList.contains("hidden") &&
        Boolean(document.querySelector("#wlBackup")),
      { timeout: 5000 });
    const exportSheet = await page.evaluate(() => ({
      title: document.querySelector("#sheetContent h2").textContent,
      backup: Boolean(document.querySelector("#wlBackup")),
      status: document.querySelector("#wlStatus").textContent,
    }));
    check("export and word-list export are merged",
      exportSheet.title === "导出" && exportSheet.backup, exportSheet);
    await page.evaluate(() => window.__enghelper.closeSheet ? null : document.querySelector("#backdrop").click());
    await sleep(300);

    const importPath = path.join(ROOT, "docs", "mobile-demo", "import-wordlist-test.txt");
    fs.writeFileSync(importPath, "Word\napple\nbanana\n");
    const importInput = await page.$("#jsonPicker");
    await importInput.uploadFile(importPath);
    await page.waitForFunction(
      () => window.__enghelper.state.books.some((book) => book.name.startsWith("import-wordlist-test")),
      { timeout: 20000 });
    const imported = await page.evaluate(() => {
      const book = window.__enghelper.state.books.find((item) => item.name.startsWith("import-wordlist-test"));
      return { name: book.name, words: book.entries.map((entry) => entry.word) };
    });
    check("a generated word list can be imported directly",
      imported.words.includes("apple") && imported.words.includes("banana") &&
        !imported.words.includes("Word"), imported);
    fs.unlinkSync(importPath);

    // Excel / Word word lists generated by the app must import directly too.
    for (const file of ["wordlist.xlsx", "wordlist.docx"]) {
      const input = await page.$("#jsonPicker");
      await input.uploadFile(path.join(ROOT, ".cache", "verify", file));
      await page.waitForFunction(
        (count) => window.__enghelper.state.books.filter(
          (book) => book.name.startsWith("wordlist")).length >= count,
        { timeout: 20000 }, file.endsWith(".xlsx") ? 1 : 2);
    }
    const officeImports = await page.evaluate(() => window.__enghelper.state.books
      .filter((book) => book.name.startsWith("wordlist"))
      .map((book) => ({ name: book.name, count: book.entries.length,
        hasBenefit: book.entries.some((entry) => entry.word === "benefit") })));
    check("generated Excel and Word word lists import directly",
      officeImports.length === 2 &&
        officeImports.every((item) => item.count >= 10 && item.hasBenefit), officeImports);

    // The button is fixed and outside the tab: switching tabs must not make it
    // jump while the tab's fade transform is running.
    const fabFrames = await page.evaluate(async () => {
      const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
      document.querySelector('.nav-btn[data-tab="lookup"]').click();
      await wait(260);
      document.querySelector('.nav-btn[data-tab="library"]').click();
      const fab = document.querySelector("#checkinFab");
      const samples = [];
      for (const delay of [0, 30, 30, 60, 120, 200]) {
        await wait(delay);
        const rect = fab.getBoundingClientRect();
        samples.push({
          x: Math.round(rect.x),
          y: Math.round(rect.y),
          display: getComputedStyle(fab).display,
        });
      }
      return { parent: fab.parentElement.id, samples };
    });
    const fabStable = fabFrames.samples.every((sample) =>
      sample.display === "flex" &&
      sample.x === fabFrames.samples[0].x &&
      sample.y === fabFrames.samples[0].y);
    check("check-in button stays fixed while the library tab fades in",
      fabFrames.parent === "app" && fabStable, fabFrames);

    // switching away restores normal page scrolling
    await switchTo(page, "lookup");
    console.log("lookup main overflow:", await page.evaluate(() => getComputedStyle(document.querySelector("main")).overflowY));
    await page.click("#settingsBtn");
    await page.waitForFunction(() => document.querySelector(".tab.active").id === "tab-settings", { timeout: 3000 });

    // native inset -> tab bar padding (simulated here, set by WebBridge on device)
    await page.evaluate(() => document.documentElement.style.setProperty("--nav-inset", "24px"));
    const tabbarPadding = await page.evaluate(() => getComputedStyle(document.querySelector(".tabbar")).paddingBottom);
    console.log("tabbar bottom padding with 24px inset:", tabbarPadding);
    await page.evaluate(() => document.documentElement.style.removeProperty("--nav-inset"));

    // Pressing the top-right gear while already on settings exits to the previous tab.
    await page.click("#settingsBtn");
    await page.waitForFunction(() => document.querySelector(".tab.active").id === "tab-lookup", { timeout: 3000 });
    const toggleExit = await page.evaluate(() => ({
      active: document.querySelector(".tab.active").id,
      settingsActive: document.getElementById("tab-settings").classList.contains("active"),
    }));
    check("settings gear exits back to the previous tab",
      toggleExit.active === "tab-lookup" && !toggleExit.settingsActive, toggleExit);

    // --- 6. settings home -------------------------------------------------
    await page.click("#settingsBtn");
    await page.waitForFunction(() => document.querySelector(".tab.active").id === "tab-settings", { timeout: 3000 });
    await sleep(300);
    await page.screenshot({ path: path.join(OUT, "06-settings.png") });
    const settingsPages = await page.$$eval("#settingsHome [data-settings-page]",
      (nodes) => nodes.map((node) => node.dataset.settingsPage));
    console.log("settings categories:", settingsPages);
    check("settings no longer exposes wordbook management", !settingsPages.includes("books"), settingsPages);

    // On a settings sub-page the gear returns to the settings home first.
    await page.click('[data-settings-page="account"]');
    await page.waitForFunction(() => !document.querySelector("#settingsDetail").classList.contains("hidden"), { timeout: 3000 });
    await page.click("#settingsBtn");
    await page.waitForFunction(() => !document.querySelector("#settingsHome").classList.contains("hidden"), { timeout: 3000 });
    const subpageToggle = await page.evaluate(() => ({
      active: document.querySelector(".tab.active").id,
      homeVisible: !document.getElementById("settingsHome").classList.contains("hidden"),
      detailHidden: document.getElementById("settingsDetail").classList.contains("hidden"),
    }));
    check("settings gear on a sub-page returns to the settings home",
      subpageToggle.active === "tab-settings" && subpageToggle.homeVisible && subpageToggle.detailHidden,
      subpageToggle);
    await sleep(250);

    // --- 6b. account: register / login -----------------------------------
    await page.click('[data-settings-page="account"]');
    await page.waitForFunction(() => !document.querySelector("#settingsDetail").classList.contains("hidden"));
    const enterAnimation = await page.evaluate(() => ({
      detail: getComputedStyle(document.querySelector("#settingsDetail")).animationName,
      backCenter: (() => {
        const button = document.querySelector("#settingsBack");
        const svg = button.querySelector("svg");
        const box = button.getBoundingClientRect();
        const icon = svg.getBoundingClientRect();
        return {
          dx: Math.round((icon.left + icon.width / 2) - (box.left + box.width / 2)),
          dy: Math.round((icon.top + icon.height / 2) - (box.top + box.height / 2)),
        };
      })(),
    }));
    await sleep(300);
    const accountPageState = await page.evaluate(() => ({
      title: document.querySelector("#settingsDetailTitle").textContent,
      saveHidden: document.querySelector("#saveSettings").style.display === "none",
      loginForm: Boolean(document.querySelector("#accountLogin")),
      registerLink: Boolean(document.querySelector("#accountToRegister")),
    }));
    const calendarState = await page.evaluate(() => {
      const cells = Array.from(document.querySelectorAll(".checkin-cell"));
      const today = cells.find((cell) => cell.classList.contains("is-today"));
      const normal = cells.find((cell) => !cell.classList.contains("is-today") &&
        cell.querySelector(".checkin-dot"));
      const title = document.querySelector(".checkin-title b").textContent;
      const now = new Date();
      const prefix = `${now.getFullYear()}年${now.getMonth() + 1}月`;
      const todayRecord = window.__enghelper.state.checkins[window.__enghelper.dateKey()];
      const keyColor = (selector) => {
        const node = document.querySelector(selector);
        return node ? getComputedStyle(node).backgroundColor : "";
      };
      // Distance from the cell's top to the dot centre; identical for every
      // row means the larger today dot is not sitting higher than its peers.
      const dotCenterY = (cell) => {
        if (!cell) return 0;
        const dot = cell.querySelector(".checkin-dot").getBoundingClientRect();
        const box = cell.getBoundingClientRect();
        return Math.round(dot.top + dot.height / 2 - box.top);
      };
      return {
        aboutGone: !document.querySelector("#accountPanel").textContent.includes("关于账户"),
        title,
        expectedTitle: prefix,
        todayClass: today ? today.className : "",
        todaySize: today ? Math.round(today.querySelector(".checkin-dot").getBoundingClientRect().width) : 0,
        normalSize: normal ? Math.round(normal.querySelector(".checkin-dot").getBoundingClientRect().width) : 0,
        todayColor: today ? getComputedStyle(today.querySelector(".checkin-dot")).backgroundColor : "",
        todayCenterY: dotCenterY(today),
        normalCenterY: dotCenterY(normal),
        checkedDays: cells.filter((cell) => cell.classList.contains("is-done")).length,
        outsideDays: cells.filter((cell) => cell.classList.contains("is-out")).length,
        nextDisabled: document.querySelector("#checkinNext").disabled,
        prevDisabled: document.querySelector("#checkinPrev").disabled,
        legendBlue: keyColor(".checkin-key.is-done"),
        legendRed: keyColor(".checkin-key.is-missed"),
        legendGray: keyColor(".checkin-key.is-out"),
        todayRecord,
      };
    });
    check("account page replaces the about card with a monthly dot chart",
      calendarState.aboutGone && calendarState.title === calendarState.expectedTitle &&
        calendarState.checkedDays === 1 && calendarState.outsideDays > 0 &&
        calendarState.nextDisabled, calendarState);
    check("dot chart marks today bigger and green after a perfect check-in",
      Math.abs(calendarState.todaySize - 19.5) <= 0.6 && calendarState.todaySize > calendarState.normalSize &&
        calendarState.todayClass.includes("is-done") && calendarState.todayClass.includes("is-perfect") &&
        calendarState.todayColor === "rgb(34, 197, 94)" && calendarState.todayRecord, calendarState);
    check("today's larger dot keeps the same centre line as other days",
      Math.abs(calendarState.todayCenterY - calendarState.normalCenterY) <= 1,
      { today: calendarState.todayCenterY, normal: calendarState.normalCenterY });
    check("dot chart uses blue / red / grey states",
      calendarState.legendBlue === "rgb(37, 99, 235)" &&
        calendarState.legendRed === "rgb(239, 68, 68)" &&
        calendarState.legendGray === "rgb(221, 228, 236)", {
          blue: calendarState.legendBlue,
          red: calendarState.legendRed,
          gray: calendarState.legendGray,
        });
    const monthSwitch = await page.evaluate(() => {
      const before = document.querySelector(".checkin-title b").textContent;
      const nextBefore = document.querySelector("#checkinNext");
      const prev = document.querySelector("#checkinPrev");
      const nextDisabledBefore = nextBefore.disabled;
      prev.click();
      const panes = Array.from(document.querySelectorAll(".checkin-stage .checkin-pane"));
      return {
        before,
        nextDisabledBefore,
        after: document.querySelector(".checkin-title b").textContent,
        nextDisabledAfter: document.querySelector("#checkinNext").disabled,
        paneCount: panes.length,
        animations: panes.map((pane) => getComputedStyle(pane).animationName),
      };
    });
    check("check-in calendar moves back one month but never past the current month",
      monthSwitch.nextDisabledBefore && monthSwitch.after !== monthSwitch.before &&
        !monthSwitch.nextDisabledAfter, monthSwitch);
    check("month switch slides horizontally instead of fading like a page",
      monthSwitch.paneCount === 2 &&
        monthSwitch.animations.includes("checkin-in-left") &&
        monthSwitch.animations.includes("checkin-out-right"), monthSwitch);
    await sleep(420);
    const slideCleanup = await page.evaluate(() => ({
      panes: document.querySelectorAll(".checkin-pane").length,
      stage: Boolean(document.querySelector(".checkin-stage")),
    }));
    check("month slide leaves a single settled pane",
      slideCleanup.panes === 1 && !slideCleanup.stage, slideCleanup);
    await page.evaluate(() => document.querySelector("#checkinNext").click());
    await sleep(420);
    await page.screenshot({ path: path.join(OUT, "12-settings-account.png") });
    console.log("account page:", accountPageState);

    const invite = process.env.ENGHELPER_INVITE || "";
    const syncUrl = process.env.ENGHELPER_TEST_SYNC_URL || "";
    if (invite && syncUrl) {
      await page.evaluate((url) => window.__enghelper.sync.setServer(url), syncUrl);
      await page.click("#accountToRegister");
      await page.waitForSelector("#accountInvite", { visible: true, timeout: 3000 });
      await page.type("#accountUsername", "demo_user");
      await page.type("#accountPassword", "demo1234");
      await page.type("#accountInvite", invite);
      await page.click("#accountRegister");
      await page.waitForFunction(() => window.__enghelper.state.account &&
        window.__enghelper.state.account.username === "demo_user" &&
        Boolean(window.__enghelper.state.session), { timeout: 20000 });
      await sleep(350);
      console.log("registered:", await page.evaluate(() => ({
        username: window.__enghelper.state.account.username,
        algo: window.__enghelper.state.account.passwordAlgo,
        loggedIn: Boolean(window.__enghelper.state.session),
      })));

      // avatar: emoji preset, then a real image, then back to emoji for the profile shot
      await page.click("#accountAvatarBtn");
      await page.waitForFunction(
        () => !document.querySelector("#sheet").classList.contains("hidden") &&
          document.querySelectorAll("[data-avatar-emoji]").length === 8,
        { timeout: 5000 }
      );
      await page.waitForFunction(() => !document.querySelector("#toast").classList.contains("show"), { timeout: 5000 });
      await sleep(300);
      await page.screenshot({ path: path.join(OUT, "16-avatar-sheet.png") });
      await page.click('[data-avatar-emoji="🦊"]');
      await sleep(300);
      const emojiAvatar = await page.evaluate(() => window.__enghelper.state.account.avatar);

      await page.click("#accountAvatarBtn");
      await page.waitForFunction(() => !document.querySelector("#sheet").classList.contains("hidden"), { timeout: 5000 });
      const avatarInput = await page.$("#avatarPicker");
      await avatarInput.uploadFile(path.join(ROOT, "docs", "mobile-demo", "ocr-sample-1.png"));
      await page.waitForFunction(
        () => (window.__enghelper.state.account.avatar || "").startsWith("data:image/"),
        { timeout: 15000 }
      );
      const imageAvatar = await page.evaluate(() =>
        window.__enghelper.state.account.avatar.slice(0, 23));

      await page.click("#accountAvatarBtn");
      await page.waitForFunction(() => !document.querySelector("#sheet").classList.contains("hidden"), { timeout: 5000 });
      await sleep(350);
      await page.click('[data-avatar-emoji="🦊"]');
      await page.waitForFunction(() => !document.querySelector("#toast").classList.contains("show"), { timeout: 5000 });
      await sleep(300);
      console.log("avatar:", { emojiAvatar, imageAvatar });
      await page.screenshot({ path: path.join(OUT, "14-account-logged.png") });

      await page.click("#accountLogout");
      await page.waitForFunction(() => !window.__enghelper.state.session);
      await sleep(250);
      await page.type("#accountPassword", "wrongpass");
      await page.click("#accountLogin");
      await sleep(600);
      const wrongToast = await page.$eval("#toast", (node) => node.textContent);
      await page.evaluate(() => { document.querySelector("#accountPassword").value = "demo1234"; });
      await page.click("#accountLogin");
      await page.waitForFunction(() => Boolean(window.__enghelper.state.session), { timeout: 20000 });
      await sleep(300);
      console.log("login flow:", {
        wrongToast,
        loggedIn: await page.evaluate(() => Boolean(window.__enghelper.state.session)),
      });
      await page.click("#accountLogout");
      await page.waitForFunction(() => !window.__enghelper.state.session);
      await sleep(250);
    } else {
      console.log("account login test skipped (set ENGHELPER_INVITE and ENGHELPER_TEST_SYNC_URL)");
    }

    // back from a settings sub-page returns to the category list
    const backHandled = await page.evaluate(() => window.__handleBack());
    const backAnimation = await page.evaluate(() => getComputedStyle(document.querySelector("#settingsHome")).animationName);
    await page.waitForFunction(() => !document.querySelector("#settingsHome").classList.contains("hidden"));
    console.log("settings back handled:", backHandled, "| animations:", { enterAnimation, backAnimation });
    await sleep(250);

    // --- 6c. AI sub-page --------------------------------------------------
    await page.click('[data-settings-page="ai"]');
    await sleep(250);
    const settingsAi = await page.evaluate(() => ({
      title: document.querySelector("#settingsDetailTitle").textContent,
      visible: !document.querySelector('[data-settings-body="ai"]').hidden,
      saveVisible: document.querySelector("#saveSettings").style.display !== "none",
      providerCards: document.querySelectorAll("#settingsProviderGrid [data-settings-provider]").length,
      model: document.querySelector("#settingsModelName").textContent,
    }));
    await page.waitForFunction(() => !document.querySelector("#toast").classList.contains("show"), { timeout: 5000 });
    await sleep(300);
    await page.screenshot({ path: path.join(OUT, "15-settings-ai.png") });
    await page.click('[data-settings-provider="opencode"]');
    await sleep(250);
    const switchedSettings = await page.evaluate(() => ({
      active: window.__enghelper.state.settings.ai.active,
      chat: document.querySelector("#aiChat").value,
    }));
    await page.click('[data-settings-provider="deepseek"]');
    await sleep(250);
    await page.click("#settingsModelPick");
    await page.waitForFunction(() => document.querySelectorAll("[data-model]").length > 0, { timeout: 5000 });
    await sleep(250);
    await page.click('[data-model="deepseek-chat"]');
    await sleep(250);
    const settingsPickedModel = await page.evaluate(() =>
      window.__enghelper.state.settings.ai.providers.deepseek.model);
    await page.click("#modelSheetClose");
    await sleep(250);
    console.log("ai settings page:", settingsAi, "| provider switch:", switchedSettings,
      "| picked model:", settingsPickedModel);
    await page.evaluate(() => window.__handleBack());
    await sleep(250);

    // --- interaction: zh->en direction + add words from translation -------
    await switchTo(page, "translate");
    await page.click('#directionChips .chip[data-direction="zh2en"]');
    await page.evaluate(async () => {
      await window.__enghelper.previewTranslation(
        "放弃一个不再适合你的习惯，永远都不算晚。",
        "**译文**\nIt is never too late to abandon a habit that no longer serves you.\n\n" +
          "**要点**\n- **habit**：习惯\n- **serve**：对……有用",
        "zh2en"
      );
    });
    await sleep(300);
    const directionState = await page.evaluate(() => ({
      placeholder: document.querySelector("#translateInput").placeholder,
      button: document.querySelector("#translateBtn").textContent,
      stored: window.__enghelper.state.settings.translateDirection,
      candidates: Array.from(document.querySelectorAll("#translateCandidates .cand-word")).map((node) => node.textContent),
    }));
    console.log("zh2en direction:", JSON.stringify(directionState));
    await page.screenshot({ path: path.join(OUT, "10-translate-zh2en.png") });

    await page.click("#addTranslateWords");
    const afterAdd = await page.evaluate(() => ({
      library: window.__enghelper.state.books[0].entries.length,
      toast: document.querySelector("#toast").textContent,
    }));
    console.log("add from translation:", afterAdd);

    // --- new wordbook: an empty name creates 新词库 ----------------------
    await page.waitForFunction(
      () => !document.querySelector("#toast").classList.contains("show"),
      { timeout: 5000 }
    );
    await switchTo(page, "library");
    await page.evaluate(() => document.getElementById("shelfNew").click());
    await page.waitForFunction(() => Boolean(document.querySelector("#askInput")), { timeout: 5000 });
    await sleep(350);
    await page.evaluate(() => { document.querySelector("#askInput").value = ""; });
    await page.click("#askOk");
    await page.waitForFunction(
      () => window.__enghelper.state.books.some((book) => book.name === "新词库"),
      { timeout: 5000 }
    );
    await page.waitForFunction(
      () => document.querySelector("#sheet").classList.contains("hidden"),
      { timeout: 5000 }
    );
    const emptyBook = await page.evaluate(() => {
      const book = window.__enghelper.state.books.find((item) => item.name === "新词库");
      return {
        name: book.name,
        entries: book.entries.length,
        current: window.__enghelper.state.current,
      };
    });
    check("empty wordbook name falls back to 新词库",
      emptyBook.entries === 0 && emptyBook.current === "新词库", emptyBook);

    await browser.close();

    console.log("screenshots:", fs.readdirSync(OUT).sort().join(", "));
    if (errors.length) {
      console.error("JS errors:\n" + errors.join("\n"));
      process.exitCode = 1;
    } else {
      console.log("no JS errors");
    }
  } finally {
    cleanup();
  }
})().catch((error) => {
  console.error("FAILED:", error);
  process.exit(1);
});
