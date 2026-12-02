// The accessibility criteria catalogue stays complete and consistent
// (P105-S18, ADR 0286 Decision 2): every WCAG 2.1 A/AA criterion, the six
// A/AA criteria new in WCAG 2.2, the EN 301 549 clauses that apply, every
// target per criterion, and a reason or evidence where the status asks for it.
import assert from "node:assert/strict";
import fs from "node:fs";
import { test } from "node:test";

const catalogue = JSON.parse(
  fs.readFileSync(new URL("../../../docs/accessibility/criteria.json", import.meta.url), "utf8")
);

const WCAG21 = [
  "1.1.1", "1.2.1", "1.2.2", "1.2.3", "1.2.4", "1.2.5", "1.3.1", "1.3.2", "1.3.3", "1.3.4", "1.3.5",
  "1.4.1", "1.4.2", "1.4.3", "1.4.4", "1.4.5", "1.4.10", "1.4.11", "1.4.12", "1.4.13", "2.1.1", "2.1.2",
  "2.1.4", "2.2.1", "2.2.2", "2.3.1", "2.4.1", "2.4.2", "2.4.3", "2.4.4", "2.4.5", "2.4.6", "2.4.7",
  "2.5.1", "2.5.2", "2.5.3", "2.5.4", "3.1.1", "3.1.2", "3.2.1", "3.2.2", "3.2.3", "3.2.4", "3.3.1",
  "3.3.2", "3.3.3", "3.3.4", "4.1.1", "4.1.2", "4.1.3",
];
const WCAG22_NEW = ["2.4.11", "2.5.7", "2.5.8", "3.2.6", "3.3.7", "3.3.8"];
const CLAUSES = ["5.2", "5.3", "5.4", "5.9", "11.7", "11.8.1", "11.8.2", "11.8.3", "11.8.4", "11.8.5", "12.1.1", "12.1.2", "12.2.2", "12.2.3", "12.2.4"];
const TARGETS = ["user-ui", "admin-ui", "reviewer-ui", "migration-console", "process-designer", "office-addin", "pdf"];

function checkStatus(where, value) {
  assert.ok(Object.hasOwn(catalogue.statuses, value.status), `${where}: unknown status ${value.status}`);
  if (value.status === "teilweise" || value.status === "nicht_anwendbar") {
    assert.ok(value.note && value.note.length > 10, `${where}: ${value.status} needs a note`);
  }
  if (value.status === "erfüllt") {
    assert.ok(value.evidence && value.evidence.length > 10, `${where}: erfüllt needs evidence`);
  }
}

test("every WCAG 2.1 A/AA criterion and the WCAG 2.2 additions, once", () => {
  const ids = catalogue.criteria.map((c) => c.id);
  assert.deepEqual([...ids].sort(), [...WCAG21, ...WCAG22_NEW].sort());
  assert.equal(new Set(ids).size, ids.length);
  for (const c of catalogue.criteria) {
    assert.ok(["A", "AA"].includes(c.level), c.id);
    assert.equal(c.wcag, WCAG22_NEW.includes(c.id) ? "2.2" : c.wcag, c.id);
    assert.ok(["2.0", "2.1", "2.2"].includes(c.wcag), c.id);
    assert.equal(c.en301549, `9.${c.id}`);
    assert.ok(c.title && c.checks.length > 0, c.id);
    for (const check of c.checks) assert.ok(Object.hasOwn(catalogue.checks, check), `${c.id}: ${check}`);
  }
});

test("targets are the six web apps and the generated PDFs; statuses are valid", () => {
  assert.deepEqual(Object.keys(catalogue.targets), TARGETS);
  for (const c of catalogue.criteria) {
    for (const key of Object.keys(c.targets)) assert.ok(TARGETS.includes(key), `${c.id}: ${key}`);
    for (const target of TARGETS) {
      const value = c.targets[target] ?? { status: "offen" };
      checkStatus(`${c.id}/${target}`, value);
    }
  }
});

test("the EN 301 549 clauses beyond the web criteria", () => {
  assert.deepEqual(catalogue.clauses.map((c) => c.id), CLAUSES);
  for (const c of catalogue.clauses) {
    assert.ok(c.title, c.id);
    checkStatus(c.id, c);
  }
});

test("known findings name an app, a view, a kind and the session that fixes them", () => {
  const known = JSON.parse(
    fs.readFileSync(new URL("../../../docs/accessibility/known-findings.json", import.meta.url), "utf8")
  ).findings;
  for (const k of known) {
    assert.ok(TARGETS.includes(k.app), JSON.stringify(k));
    assert.ok(k.view && k.kind && k.note, JSON.stringify(k));
    assert.match(k.session, /^P\d+-S\d+$/);
  }
});
