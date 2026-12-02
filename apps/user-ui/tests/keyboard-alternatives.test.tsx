import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { describe, expect, it, vi } from "vitest";
import { AreaForm } from "@/components/AreaForm";
import { findPhrase } from "@/components/AnnotationView";
import { dockviewMessages } from "@/components/DockableDocumentArea";
import { MoveFolderModal } from "@/components/MoveFolderModal";
import { I18nProvider, useI18n } from "@/i18n";

// P105-S20 (ADR 0286 Decision 3): the ways that don't need a pointer or a
// drag, and dockview speaking German.

const AXE_OPTIONS = { rules: { "color-contrast": { enabled: false } } };

const listChildFoldersMock = vi.fn();
vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, listChildFolders: (...args: unknown[]) => listChildFoldersMock(...args) };
});

function wrap(node: React.ReactNode) {
  return render(<I18nProvider>{node}</I18nProvider>);
}

describe("AreaForm", () => {
  it("places an area from percentages, with a preview and a tied error", async () => {
    const onSubmit = vi.fn();
    const onPreview = vi.fn();
    const { container } = wrap(
      <AreaForm
        mode="area"
        submitLabel="Bereich anlegen"
        onSubmit={onSubmit}
        onPreview={onPreview}
      />
    );
    fireEvent.click(screen.getByRole("button", { name: "Bereich anlegen" }));
    const error = await screen.findByRole("alert");
    expect(screen.getByLabelText("Links (%)")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText("Links (%)")).toHaveAttribute("aria-describedby", error.id);
    expect(onSubmit).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("Links (%)"), { target: { value: "10" } });
    fireEvent.change(screen.getByLabelText("Oben (%)"), { target: { value: "20,5" } });
    fireEvent.change(screen.getByLabelText("Breite (%)"), { target: { value: "30" } });
    fireEvent.change(screen.getByLabelText("Höhe (%)"), { target: { value: "5" } });
    await waitFor(() =>
      expect(onPreview).toHaveBeenLastCalledWith({ x: 10, y: 20.5, w: 30, h: 5 })
    );
    expect(await axe(container, AXE_OPTIONS)).toHaveNoViolations();
    fireEvent.click(screen.getByRole("button", { name: "Bereich anlegen" }));
    expect(onSubmit).toHaveBeenCalledWith({ x: 10, y: 20.5, w: 30, h: 5 });
  });

  it("refuses an area that leaves the page; a point needs only its position", () => {
    const onSubmit = vi.fn();
    wrap(<AreaForm mode="point" submitLabel="Notiz anlegen" onSubmit={onSubmit} />);
    expect(screen.queryByLabelText("Breite (%)")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Links (%)"), { target: { value: "99" } });
    fireEvent.change(screen.getByLabelText("Oben (%)"), { target: { value: "50" } });
    fireEvent.click(screen.getByRole("button", { name: "Notiz anlegen" }));
    expect(onSubmit).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Links (%)"), { target: { value: "40" } });
    fireEvent.click(screen.getByRole("button", { name: "Notiz anlegen" }));
    expect(onSubmit).toHaveBeenCalledWith({ x: 40, y: 50, w: 2, h: 2 });
  });
});

describe("findPhrase", () => {
  const word = (text: string) => ({ text, left: 0, top: 0, width: 1, height: 1, confidence: 1 });
  const page = {
    page_number: 1,
    width: 100,
    height: 100,
    words: ["Sehr", "geehrte", "Frau", "Müller,", "der", "Bescheid", "vom", "3.", "Mai"].map(word),
  };

  it("finds the words of a typed phrase, ignoring case and punctuation", () => {
    expect(findPhrase(page as never, "frau müller")).toEqual([2, 3]);
    expect(findPhrase(page as never, "Bescheid vom 3 Mai")).toEqual([5, 8]);
    expect(findPhrase(page as never, "Herr Meier")).toBeNull();
    expect(findPhrase(page as never, "   ")).toBeNull();
  });
});

describe("MoveFolderModal", () => {
  it("chooses a target by walking the tree, never the folder itself", async () => {
    listChildFoldersMock.mockImplementation((_token: string, parent: string) =>
      Promise.resolve(
        parent === "root"
          ? [
              { id: "f1", name: "Bauamt" },
              { id: "self", name: "Akten 2019" },
            ]
          : [{ id: "f2", name: "Anträge" }]
      )
    );
    const onMove = vi.fn().mockResolvedValue(true);
    const onClose = vi.fn();
    wrap(
      <MoveFolderModal
        token="t"
        folder={{ id: "self", name: "Akten 2019", parent_id: null }}
        onMove={onMove}
        onClose={onClose}
      />
    );
    expect(screen.getByRole("dialog", { name: "„Akten 2019“ verschieben" })).toBeInTheDocument();
    // In its own parent the move is offered but disabled.
    expect(screen.getByRole("button", { name: "Nach „Ablage“ verschieben" })).toBeDisabled();
    await screen.findByRole("button", { name: /Bauamt/ });
    expect(screen.queryByRole("button", { name: /Akten 2019$/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Bauamt/ }));
    await screen.findByRole("button", { name: /Anträge/ });
    fireEvent.click(screen.getByRole("button", { name: "Nach „Bauamt“ verschieben" }));
    await waitFor(() => expect(onMove).toHaveBeenCalledWith("self", "f1"));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });
});

describe("dockview's announcements", () => {
  it("are German", () => {
    let messages: ReturnType<typeof dockviewMessages> | null = null;
    function Probe() {
      const { t } = useI18n();
      messages = dockviewMessages(t);
      return null;
    }
    wrap(<Probe />);
    expect(messages!.panelOpened("Metadaten")).toBe("Metadaten geöffnet");
    expect(messages!.panelClosed("Vorschau")).toBe("Vorschau geschlossen");
    expect(messages!.moveCommitted("Explorer", "Vorschau", "left")).toBe(
      "Explorer links von Vorschau geteilt."
    );
    expect(messages!.movePickEdge("center", "Vorschau")).toBe(
      "Als Reiter in Vorschau. Pfeiltasten ändern, Eingabe bestätigt, Escape geht zurück."
    );
  });
});
