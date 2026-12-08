#!/usr/bin/env node
/*
 * Focused headless test for the check-in / remediation / day-calendar flows.
 *
 *   PUPPETEER_EXECUTABLE_PATH=... node mobile/scripts/mobile_checkin_test.js
 *
 * Serves mobile/www, drives the real UI in Chromium and asserts the edge cases:
 * a wrong answer turns the day into a clickable blue dot, 查漏补缺 clears it and
 * turns the dot green, legacy dots stay inert, a fully mastered book switches
 * to random reinforcement, and the library keeps its scroll position.
 */
const path = require("path");
const { spawn } = require("child_process");
const fs = require("fs");

const ROOT = path.resolve(__dirname, "..", "..");
const WWW = path.join(ROOT, "mobile", "www");
const PUPPETEER_DIR = path.join(ROOT, ".cache", "pptr");
const OUT = path.join(ROOT, "docs", "mobile-screenshots");
process.env.PUPPETEER_CACHE_DIR = path.join(PUPPETEER_DIR, ".puppeteer");

const puppeteer = require(path.join(PUPPETEER_DIR, "node_modules", "puppeteer"));

const LOCAL_CHROME = path.join(PUPPETEER_DIR, "chrome-linux64", "chrome");
const CHROME_EXECUTABLE = process.env.PUPPETEER_EXECUTABLE_PATH ||
  (fs.existsSync(LOCAL_CHROME) ? LOCAL_CHROME : undefined);
const PORT = 8767;
const SEED = ["abandon", "abundant", "accumulate", "accurate", "achieve", "adapt"];

