import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SITE_JS_PATH = path.join(ROOT, "site", "assets", "site.js");
const SITE_JS_CODE = fs.readFileSync(SITE_JS_PATH, "utf8");

function makeClassList(initial = []) {
  const set = new Set(initial);
  return {
    add: (...cls) => cls.forEach((c) => c && set.add(c)),
    remove: (...cls) => cls.forEach((c) => set.delete(c)),
    contains: (c) => set.has(c),
    toggle: (c, force) => {
      if (force === undefined) {
        if (set.has(c)) { set.delete(c); return false; }
        set.add(c); return true;
      }
      if (force) set.add(c); else set.delete(c);
      return !!force;
    },
  };
}

function makeElement(tag = "div", opts = {}) {
  const attrs = new Map(Object.entries(opts.attrs || {}));
  const listeners = new Map();
  const children = [];
  const el = {
    tagName: tag.toUpperCase(),
    id: opts.id || "",
    textContent: opts.textContent || "",
    hidden: !!opts.hidden,
    tabIndex: opts.tabIndex ?? 0,
    offsetLeft: opts.offsetLeft ?? 0,
    offsetWidth: opts.offsetWidth ?? 100,
    scrollTop: 0,
    scrollHeight: 0,
    focused: false,
    dataset: { ...(opts.dataset || {}) },
    classList: makeClassList(opts.classes || []),
    style: {
      _props: new Map(),
      setProperty(k, v) { this._props.set(k, v); },
      getPropertyValue(k) { return this._props.get(k) || ""; },
    },
    children,
    appendChild(child) { children.push(child); return child; },
    getAttribute(k) {
      if (k === "id") return el.id || null;
      return attrs.has(k) ? attrs.get(k) : null;
    },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    hasAttribute(k) { return attrs.has(k); },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    dispatchEvent(ev) {
      const list = listeners.get(ev.type) || [];
      for (const fn of list) fn.call(el, ev);
      return true;
    },
    click() { el.dispatchEvent({ type: "click", preventDefault() {} }); },
    focus() { el.focused = true; },
    getBoundingClientRect() { return opts.rect || { top: 0, bottom: 100, left: 0, width: 100, height: 100 }; },
    querySelector(sel) { return opts.qs?.[sel] ?? null; },
    querySelectorAll(sel) { return opts.qsa?.[sel] ?? []; },
  };
  for (const [k, v] of Object.entries(opts.attrs || {})) attrs.set(k, String(v));
  return el;
}

