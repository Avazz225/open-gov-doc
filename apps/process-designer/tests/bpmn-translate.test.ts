import { describe, expect, it } from "vitest";
import { translateModule, translateTemplate } from "@/lib/bpmn-translate";

// P105-S23 (WCAG 3.1.2): bpmn-js and its properties panel speak German.
describe("bpmn translate", () => {
  it("translates known texts, keeps unknown ones and fills replacements", () => {
    expect(translateTemplate("Append task")).toBe("Aufgabe anhängen");
    expect(translateTemplate("General")).toBe("Allgemein");
    expect(translateTemplate("Some rare field")).toBe("Some rare field");
    expect(translateTemplate("Delete {name}", { name: "X" })).toBe("Delete X");
    expect(translateTemplate("Append task", {}, "en")).toBe("Append task");
  });

  it("is a bpmn-js module providing the translate service", () => {
    const [kind, fn] = translateModule("de").translate as [string, (t: string) => string];
    expect(kind).toBe("value");
    expect(fn("Create start event")).toBe("Startereignis anlegen");
  });
});