let failed = 0;
function check(name, ok, detail) {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? " " + JSON.stringify(detail) : ""}`);
  if (!ok) {
    failed += 1;
    process.exitCode = 1;
  }
}
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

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

async function answerCorrect(page) {
  await page.click('[data-rec-act="remembered"]');
  await page.waitForSelector('[data-rec-act="correct"]', { timeout: 5000 });
  await page.click('[data-rec-act="correct"]');
  await sleep(160);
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
    await page.goto(`http://127.0.0.1:${PORT}/index.html`, { waitUntil: "networkidle0" });
    await page.waitForFunction(() => document.querySelector("#bookHint").textContent !== "加载中…", { timeout: 15000 });

    const dayBoundary = await page.evaluate(() => {
      const key = window.__enghelper.dateKey;
      return [
        key(new Date(2026, 11, 2, 0, 30)),
        key(new Date(2026, 11, 2, 3, 59, 59)),
        key(new Date(2026, 11, 2, 4, 0)),
        key(new Date(2026, 11, 2, 20, 0)),
        key(new Date(2026, 11, 1, 2, 0)),
      ];
    });
    check(
      "check-in day rolls over at 04:00",
      JSON.stringify(dayBoundary) ===
        JSON.stringify(["2026-12-01", "2026-12-01", "2026-12-02", "2026-12-02", "2026-11-30"]),
      dayBoundary
    );

    await page.evaluate(async (words) => {
      const api = window.__enghelper;
      const book = api.state.books[0];
      book.name = "四级核心词";
      api.setCurrentBook(book);
      for (const word of words) {
        const entry = await api.Dict.lookup(word);
        if (entry) api.addEntries([entry], "查词");
      }
      api.save();
    }, SEED);

    /* ---------------------------------- 0. phrase rendering regression */
    // Multi-word entries must wrap in the check-in card: the generic .word /
    // .translation list classes used to leak nowrap + ellipsis + a 2-line clamp
    // into the prompt, turning "look forward to" into "look forward...".
    const phraseCard = await page.evaluate(() => {
      const recite = window.__enghelper.Recite;
      const overlay = document.querySelector("#reciteOverlay");
      const wasHidden = overlay.classList.contains("hidden");
      const saved = { queue: recite.queue, index: recite.index, mode: recite.mode, open: recite.open };
      // The overlay is normally closed; show it so the browser performs layout
      // and the height/line assertions below are meaningful.
      overlay.classList.remove("hidden");
      recite.queue = [{
        word: "take something for granted",
        phonetic: "",
        translation: "认为理所当然；想当然；把某事视为理所当然而不加珍惜",
        tag: "cet4",
        pos: "",
        rank: 0,
      }];
      recite.index = 0;
      recite.mode = "zh";
      recite.open = true;
      recite.renderQuestion(false);
      const word = document.querySelector(".recite-prompt.recite-word");
      const wordStyle = getComputedStyle(word);
      const result = {
        text: word.textContent,
        whiteSpace: wordStyle.whiteSpace,
        overflow: wordStyle.overflow,
        textOverflow: wordStyle.textOverflow,
        lines: word.getBoundingClientRect().height / parseFloat(wordStyle.lineHeight),
      };
      recite.renderQuestion(true);
      const answer = document.querySelector(".recite-answer-word.recite-translation");
      const answerStyle = getComputedStyle(answer);
      result.answerText = answer.textContent;
      result.answerDisplay = answerStyle.display;
      result.answerClamp = answerStyle.webkitLineClamp;
      if (wasHidden) overlay.classList.add("hidden");
      recite.queue = saved.queue || [];
      recite.index = saved.index || 0;
      recite.mode = saved.mode || "en";
      recite.open = saved.open;
      recite.render();
      return result;
    });
    check("long phrases wrap in the check-in card instead of showing an ellipsis",
      phraseCard.text === "take something for granted" &&
        phraseCard.whiteSpace === "normal" &&
        phraseCard.textOverflow !== "ellipsis" &&
        phraseCard.lines > 1.5 &&
        phraseCard.answerText.includes("想当然") &&
        phraseCard.answerDisplay === "block" &&
        phraseCard.answerClamp === "none", phraseCard);
    await page.evaluate(() => window.__enghelper.Recite.close());

    /* ------------------------------------------------ 1. wrong answer flow */
    await page.evaluate(() => window.__enghelper.Recite.openCheckin());
    await page.waitForFunction(() => Boolean(document.querySelector("#checkinBooks [data-checkin-book]")), { timeout: 5000 });
    await page.evaluate(() => {
      const input = document.querySelector("#checkinCount");
      input.value = "4";
      input.dispatchEvent(new Event("change", { bubbles: true }));
      document.querySelector('[data-recite-mode="en"]').click();
    });
    await page.waitForSelector('[data-rec-act="remembered"]', { timeout: 20000 });
    for (let i = 0; i < 3; i += 1) await answerCorrect(page);
    await page.click('[data-rec-act="forgot"]');
    await page.waitForSelector('[data-rec-act="next"]', { timeout: 5000 });
    await page.click('[data-rec-act="next"]');
    await page.waitForFunction(
      () => document.querySelector("#reciteBody").textContent.includes("本次统计"),
      { timeout: 5000 });

    const wrongEnd = await page.evaluate(() => ({
      text: document.querySelector("#reciteBody").textContent.replace(/\s+/g, " ").trim(),
      link: Boolean(document.querySelector('[data-rec-act="review"]')),
      remedy: Boolean(document.querySelector('[data-rec-act="remedy"]')),
      note: Boolean(document.querySelector(".recite-end-note")),
      record: window.__enghelper.state.checkins[window.__enghelper.dateKey()],
    }));
    check("wrong answer: statistics page replaces the congrats screen",
      wrongEnd.text.includes("未答对 1") && wrongEnd.text.includes("本次统计") &&
        !wrongEnd.text.includes("恭喜"), wrongEnd.text);
    check("wrong answer: link + 查漏补缺, no grey note",
      wrongEnd.link && wrongEnd.remedy && !wrongEnd.note, wrongEnd);
    await sleep(320);
    await page.screenshot({ path: path.join(OUT, "27-checkin-stats.png") });
    check("wrong answer: day record keeps the missed word",
      wrongEnd.record && Array.isArray(wrongEnd.record.wrong) &&
        wrongEnd.record.wrong.length === 1 && wrongEnd.record.perfect === false, wrongEnd.record);

    /* --------------------------------------------------- 2. review page */
    await page.click('[data-rec-act="review"]');
    await page.waitForFunction(
      () => document.querySelector("#reciteBody").textContent.includes("未答对 1 个"),
      { timeout: 5000 });
    const missedWord = await page.evaluate(() => window.__enghelper.Recite.missedWords[0]);
    const reviewHtml = await page.evaluate(() => document.querySelector("#reciteBody").textContent);
    check("review page lists the missed word", reviewHtml.toLowerCase().includes(missedWord.toLowerCase()), missedWord);

    await page.click("[data-wrong-word]");
    await page.waitForSelector("#wordDetailClose", { timeout: 5000 });
    await sleep(260);
    const detail = await page.evaluate(() => ({
      text: document.querySelector("#sheetContent").textContent.replace(/\s+/g, " ").trim(),
      sheetZ: Number(getComputedStyle(document.querySelector("#sheet")).zIndex),
      overlayZ: Number(getComputedStyle(document.querySelector("#reciteOverlay")).zIndex),
    }));
    check("clicking a missed word opens its detail card above the review page",
      detail.text.toLowerCase().includes(missedWord.toLowerCase()) &&
        detail.text.includes("状态") && detail.sheetZ > detail.overlayZ, detail);
    await page.click("#wordDetailClose");
    await sleep(300);
    check("closing the card returns to the review page",
      await page.evaluate(() =>
        document.querySelector("#sheet").classList.contains("hidden") &&
        document.querySelector("#reciteBody").textContent.includes("未答对 1 个")));

    // Android hardware back / edge swipe is routed through __handleBack; with
    // a card above the review page it must close the card, not the page.
    await page.click("[data-wrong-word]");
    await page.waitForSelector("#wordDetailClose", { timeout: 5000 });
    await sleep(260);
    const stacked = await page.evaluate(() => ({
      sheetOpen: !document.querySelector("#sheet").classList.contains("hidden"),
      reciteOpen: !document.querySelector("#reciteOverlay").classList.contains("hidden"),
    }));
    const backHandled = await page.evaluate(() => window.__handleBack());
    await sleep(300);
    const afterBack = await page.evaluate(() => ({
      sheetHidden: document.querySelector("#sheet").classList.contains("hidden"),
      reciteOpen: !document.querySelector("#reciteOverlay").classList.contains("hidden"),
      reviewVisible: document.querySelector("#reciteBody").textContent.includes("未答对 1 个"),
      staleClass: document.body.classList.contains("sheet-over-overlay"),
    }));
    check("hardware back closes the word card, keeping the review page",
      stacked.sheetOpen && stacked.reciteOpen && backHandled === true &&
        afterBack.sheetHidden && afterBack.reciteOpen && afterBack.reviewVisible &&
        !afterBack.staleClass, { stacked, afterBack });

    await page.click('[data-rec-act="back"]');
    await page.waitForFunction(
      () => Boolean(document.querySelector('[data-rec-act="remedy"]')),
      { timeout: 5000 });

    /* ------------------------- 3. reopening lands on the last summary */
    await page.click('[data-rec-act="exit"]');
    await sleep(300);
    await page.evaluate(() => window.__enghelper.Recite.openCheckin());
    await page.waitForFunction(
      () => document.querySelector("#reciteBody").textContent.includes("今日统计"),
      { timeout: 5000 });
    const replay = await page.evaluate(() => ({
      phase: window.__enghelper.Recite.phase,
      text: document.querySelector("#reciteBody").textContent.replace(/\s+/g, " ").trim(),
      remedy: Boolean(document.querySelector('[data-rec-act="remedy"]')),
      again: Boolean(document.querySelector('[data-rec-act="again"]')),
      startHidden: !document.querySelector("#reciteBody").textContent.includes("选一个词库"),
    }));
    check("opening check-in after today's round shows the day summary again",
      replay.phase === "end" && replay.text.includes("今日统计") &&
        replay.text.includes("还有 1 个没记住") && replay.remedy &&
        replay.again && replay.startHidden, replay);

    // Android back / edge swipe from today's missed-word review must land on
    // the stats page underneath, not close the whole recite overlay.
    await page.click('[data-rec-act="review"]');
    await page.waitForFunction(
      () => document.querySelector("#reciteBody").textContent.includes("今天未记住 1 个"),
      { timeout: 5000 });
    const dayReviewBack = await page.evaluate(() => window.__handleBack());
    await sleep(300);
    const dayAfterBack = await page.evaluate(() => ({
      phase: window.__enghelper.Recite.phase,
      open: !document.querySelector("#reciteOverlay").classList.contains("hidden"),
      text: document.querySelector("#reciteBody").textContent.replace(/\s+/g, " ").trim(),
      remedy: Boolean(document.querySelector('[data-rec-act="remedy"]')),
    }));
    check("hardware back from today's missed-word page returns to 今日统计",
      dayReviewBack === true && dayAfterBack.phase === "end" && dayAfterBack.open &&
        dayAfterBack.text.includes("今日统计") && dayAfterBack.remedy, dayAfterBack);

    /* ------------------------------------------------- 4. remediation */
    await page.click('[data-rec-act="remedy"]');
    await page.waitForSelector('[data-rec-act="remembered"]', { timeout: 10000 });
    const remedyLabel = await page.evaluate(() => document.querySelector("#reciteTopText").textContent);
    check("remediation round is labelled", remedyLabel.includes("查漏补缺"), remedyLabel);
    await answerCorrect(page);
    await page.waitForFunction(
      () => document.querySelector("#reciteBody").textContent.includes("本次统计"),
      { timeout: 5000 });
    const recovered = await page.evaluate(() => ({
      text: document.querySelector("#reciteBody").textContent.replace(/\s+/g, " ").trim(),
      note: Boolean(document.querySelector(".recite-end-note")),
      record: window.__enghelper.state.checkins[window.__enghelper.dateKey()],
    }));
    check("remediation ends on 已全部掌握 and clears the day record",
      recovered.note && recovered.text.includes("已全部掌握") &&
        recovered.record.perfect === true && recovered.record.wrong.length === 0, recovered);
    await page.click('[data-rec-act="exit"]');
    await sleep(250);

    await page.evaluate(() => window.__enghelper.Recite.openCheckin());
    await page.waitForFunction(
      () => document.querySelector("#reciteBody").textContent.includes("今日统计"),
      { timeout: 5000 });
    const replayAfter = await page.evaluate(() => ({
      text: document.querySelector("#reciteBody").textContent.replace(/\s+/g, " ").trim(),
      note: Boolean(document.querySelector(".recite-end-note")),
      remedy: Boolean(document.querySelector('[data-rec-act="remedy"]')),
      again: Boolean(document.querySelector('[data-rec-act="again"]')),
    }));
    check("the reopened day summary reflects the repaired round",
      replayAfter.text.includes("今日统计") && replayAfter.text.includes("已全部掌握") &&
        replayAfter.note && !replayAfter.remedy && replayAfter.again, replayAfter);
    await page.evaluate(() => window.__enghelper.Recite.close());
    await sleep(250);

    /* ------------------------------------- 4. calendar dots + day sheet */
    const calendar = await page.evaluate(() => {
      const api = window.__enghelper;
      api.state.checkins["2026-11-20"] = { count: 4, at: "2026-11-20 09:00:00", book: "四级核心词" };
      api.state.checkins["2026-11-21"] = {
        count: 5, at: "2026-11-21 09:00:00", book: "四级核心词",
        wrong: ["abandon", "adapt"], perfect: false,
      };
      api.state.account = { username: "tester", avatar: "", created_at: "2026-11-01 00:00:00" };
      api.state.sync = { ...api.state.sync, token: "test-token", cursor: 0, lastSync: "" };
      api.state.session = { at: "2026-11-21 09:00:00" };
      api.save();
      api.switchTab("settings");
      document.querySelector('[data-settings-page="account"]').click();
      return true;
    });
    await page.waitForFunction(() => Boolean(document.querySelector("#checkinCardSlot .checkin-grid")), { timeout: 5000 });

    // The seeded dots live in November 2026, but the calendar opens on the
    // current check-in month, so walk it back first (the test used to assume
    // "now" was still November).
    const goToMonth = async (year, month) => {
      for (let step = 0; step < 24; step += 1) {
        const current = await page.evaluate(() => window.__enghelper.checkinMonth());
        if (!current) return false;
        if (current.year === year && current.month === month) return true;
        const forward = current.year * 12 + current.month < year * 12 + month;
        await page.evaluate((selector) => {
          const button = document.querySelector(selector);
          if (button && !button.disabled) button.click();
        }, forward ? "#checkinNext" : "#checkinPrev");
        await sleep(560);
      }
      return false;
    };
    check("calendar reaches the seeded month", await goToMonth(2026, 10));

    const dots = await page.evaluate(() => {
      const read = (key) => {
        const cell = document.querySelector(`[data-checkin-day="${key}"]`);
        const any = Array.from(document.querySelectorAll(".checkin-cell")).find(
          (node) => node.title.includes("11月") && node.textContent.trim().startsWith(key.endsWith("20") ? "20" : "21"));
        return {
          tracked: Boolean(cell),
          perfect: any ? any.classList.contains("is-perfect") : null,
        };
      };
      return {
        legacy: read("2026-11-20"),
        tracked: read("2026-11-21"),
      };
    });
    check("legacy dot without missed-word data is inert", !dots.legacy.tracked, dots.legacy);
    check("new dot is clickable", dots.tracked.tracked, dots.tracked);

    await page.click('[data-checkin-day="2026-11-21"]');
    await page.waitForFunction(() => !document.querySelector("#sheet").classList.contains("hidden"), { timeout: 5000 });
    const sheet = await page.evaluate(() => ({
      text: document.querySelector("#sheetContent").textContent.replace(/\s+/g, " ").trim(),
      words: Array.from(document.querySelectorAll("#sheetContent .sheet-word b")).map((node) => node.textContent),
    }));
    check("day sheet lists that day's missed words",
      sheet.text.includes("未记住 2 个") && sheet.words.includes("abandon") && sheet.words.includes("adapt"), sheet);

    await sleep(380);
    await page.click('#sheetContent [data-wrong-word="abandon"]');
    await page.waitForSelector("#wordDetailClose", { timeout: 5000 });
    await sleep(220);
    const dayDetail = await page.evaluate(() => ({
      text: document.querySelector("#sheetContent").textContent.replace(/\s+/g, " ").trim(),
      button: document.querySelector("#wordDetailClose").textContent.trim(),
    }));
    check("clicking a word in the day sheet opens its detail card",
      dayDetail.text.includes("abandon") && dayDetail.text.includes("状态") &&
        dayDetail.button === "返回列表", dayDetail);
    await page.click("#wordDetailClose");
    await sleep(260);
    check("the detail card returns to the day sheet",
      await page.evaluate(() => {
        const text = document.querySelector("#sheetContent").textContent;
        return !document.querySelector("#sheet").classList.contains("hidden") &&
          text.includes("未记住 2 个");
      }));
    await sleep(360);
    await page.screenshot({ path: path.join(OUT, "28-checkin-day.png") });
    await page.evaluate(() => document.querySelector("#daySheetClose").click());
    await sleep(200);

    // The "today" dot lives in the current check-in month (04:00 rollover),
    // so go back there before asserting it.
    const todayKey = await page.evaluate(() => window.__enghelper.dateKey());
    const [todayYear, todayMonth] = todayKey.split("-").map(Number);
    check("calendar returns to today's month", await goToMonth(todayYear, todayMonth - 1), todayKey);
    const todayClass = await page.evaluate(
      () => document.querySelectorAll(".checkin-cell.is-today")[0]?.className || ""
    );
    check("today turns green after a perfect round", todayClass.includes("is-perfect"), todayClass);

    /* --------------------------------------- 5. random reinforcement */
    await page.evaluate(() => {
      const api = window.__enghelper;
      api.state.checkins["2026-11-21"] = { ...api.state.checkins["2026-11-21"], wrong: [], perfect: true };
      api.state.books[0].entries.forEach((entry) => { entry.mastered = true; });
      api.save();
      api.switchTab("library");
      api.Recite.openCheckin();
    });
    // Today already has a round, so check-in first reopens its day summary;
    // the "再记一轮" action leads to the start page with the random card.
    await page.waitForFunction(
      () => Boolean(document.querySelector('[data-rec-act="again"]')),
      { timeout: 5000 });
    await page.click('[data-rec-act="again"]');
    await page.waitForFunction(() => Boolean(document.querySelector("#checkinBooks [data-checkin-book]")), { timeout: 5000 });
    const randomStart = await page.evaluate(() => {
      const card = document.querySelector("#checkinBooks .checkin-book.active");
      const mode = document.querySelector('[data-recite-mode="en"]');
      return {
        meta: card ? card.querySelector(".checkin-book-meta").textContent.trim() : "",
        randomClass: card ? card.classList.contains("is-random") : false,
        disabled: mode ? mode.disabled : true,
      };
    });
    await sleep(260);
    await page.screenshot({ path: path.join(OUT, "29-checkin-random.png") });
    check("fully mastered book offers random reinforcement",
      randomStart.randomClass && randomStart.meta.includes("随机巩固") && !randomStart.disabled, randomStart);

    await page.evaluate(() => {
      const input = document.querySelector("#checkinCount");
      input.value = "3";
      input.dispatchEvent(new Event("change", { bubbles: true }));
      document.querySelector('[data-recite-mode="en"]').click();
    });
    await page.waitForSelector('[data-rec-act="remembered"]', { timeout: 20000 });
    const randomQueue = await page.evaluate(() => window.__enghelper.Recite.queue.map((item) => item.word));
    check("random reinforcement draws from all words", randomQueue.length === 3, randomQueue);
    await page.click('[data-rec-act="forgot"]');
    await page.waitForSelector('[data-rec-act="next"]', { timeout: 5000 });
    await page.click('[data-rec-act="next"]');
    await sleep(200);
    const unmasteredAgain = await page.evaluate(() => {
      const word = window.__enghelper.Recite.missedWords[0];
      const entry = window.__enghelper.state.books[0].entries.find(
        (item) => String(item.word).toLowerCase() === word);
      return { word, mastered: entry ? entry.mastered : null };
    });
    check("a miss during random reinforcement un-masters the word",
      unmasteredAgain.mastered === false, unmasteredAgain);
    await page.evaluate(() => window.__enghelper.Recite.close());
    await sleep(250);

    /* ------------------------------------------- 6. library scroll */
    await page.evaluate(() => {
      const api = window.__enghelper;
      const book = api.state.books[0];
      const stamp = "2026-11-01 00:00:00";
      book.entries = Array.from({ length: 220 }, (_, index) => ({
        word: `word${index}`,
        phonetic: "",
        translation: `测试释义 ${index}`,
        definition: "",
        tag: "cet4",
        source: "测试",
        note: "",
        added_at: stamp,
        updated_at: stamp,
        mastered: index % 2 === 0,
      }));
      api.save();
      api.switchTab("library");
    });
    await page.evaluate(() => document.querySelector(".shelf-card").click());
    await page.waitForFunction(() => document.querySelector("#tab-library").dataset.view === "detail", { timeout: 5000 });
    await page.evaluate(() => {
      const list = document.querySelector("#libList");
      list.scrollTop = 400;
    });
    await sleep(150);
    const scrollBefore = await page.evaluate(() => document.querySelector("#libList").scrollTop);
    await page.evaluate(() => window.__enghelper.renderLibrary());
    await sleep(150);
    const scrollAfter = await page.evaluate(() => document.querySelector("#libList").scrollTop);
    check("re-rendering the word list keeps the scroll position",
      scrollBefore > 200 && Math.abs(scrollAfter - scrollBefore) < 40,
      { scrollBefore, scrollAfter });

    await page.evaluate(() => document.querySelector("#libList [data-toggle-master]").click());
    await sleep(150);
    const scrollAfterToggle = await page.evaluate(() => document.querySelector("#libList").scrollTop);
    check("toggling mastery does not jump to the top",
      scrollAfterToggle > 200, { scrollAfterToggle });

    check("no page errors", errors.length === 0, errors.slice(0, 4));
    await browser.close();
    console.log(failed ? `${failed} check(s) failed` : "all check-in checks passed");
  } finally {
    cleanup();
  }
})();