function createHarness(options = {}) {
  const storage = new Map(Object.entries(options.storage || {}));
  const replacedUrls = [];
  const copiedTexts = [];
  const winListeners = new Map();

  const htmlEl = makeElement("html", {
    dataset: { ...(options.theme ? { theme: options.theme } : {}) },
  });
  htmlEl.lang = options.lang || "en";

  const themeBtn = makeElement("button", { classes: ["theme"] });
  const langLink = makeElement("a", { dataset: { lang: "tr" } });

  const copyTarget = makeElement("pre", { id: "cmd-1", textContent: "pip install computer-use-linux" });
  const copyLabel = makeElement("span", { textContent: "Copy" });
  const copyBtn = makeElement("button", {
    dataset: { copy: "#cmd-1", done: "Copied" },
    qs: { "[data-label]": copyLabel },
  });

  const panelLin = makeElement("div", { id: "panel-lin" });
  const panelWin = makeElement("div", { id: "panel-win" });
  const panelMac = makeElement("div", { id: "panel-mac" });
  const tabLin = makeElement("button", {
    attrs: { role: "tab", "aria-controls": "panel-lin", "aria-selected": "true" },
    dataset: { os: "linux" },
    offsetLeft: 0,
    offsetWidth: 80,
  });
  const tabWin = makeElement("button", {
    attrs: { role: "tab", "aria-controls": "panel-win", "aria-selected": "false" },
    dataset: { os: "windows" },
    offsetLeft: 80,
    offsetWidth: 90,
  });
  const tabMac = makeElement("button", {
    attrs: { role: "tab", "aria-controls": "panel-mac", "aria-selected": "false" },
    dataset: { os: "macos" },
    offsetLeft: 170,
    offsetWidth: 85,
  });
  const tabList = makeElement("div", { attrs: { role: "tablist" } });
  const tabInd = makeElement("div", { classes: ["tab-ind"] });
  const tabsRoot = makeElement("div", {
    attrs: options.osTabs ? { "data-tabs": "", "data-os-tabs": "" } : { "data-tabs": "" },
    qs: { '[role="tablist"]': tabList, ".tab-ind": tabInd },
    qsa: { '[role="tab"]': [tabLin, tabWin, tabMac] },
  });

  // Minimal replay stage elements when replay is enabled
  let replay = null;
  if (options.withReplay) {
    const dummy = () => makeElement("div");
    const winMap = { term: makeElement("div"), set: makeElement("div"), web: makeElement("div") };
    const desk = {
      ...makeElement("div"),
      querySelector(sel) {
        if (sel === '[data-win="term"]') return winMap.term;
        if (sel === '[data-win="set"]') return winMap.set;
        if (sel === '[data-win="web"]') return winMap.web;
        return dummy();
      },
      querySelectorAll() { return []; },
    };
    const ch0 = makeElement("button", { dataset: { ch: "0" } });
    const ch1 = makeElement("button", { dataset: { ch: "1" } });
    const ch2 = makeElement("button", { dataset: { ch: "2" } });
    const caption = makeElement("p");
    const log = makeElement("div");
    const toggle = makeElement("button", { dataset: { playLabel: "Play", pauseLabel: "Pause", againLabel: "Again" } });
    const agent = makeElement("div");
    const stage = makeElement("div", {
      qs: { ".desk": desk, "[data-log]": log, "[data-caption]": caption, "[data-toggle]": toggle, "[data-agent]": agent },
      qsa: { "[data-ch]": [ch0, ch1, ch2] },
    });
    const i18nEl = makeElement("script", {
      textContent: JSON.stringify({
        termMsg: "Fix both",
        captions: ["Cap 0", "Cap 1", "Cap 2", "Cap 3", "Cap 4"],
      }),
    });
    replay = { stage, i18nEl, chButtons: [ch0, ch1, ch2], caption, log };
  }

  const byId = new Map([
    ["cmd-1", copyTarget],
    ["panel-lin", panelLin],
    ["panel-win", panelWin],
    ["panel-mac", panelMac],
  ]);

  const doc = {
    documentElement: htmlEl,
    body: makeElement("body"),
    fonts: null,
    getElementById: (id) => byId.get(id) || null,
    createElement: (tag) => makeElement(tag),
    querySelector(sel) {
      if (sel === ".theme") return themeBtn;
      if (sel === "#cmd-1") return copyTarget;
      if (sel === "[data-replay]") return replay ? replay.stage : null;
      if (sel === "#replay-i18n") return replay ? replay.i18nEl : null;
      return null;
    },
    querySelectorAll(sel) {
      if (sel === "[data-lang]") return [langLink];
      if (sel === "[data-copy]") return [copyBtn];
      if (sel === "[data-tabs]") return [tabsRoot];
      return [];
    },
  };

  const sandbox = {
    document: doc,
    localStorage: {
      getItem: (k) => (storage.has(k) ? storage.get(k) : null),
      setItem: (k, v) => storage.set(k, String(v)),
    },
    navigator: {
      language: options.navLang || "en-US",
      languages: [options.navLang || "en-US"],
      platform: options.platform || "Linux x86_64",
      userAgent: options.userAgent || "Mozilla/5.0 (X11; Linux x86_64)",
      clipboard: {
        writeText: (txt) => { copiedTexts.push(txt); return Promise.resolve(); },
      },
    },
    location: {
      hash: options.hash || "",
      replace: (url) => replacedUrls.push(url),
    },
    matchMedia: (q) => ({
      matches: q.includes("prefers-reduced-motion") ? (options.reducedMotion ?? true) : false,
    }),
    addEventListener: (type, fn) => {
      if (!winListeners.has(type)) winListeners.set(type, []);
      winListeners.get(type).push(fn);
    },
    requestAnimationFrame: () => 0,
    CustomEvent: class CustomEvent { constructor(type) { this.type = type; } },
    innerHeight: 900,
    scrollY: 0,
    setTimeout,
    clearTimeout,
    Promise,
    JSON,
    Array,
  };
  sandbox.window = sandbox;
  vm.runInNewContext(SITE_JS_CODE, sandbox, { filename: SITE_JS_PATH });

  return {
    htmlEl,
    themeBtn,
    langLink,
    copyBtn,
    copyLabel,
    copiedTexts,
    tabLin,
    tabWin,
    tabMac,
    panelLin,
    panelWin,
    panelMac,
    tabInd,
    storage,
    replacedUrls,
    replay,
  };
}

