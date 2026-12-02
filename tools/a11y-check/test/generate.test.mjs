// The help and statement generator (P105-S25, ADR 0286): the Markdown
// subset, escaping, and that the committed generated files are current.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { test } from "node:test";
import { markdown, selfAssessmentMarkdown } from "../generate.mjs";

test("headings with ids, lists, tables with header cells, keys and links", () => {
  const html = markdown(
    "# Hilfe\n\nText mit **fett** und `Strg+F`.\n\n- eins\n- zwei\n\n| Taste | Wirkung |\n|---|---|\n| `Entf` | löscht |\n\n[Barrierefreiheit](/barrierefreiheit/)"
  );
  assert.match(html, /<h1 id="hilfe">Hilfe<\/h1>/);
  assert.match(html, /<strong>fett<\/strong> und <kbd>Strg\+F<\/kbd>/);
  assert.match(html, /<ul><li>eins<\/li><li>zwei<\/li><\/ul>/);
  assert.match(html, /<th scope="col">Taste<\/th>/);
  assert.match(html, /<td><kbd>Entf<\/kbd><\/td><td>löscht<\/td>/);
  assert.match(html, /<a href="\/barrierefreiheit\/">Barrierefreiheit<\/a>/);
});

test("everything is escaped; only safe link targets become links", () => {
  const html = markdown('<script>alert(1)</script> [x](javascript:alert(1)) "q"');
  assert.ok(!html.includes("<script>"));
  assert.match(html, /&lt;script&gt;/);
  assert.ok(!html.includes("javascript:alert(1)\""));
  assert.ok(!html.includes('href="javascript'));
});

test("the generated statement and help are up to date", () => {
  execFileSync(process.execPath, [new URL("../generate.mjs", import.meta.url).pathname, "--check"]);
});

test("the self-assessment lists every criterion per target with its evidence (P105-S26)", () => {
  const catalogue = {
    standard: "Maßstab",
    targets: { a: "App A", pdf: "PDF" },
    criteria: [
      {
        id: "1.1.1",
        title: "Nicht-Text-Inhalt",
        level: "A",
        en301549: "9.1.1.1",
        en301549_documents: "10.1.1.1",
        targets: {
          a: { status: "erfüllt", evidence: "Alt-Texte | geprüft" },
          pdf: { status: "teilweise", note: "nur Figuren" },
        },
      },
    ],
    clauses: [{ id: "5.2", title: "Aktivierung", status: "offen" }],
  };
  const md = selfAssessmentMarkdown(catalogue);
  assert.match(md, /\| App A \| 1 \| 0 \| 0 \| 0 \|/);
  assert.match(md, /\| 1\.1\.1 Nicht-Text-Inhalt \| A \| ✓ erfüllt \| ◐ teilweise \|/);
  assert.match(md, /- \*\*App A\*\* – ✓ erfüllt: Alt-Texte \\\| geprüft/);
  assert.match(md, /EN 301 549 9\.1\.1\.1 \/ 10\.1\.1\.1/);
  assert.match(md, /- \*\*5\.2 Aktivierung\*\* – \? offen/);
});
