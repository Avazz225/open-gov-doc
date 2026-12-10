import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SearchIndexRebuild } from "@/components/SearchIndexRebuild";
import { I18nProvider } from "@/i18n";

// P107-S1 (ADR 0291): the search index's full reindex - start it, see runs.
const listMock = vi.fn();
const startMock = vi.fn();

vi.mock("@/lib/api", () => ({
  listReindexRuns: (...a: unknown[]) => listMock(...a),
  startReindex: (...a: unknown[]) => startMock(...a),
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, message: string) {
      super(message);
      this.status = status;
    }
  },
}));

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return {
    ...actual,
    useAuth: () => ({
      user: { sub: "u1", username: "admin", email: null, realm_roles: [] },
      permissions: ["admin.monitoring"],
      accessToken: "token-1",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

const DONE = {
  id: "r1",
  state: "completed",
  phase: "references",
  started_by: "ops-admin",
  created_at: "2026-12-10T08:00:00Z",
  started_at: "2026-12-10T08:00:01Z",
  finished_at: "2026-12-10T08:03:00Z",
  documents_done: 1234,
  documents_failed: 2,
  renditions_requested: 7,
  references_done: 40,
  error: null,
};

function renderSection() {
  return render(
    <I18nProvider>
      <SearchIndexRebuild />
    </I18nProvider>
  );
}

describe("SearchIndexRebuild", () => {
  beforeEach(() => {
    listMock.mockReset();
    startMock.mockReset();
  });

  it("shows the latest runs with counts, failures and requested renditions", async () => {
    listMock.mockResolvedValue([DONE]);
    const { container } = renderSection();
    expect(await screen.findByText("Fertig")).toBeInTheDocument();
    expect(screen.getByText(/1\.234 Dokumente, 40 Verweise/)).toBeInTheDocument();
    expect(screen.getByText("2 Dokumente fehlgeschlagen")).toBeInTheDocument();
    expect(screen.getByText("Suchtext für 7 Klartext-Versionen angefordert")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("starts a rebuild and disables the button while one runs", async () => {
    listMock.mockResolvedValueOnce([DONE]);
    listMock.mockResolvedValue([{ ...DONE, id: "r2", state: "running", phase: "documents" }]);
    startMock.mockResolvedValue({ ...DONE, id: "r2", state: "queued" });
    renderSection();
    fireEvent.click(await screen.findByRole("button", { name: "Suchindex neu aufbauen" }));
    await waitFor(() => expect(startMock).toHaveBeenCalledWith("token-1"));
    expect(await screen.findByRole("button", { name: "Neuaufbau läuft …" })).toBeDisabled();
  });
});
