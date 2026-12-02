// OG Doc accessibility check in a real browser (P105-S18, ADR 0286 Decision 2).
//
// Against the running compose stack, per app and view:
// - axe-core with the WCAG 2.0/2.1/2.2 A+AA rules, colour contrast included,
//   in the light, dark and high-contrast themes at 1400 px and at 320 px;
// - reflow: no horizontal page scroll at 320 px (WCAG 1.4.10) and at the
//   200 % zoom width (700 px, 1.4.4);
// - a keyboard walk with Tab: every focused element is visible and shows a
//   focus indicator (2.4.7), focus moves on (no trap, 2.1.2); whether the
//   focused element is covered by something else is a probe (2.4.11);
// - a text-spacing probe (1.4.12): the WCAG spacing is injected and clipped
//   text is listed.
// Failures (axe, reflow, focus indicator, trap) set the exit code; probes are
// listed for a person to judge. In long lists axe checks the first 50 rows.
//
// Usage: node check.mjs [--app user-ui ...] [--quick] [--out DIR] [--host localhost]
//   --quick: light theme at 1400 px only, no walk and no probes.

import { chromium } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const AXE_SOURCE = fs.readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
const THEMES = ["light", "dark", "high-contrast"];
const WIDE = { width: 1400, height: 900 };
const NARROW = { width: 320, height: 720 };
const ZOOM_200 = { width: 700, height: 450 };
const MAX_TABS = 60;
// A view that takes longer is recorded as a failure and the page is replaced
// (a hung evaluate can't be cancelled otherwise).
const VIEW_TIMEOUT_MS = 240000;

function withTimeout(promise, ms, label) {
  let timer;
  return Promise.race([
    promise,
    new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(`timeout after ${ms / 1000}s: ${label}`)), ms);
    }),
  ]).finally(() => clearTimeout(timer));
}

const args = process.argv.slice(2);
const option = (name, fallback) => {
  const i = args.indexOf(name);
  return i === -1 ? fallback : args[i + 1];
};
const selectedApps = args.flatMap((a, i) => (args[i - 1] === "--app" ? [a] : []));
const quick = args.includes("--quick");
const host = option("--host", "localhost");
const outDir = path.resolve(option("--out", new URL("../../.test-results/a11y", import.meta.url).pathname));
const KNOWN = JSON.parse(
  fs.readFileSync(new URL("../../docs/accessibility/known-findings.json", import.meta.url), "utf8")
).findings;
const knownUsed = new Set();
function knownFor(app, view, failure) {
  const index = KNOWN.findIndex(
    (k) => k.app === app && k.view === view && k.kind === failure.kind && (!k.rule || k.rule === failure.rule)
  );
  if (index !== -1) knownUsed.add(index);
  return index === -1 ? null : KNOWN[index];
}
const USER = process.env.A11Y_USER || "users-admin";
const PASSWORD = process.env.A11Y_PASSWORD || "users-admin";

