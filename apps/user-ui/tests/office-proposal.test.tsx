import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OfficeProposalPanel } from "@/components/OfficeProposalPanel";
import { I18nProvider } from "@/i18n";
import type { DocumentSummary } from "@/lib/api";

// Office properties file → DMS (P108-S7b, ADR 0292 Decision 4).

const api = vi.hoisted(() => ({
  getOfficeProposal: vi.fn(),
  applyOfficeProposal: vi.fn(),
  rejectOfficeProposal: vi.fn(),
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, ...api };
});

const DOC = {
  id: "d1",
  title: "Bescheid",
  current_version_number: 2,
  attributes: { Gemarkung: "001", Eilig: true },
} as unknown as DocumentSummary;

const PROPOSAL = {
  id: "p1",
  document_id: "d1",
  version_number: 2,
  state: "open",
  created_by: "alice",
  created_at: "2026-12-10T10:00:00Z",
  changes: [
    {
      attribute: "Gemarkung",
      current: "001",
      proposed: "002",
      current_text: "Altstadt",
      proposed_text: "Neustadt",
    },
    {
      attribute: "Eilig",
      current: true,
      proposed: false,
      current_text: "Ja",
      proposed_text: "Nein",
    },
  ],
};

function renderPanel(onApplied = vi.fn()) {
  return render(
    <I18nProvider>
      <OfficeProposalPanel token="token-1" document={DOC} onApplied={onApplied} />
    </I18nProvider>
  );
}

describe("OfficeProposalPanel", () => {
  beforeEach(() => {
    Object.values(api).forEach((fn) => fn.mockReset());
  });

  it("shows nothing without an open proposal", async () => {
    api.getOfficeProposal.mockResolvedValue(null);
    const { container } = renderPanel();
    await waitFor(() => expect(api.getOfficeProposal).toHaveBeenCalledWith("token-1", "d1"));
    expect(container).toBeEmptyDOMElement();
  });

  it("takes only the selected changes", async () => {
    api.getOfficeProposal.mockResolvedValue(PROPOSAL);
    const updated = { ...DOC, attributes: { Gemarkung: "002", Eilig: true } };
    api.applyOfficeProposal.mockResolvedValue(updated);
    const onApplied = vi.fn();
    const { container } = renderPanel(onApplied);
    expect(await screen.findByText(/Altstadt → Neustadt/)).toBeInTheDocument();
    expect(screen.getByText(/Version 2 enthält/)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    // Both are selected; the person leaves "Eilig" out.
    fireEvent.click(screen.getByRole("checkbox", { name: /Eilig/ }));
    fireEvent.click(screen.getByRole("button", { name: "Ausgewählte übernehmen" }));
    await waitFor(() =>
      expect(api.applyOfficeProposal).toHaveBeenCalledWith("token-1", "d1", "p1", ["Gemarkung"])
    );
    expect(onApplied).toHaveBeenCalledWith(updated);
    expect(screen.queryByText(/Altstadt → Neustadt/)).not.toBeInTheDocument();
  });

  it("discards the proposal and shows a refusal", async () => {
    const { ApiError } = await import("@/lib/api");
    api.getOfficeProposal.mockResolvedValue(PROPOSAL);
    api.applyOfficeProposal.mockRejectedValue(new ApiError(400, "Gemarkung ist ungültig"));
    api.rejectOfficeProposal.mockResolvedValue(undefined);
    renderPanel();
    await screen.findByText(/Altstadt → Neustadt/);
    fireEvent.click(screen.getByRole("button", { name: "Ausgewählte übernehmen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Gemarkung ist ungültig");
    fireEvent.click(screen.getByRole("button", { name: "Verwerfen" }));
    await waitFor(() =>
      expect(api.rejectOfficeProposal).toHaveBeenCalledWith("token-1", "d1", "p1")
    );
    await waitFor(() => expect(screen.queryByText(/Altstadt → Neustadt/)).not.toBeInTheDocument());
  });
});