test("site.js executes cleanly in a minimal DOM sandbox", () => {
  const h = createHarness();
  assert.equal(h.replacedUrls.length, 0);
});

test("language preference: redirects first-visit Turkish browser and persists click choice", () => {
  const firstVisit = createHarness({ navLang: "tr-TR", hash: "#install" });
  assert.deepEqual(firstVisit.replacedUrls, ["/tr/#install"]);

  const remembered = createHarness({ navLang: "tr-TR", storage: { "nr-lang": "en" } });
  assert.deepEqual(remembered.replacedUrls, []);

  remembered.langLink.click();
  assert.equal(remembered.storage.get("nr-lang"), "tr");
});

test("theme toggle switches between dark and light and persists in localStorage", () => {
  const h = createHarness();
  h.themeBtn.click();
  assert.equal(h.htmlEl.dataset.theme, "light");
  assert.equal(h.storage.get("nr-theme"), "light");

  h.themeBtn.click();
  assert.equal(h.htmlEl.dataset.theme, "dark");
  assert.equal(h.storage.get("nr-theme"), "dark");
});

test("tab switching updates ARIA attributes, panel visibility, and keyboard navigation", () => {
  const h = createHarness();
  assert.equal(h.tabLin.getAttribute("aria-selected"), "true");
  assert.equal(h.panelLin.hidden, false);
  assert.equal(h.panelWin.hidden, true);
  assert.equal(h.panelMac.hidden, true);

  h.tabWin.click();
  assert.equal(h.tabLin.getAttribute("aria-selected"), "false");
  assert.equal(h.tabLin.tabIndex, -1);
  assert.equal(h.tabWin.getAttribute("aria-selected"), "true");
  assert.equal(h.tabWin.tabIndex, 0);
  assert.equal(h.panelLin.hidden, true);
  assert.equal(h.panelWin.hidden, false);

  h.tabWin.dispatchEvent({ type: "keydown", key: "ArrowRight", preventDefault() {} });
  assert.equal(h.tabMac.getAttribute("aria-selected"), "true");
  assert.equal(h.tabMac.focused, true);
  assert.equal(h.panelMac.hidden, false);

  h.tabMac.dispatchEvent({ type: "keydown", key: "Home", preventDefault() {} });
  assert.equal(h.tabLin.getAttribute("aria-selected"), "true");

  h.tabLin.dispatchEvent({ type: "keydown", key: "End", preventDefault() {} });
  assert.equal(h.tabMac.getAttribute("aria-selected"), "true");
});

test("OS tab auto-selection picks Windows or macOS when data-os-tabs is present", () => {
  const winH = createHarness({ osTabs: true, platform: "Win32" });
  assert.equal(winH.tabWin.getAttribute("aria-selected"), "true");
  assert.equal(winH.panelWin.hidden, false);

  const macH = createHarness({ osTabs: true, platform: "MacIntel" });
  assert.equal(macH.tabMac.getAttribute("aria-selected"), "true");
  assert.equal(macH.panelMac.hidden, false);
});

test("copy button writes target text to clipboard and updates button state", async () => {
  const h = createHarness();
  h.copyBtn.click();
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(h.copiedTexts, ["pip install computer-use-linux"]);
  assert.equal(h.copyBtn.classList.contains("done"), true);
  assert.equal(h.copyLabel.textContent, "Copied");
});

test("replay chapter selection updates aria-selected and caption in reduced-motion mode", async () => {
  const h = createHarness({ withReplay: true, reducedMotion: true });
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(h.replay.chButtons[0].getAttribute("aria-selected"), "true");
  assert.equal(h.replay.caption.textContent, "Cap 0");

  h.replay.chButtons[2].click();
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(h.replay.chButtons[0].getAttribute("aria-selected"), "false");
  assert.equal(h.replay.chButtons[2].getAttribute("aria-selected"), "true");
  assert.equal(h.replay.caption.textContent, "Cap 2");
});