async function settle(page, ms = 700) {
  await page.waitForLoadState("networkidle", { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(ms);
}

async function login(page, base) {
  await page.goto(`${base}/login`);
  await settle(page);
  await page.locator("#username").fill(USER);
  await page.locator("#password").fill(PASSWORD);
  await page.getByRole("button", { name: "Anmelden" }).click();
  await page.waitForURL((u) => !u.pathname.startsWith("/login"), { timeout: 30000 });
  await settle(page);
}

// --- The views per app -----------------------------------------------------

const userUiViews = async (page, base) => {
  const views = [{ name: "login", go: async (page) => {}, anonymous: true }];
  views.push({ name: "start", go: async (page) => { await page.goto(base); await settle(page); } });
  views.push({
    name: "upload-dialog",
    go: async (page) => {
      await page.goto(base);
      await settle(page);
      await page.getByRole("button", { name: "Hochladen", exact: true }).first().click();
      await settle(page, 400);
    },
  });
  views.push({
    name: "document",
    go: async (page) => {
      await page.goto(base);
      await settle(page);
      const doc = page.locator('li[data-entry-kind="document"] .entry-name').first();
      if (!(await doc.count())) {
        await page.locator("li.entry-row .entry-name").first().click();
        await settle(page);
      }
      await page.locator('li[data-entry-kind="document"] .entry-name').first().click();
      await settle(page, 1200);
    },
  });
  // Every pane of the icon rail.
  await page.goto(base);
  await settle(page);
  const rail = page.getByRole("navigation").first();
  const count = await rail.getByRole("button").count();
  for (let i = 0; i < Math.min(count, 16); i++) {
    const button = rail.getByRole("button").nth(i);
    const label =
      (await button.getAttribute("aria-label")) ||
      (await button.getAttribute("title")) ||
      (await button.innerText()).trim() ||
      `pane-${i}`;
    views.push({
      name: `pane:${label.replace(/\s*\(.*\)$/, "")}`,
      go: async (page) => {
        await page.goto(base);
        await settle(page);
        await page.getByRole("navigation").first().getByRole("button").nth(i).click();
        await settle(page, 600);
      },
    });
  }
  return views;
};

const adminUiViews = async (page, base) => {
  const views = [{ name: "login", go: async (page) => {}, anonymous: true }];
  await page.goto(base);
  await settle(page);
  // Collapsed navigation groups hold no links; open them first. Pages the
  // account lacks the capability for are not listed at all: for full
  // coverage run with an account that has every admin role (A11Y_USER).
  for (const toggle of await page.locator('nav button[aria-expanded="false"]').all()) {
    await toggle.click().catch(() => {});
  }
  const hrefs = await page.evaluate(() =>
    Array.from(new Set(Array.from(document.querySelectorAll("nav a[href^='/']")).map((a) => a.getAttribute("href"))))
  );
  for (const href of ["/", ...hrefs.filter((h) => h !== "/")]) {
    views.push({ name: href, go: async (page) => { await page.goto(`${base}${href}`); await settle(page); } });
  }
  return views;
};

// Login, start and every page of the app's main navigation (P105-S22).
const simpleViews = async (page, base) => {
  const views = [
    { name: "login", go: async (page) => {}, anonymous: true },
    { name: "start", go: async (page) => { await page.goto(base); await settle(page); } },
  ];
  await page.goto(base);
  await settle(page);
  const hrefs = await page.evaluate(() =>
    Array.from(new Set(Array.from(document.querySelectorAll("nav a[href^='/']")).map((a) => a.getAttribute("href"))))
  );
  for (const href of hrefs.filter((h) => h !== "/")) {
    views.push({ name: href, go: async (page) => { await page.goto(`${base}${href}`); await settle(page); } });
  }
  return views;
};

// The lists, the BPMN designer in both views and the DMN designer (P105-S23).
const processDesignerViews = async (_page, base) => [
  { name: "login", go: async (page) => {}, anonymous: true },
  { name: "start", go: async (page) => { await page.goto(base); await settle(page); } },
  {
    name: "dmn-list",
    go: async (page) => {
      await page.goto(base);
      await settle(page);
      await page.getByRole("button", { name: /Entscheidungstabellen/ }).click();
      await settle(page, 400);
    },
  },
  { name: "/designer/ canvas", go: async (page) => { await page.goto(`${base}/designer/`); await settle(page, 1500); } },
  {
    name: "/designer/ list",
    go: async (page) => {
      await page.goto(`${base}/designer/`);
      await settle(page, 1500);
      await page.getByRole("button", { name: "Ablauf als Liste" }).click();
      await settle(page, 400);
    },
  },
  { name: "/dmn-designer/", go: async (page) => { await page.goto(`${base}/dmn-designer/`); await settle(page, 1500); } },
];

const APPS = {
  "user-ui": { port: 3000, views: userUiViews },
  "admin-ui": { port: 3001, views: adminUiViews },
  "process-designer": { port: 3002, views: processDesignerViews },
  "migration-console": { port: 3004, views: simpleViews },
  "reviewer-ui": { port: 3005, views: simpleViews },
  "office-addin": {
    port: 3006,
    noLogin: true,
    views: async (_page, base) => [{ name: "start", go: async (page) => { await page.goto(`${base}/`); await settle(page); } }],
  },
};

// --- Checks ----------------------------------------------------------------

async function runAxe(page) {
  await page.addScriptTag({ content: AXE_SOURCE }).catch(() => {});
  return page.evaluate(async (tags) => {
    // Long lists repeat one row pattern; checking every row of a list with
    // thousands of entries (the dev stack's test leftovers) takes minutes.
    // Rows after the 50th are left out; the first 50 stand for the pattern.
    const tail = "tbody > tr:nth-child(n+51), ul > li:nth-child(n+51), ol > li:nth-child(n+51)";
    const context = document.querySelector(tail) ? { include: [["html"]], exclude: [[tail]] } : document;
    const result = await window.axe.run(context, { runOnly: { type: "tag", values: tags } });
    return result.violations.map((v) => ({
      rule: v.id,
      impact: v.impact,
      wcag: v.tags.filter((t) => /^wcag\d{3,4}$/.test(t)),
      help: v.help,
      nodes: v.nodes.length,
      targets: v.nodes.slice(0, 3).map((n) => n.target.join(" ")),
      detail: v.nodes[0]?.any.map((a) => a.message).join(" | ").slice(0, 240) || "",
    }));
  }, AXE_TAGS);
}

async function horizontalOverflow(page) {
  return page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
}

async function setTheme(page, theme) {
  await page.evaluate((t) => {
    document.documentElement.dataset.theme = t;
  }, theme);
  await page.waitForTimeout(250);
}

async function keyboardWalk(page) {
  const findings = [];
  const seen = [];
  const seenIds = [];
  await page.evaluate(() => {
    document.activeElement?.blur?.();
    window.scrollTo(0, 0);
  });
  let repeats = 0;
  let last = null;
  for (let i = 0; i < MAX_TABS; i++) {
    await page.keyboard.press("Tab");
    const info = await page.evaluate(() => {
      const el = document.activeElement;
      if (!el || el === document.body) return { body: true };
      // Elements are told apart by a mark of their own, not by their text:
      // many rows have a button with the same name.
      if (!el.dataset.a11yWalk) el.dataset.a11yWalk = String((window.__a11yWalk = (window.__a11yWalk || 0) + 1));
      const describe = (n) => {
        const name = n.getAttribute("aria-label") || n.textContent?.trim().slice(0, 40) || "";
        return `${n.tagName.toLowerCase()}${n.id ? "#" + n.id : ""}${n.getAttribute("role") ? "[role=" + n.getAttribute("role") + "]" : ""} "${name}"`;
      };
      const rect = el.getBoundingClientRect();
      const style = getComputedStyle(el);
      const ring = (st) =>
        (st.outlineStyle !== "none" && parseFloat(st.outlineWidth) > 0) || (st.boxShadow && st.boxShadow !== "none");
      // The ring may sit on a pseudo element (dockview's tabs draw it on ::after).
      const outline = ring(style) || ring(getComputedStyle(el, "::after")) || ring(getComputedStyle(el, "::before"));
      const shadow = false;
      // A focus indicator can also come from a pseudo element or a changed
      // border/background; those count when they differ from the unfocused
      // look, which is checked by blurring for a moment.
      const focusedLook = [style.outlineStyle, style.outlineWidth, style.boxShadow, style.borderColor, style.backgroundColor, style.textDecorationLine, style.color].join("|");
      const visible = rect.width > 0 && rect.height > 0;
      let covered = false;
      if (visible) {
        const x = Math.min(Math.max(rect.left + rect.width / 2, 0), window.innerWidth - 1);
        const y = Math.min(Math.max(rect.top + rect.height / 2, 0), window.innerHeight - 1);
        const top = document.elementFromPoint(x, y);
        covered = !!top && top !== el && !el.contains(top) && !top.contains(el) && !(el.labels && Array.from(el.labels).some((l) => l.contains(top)));
      }
      const segmented = el.tagName === "INPUT" && ["date", "time", "datetime-local", "month", "week"].includes(el.type);
      return { key: describe(el), id: el.dataset.a11yWalk, segmented, visible, indicator: outline || shadow, focusedLook, covered };
    });
    if (info.body) {
      if (seen.length > 0) break; // wrapped around the page
      continue;
    }
    if (info.id === last) {
      repeats++;
      // Date and time inputs take several Tabs for their own parts (day,
      // month, year) in Chromium; that is not a trap.
      if (repeats >= (info.segmented ? 6 : 3)) {
        findings.push({ kind: "keyboard-trap", wcag: ["wcag212"], target: info.key });
        break;
      }
    } else repeats = 0;
    last = info.id;
    if (seenIds.length > 3 && seenIds[0] === info.id) break; // full circle
    seenIds.push(info.id);
    seen.push(info.key);
    if (!info.visible) {
      findings.push({ kind: "focus-invisible", wcag: ["wcag247"], target: info.key, probe: true });
      continue;
    }
    // Date/time inputs: blurring and refocusing would reset them to their
    // first part and keep the walk inside; their ring is checked by eye.
    if (!info.indicator && !info.segmented) {
      const unfocusedLook = await page.evaluate(() => {
        const el = document.activeElement;
        el.blur();
        const style = getComputedStyle(el);
        const look = [style.outlineStyle, style.outlineWidth, style.boxShadow, style.borderColor, style.backgroundColor, style.textDecorationLine, style.color].join("|");
        el.focus({ focusVisible: true });
        return look;
      });
      if (unfocusedLook === info.focusedLook) {
        findings.push({ kind: "focus-indicator", wcag: ["wcag247"], target: info.key });
      }
    }
    if (info.covered) findings.push({ kind: "focus-obscured", wcag: ["wcag2411"], target: info.key, probe: true });
  }
  return { findings, order: seen };
}

async function textSpacingProbe(page) {
  return page.evaluate(() => {
    const style = document.createElement("style");
    style.id = "a11y-text-spacing";
    style.textContent =
      "* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; } p { margin-bottom: 2em !important; }";
    document.head.appendChild(style);
    const clipped = [];
    for (const el of document.querySelectorAll("body *")) {
      const s = getComputedStyle(el);
      if (!["hidden", "clip"].includes(s.overflowX) && !["hidden", "clip"].includes(s.overflowY)) continue;
      if (!el.textContent?.trim() || el.children.length > 8) continue;
      if (el.closest('[aria-hidden="true"]')) continue; // decorative, e.g. the login illustration
      const box = el.getBoundingClientRect();
      if (box.width <= 2 || box.height <= 2) continue; // visually hidden on purpose (sr-only)
      // Deliberate truncation (ellipsis, line clamp) with the full text elsewhere.
      if (s.textOverflow === "ellipsis" || (s.webkitLineClamp && s.webkitLineClamp !== "none")) continue;
      if (el.scrollWidth > el.clientWidth + 2 || el.scrollHeight > el.clientHeight + 2) {
        clipped.push(`${el.tagName.toLowerCase()}.${String(el.className).split(" ").slice(0, 2).join(".")} "${el.textContent.trim().slice(0, 30)}"`);
      }
    }
    style.remove();
    return clipped.slice(0, 10);
  });
}

// --- Run -------------------------------------------------------------------

const report = { started: new Date().toISOString(), quick, apps: {} };
const browser = await chromium.launch();
let failures = 0;
let probes = 0;

for (const [app, conf] of Object.entries(APPS)) {
  if (selectedApps.length && !selectedApps.includes(app)) continue;
  const base = `http://${host}:${conf.port}`;
  let page = await browser.newPage({ viewport: WIDE });
  const results = [];
  try {
    if (!conf.noLogin) {
      await page.goto(`${base}/login`);
      await settle(page);
    }
    // The login view and the help and statement pages (P105-S25) are
    // checked without signing in; the others after.
    const anonymousViews = [
      ...(conf.noLogin ? [] : [{ name: "login", path: "/login" }]),
      { name: "/hilfe/", path: "/hilfe/" },
      { name: "/barrierefreiheit/", path: "/barrierefreiheit/" },
    ];
    if (!conf.noLogin) await login(page, base);
    const views = (await conf.views(page, base)).filter((v) => !v.anonymous);
    const all = [...anonymousViews.map((v) => ({ ...v, anonymous: true })), ...views];
    for (const view of all) {
      const entry = { view: view.name, failures: [], probes: [] };
      try {
        if (view.anonymous) {
          const anon = await browser.newPage({ viewport: WIDE });
          await anon.goto(`${base}${view.path}`);
          await settle(anon);
          await checkVariants(anon, entry, view, true);
          await anon.close();
        } else {
          await withTimeout(
            (async () => {
              await page.setViewportSize(WIDE);
              await view.go(page);
              await checkVariants(page, entry, view, false);
            })(),
            VIEW_TIMEOUT_MS,
            view.name
          );
        }
      } catch (error) {
        entry.failures.push({ kind: "view-error", target: String(error).slice(0, 200) });
        if (String(error).includes("timeout after")) {
          await page.close().catch(() => {});
          page = await browser.newPage({ viewport: WIDE });
          if (!conf.noLogin) await login(page, base);
        }
      }
      entry.known = [];
      entry.failures = entry.failures.filter((f) => {
        const known = knownFor(app, view.name, f);
        if (known) entry.known.push({ ...f, session: known.session });
        return !known;
      });
      failures += entry.failures.length;
      probes += entry.probes.length;
      results.push(entry);
      const mark = entry.failures.length ? "FEHLER" : "ok";
      console.log(`${app.padEnd(18)} ${view.name.slice(0, 40).padEnd(40)} ${mark.padEnd(6)} ${entry.failures.length} Fehler, ${entry.probes.length} Hinweise${entry.known.length ? `, ${entry.known.length} bekannt` : ""}`);
    }
  } catch (error) {
    results.push({ view: "(app)", failures: [{ kind: "app-error", target: String(error).slice(0, 300) }], probes: [] });
    failures++;
    console.log(`${app}: ${String(error).slice(0, 200)}`);
  }
  report.apps[app] = results;
  await page.close();
}

async function checkVariants(page, entry, view, anonymous) {
  const themes = quick ? ["light"] : THEMES;
  for (const theme of themes) {
    await setTheme(page, theme);
    for (const v of await runAxe(page)) entry.failures.push({ kind: "axe", theme, width: WIDE.width, ...v });
  }
  await setTheme(page, "light");
  if (quick) return;
  const walk = await keyboardWalk(page);
  entry.focusOrder = walk.order;
  for (const f of walk.findings) (f.probe ? entry.probes : entry.failures).push(f);
  const clipped = await textSpacingProbe(page);
  for (const target of clipped) entry.probes.push({ kind: "text-spacing", wcag: ["wcag1412"], target });
  for (const [size, label, wcag] of [[NARROW, "reflow-320", "wcag1410"], [ZOOM_200, "zoom-200", "wcag144"]]) {
    await page.setViewportSize(size);
    await page.waitForTimeout(400);
    const overflow = await horizontalOverflow(page);
    if (overflow > 1) entry.failures.push({ kind: label, wcag: [wcag], target: `${overflow}px horizontal scroll` });
    if (size === NARROW) {
      for (const v of await runAxe(page)) entry.failures.push({ kind: "axe", theme: "light", width: NARROW.width, ...v });
    }
  }
  await page.setViewportSize(WIDE);
  void anonymous;
  void view;
}

await browser.close();
report.finished = new Date().toISOString();
report.failures = failures;
report.probes = probes;
fs.mkdirSync(outDir, { recursive: true });
fs.writeFileSync(path.join(outDir, "a11y-report.json"), JSON.stringify(report, null, 1));

const lines = [`# a11y-check ${report.started}`, "", `Fehler: ${failures}, Hinweise: ${probes}${quick ? " (quick)" : ""}`, ""];
for (const [app, results] of Object.entries(report.apps)) {
  for (const r of results) {
    for (const f of r.failures) lines.push(`- **${app} ${r.view}** ${f.kind}${f.rule ? " " + f.rule : ""}${f.theme ? " [" + f.theme + "/" + f.width + "]" : ""}: ${f.targets ? f.targets.join(", ") : f.target}${f.detail ? " (" + f.detail + ")" : ""}`);
    for (const k of r.known || []) lines.push(`- bekannt (${k.session}) ${app} ${r.view} ${k.kind}${k.rule ? " " + k.rule : ""}: ${k.targets ? k.targets.join(", ") : k.target}`);
    for (const p of r.probes) lines.push(`- Hinweis ${app} ${r.view} ${p.kind}: ${p.target}`);
  }
}
// Known entries for the apps checked here that no longer occur: fixed?
const checkedApps = new Set(Object.keys(report.apps));
const stale = KNOWN.filter((k, i) => checkedApps.has(k.app) && !knownUsed.has(i) && !quick);
for (const k of stale) lines.push(`- nicht mehr gesehen, Eintrag entfernen? ${k.app} ${k.view} ${k.kind} (${k.session})`);
report.stale = stale;
fs.writeFileSync(path.join(outDir, "a11y-report.json"), JSON.stringify(report, null, 1));
fs.writeFileSync(path.join(outDir, "a11y-report.md"), lines.join("\n") + "\n");
console.log(`\nFehler: ${failures}, Hinweise: ${probes}. Bericht: ${path.join(outDir, "a11y-report.md")}`);
process.exit(failures ? 1 : 0);
