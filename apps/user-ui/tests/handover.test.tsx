import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { HandoverHistory } from "@/components/HandoverHistory";
import { HandoverModal } from "@/components/HandoverModal";
import { I18nProvider } from "@/i18n";

// „An Fachverfahren übergeben“ (P105-S35, ADR 0287 Decision 6).

const mocks = vi.hoisted(() => ({
  targets: vi.fn(),
  request: vi.fn(),
  get: vi.fn(),
  list: vi.fn(),
  retry: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  listHandoverTargets: (...a: unknown[]) => mocks.targets(...a),
  requestHandover: (...a: unknown[]) => mocks.request(...a),
  getHandover: (...a: unknown[]) => mocks.get(...a),
  listHandovers: (...a: unknown[]) => mocks.list(...a),
  retryHandover: (...a: unknown[]) => mocks.retry(...a),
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
      user: { sub: "u1", username: "anna", email: null, realm_roles: [] },
      accessToken: "token-1",
      permissions: ["integration.handover"],
    }),
  };
});

const TARGET = {
  id: "hot_1",
  name: "Bauamt-Software",
  description: "Eingang Bauaufsicht",
  transport: "http",
};

const transfer = (overrides = {}) => ({
  id: "hov_1",
  target_id: "hot_1",
  target_name: "Bauamt-Software",
  transport: "http",
  requested_by: "u1",
  context_kind: "case",
  context_id: "case-1",
  context_name: "Baugenehmigung",
  include_original: true,
  include_pdf: false,
  include_metadata: true,
  responsibility_note: null,
  status: "pending",
  attempts: 0,
  skipped_count: 1,
  manifest: null,
  error: null,
  response_status: null,
  acknowledgement: null,
  created_at: "2026-12-03T09:00:00Z",
  finished_at: null,
  documents: [{ document_id: "d-1", title: "Antrag" }],
  ...overrides,
});

function renderModal(kind: "document" | "folder" | "case" = "case") {
  return render(
    <I18nProvider>
      <HandoverModal context={{ kind, id: "case-1", name: "Baugenehmigung" }} onClose={vi.fn()} />
    </I18nProvider>
  );
}

beforeEach(() => {
  Object.values(mocks).forEach((m) => m.mockReset());
  mocks.targets.mockResolvedValue([TARGET]);
});

describe("HandoverModal", () => {
  it("offers the target, validates and follows the transfer to its end", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mocks.request.mockResolvedValue(transfer());
    mocks.get.mockResolvedValue(transfer({ status: "acknowledged", acknowledgement: "FV-77" }));
    const { container } = renderModal();
    const select = await screen.findByLabelText("Übergabeziel");
    expect((select as HTMLSelectElement).value).toBe("hot_1"); // the only one, chosen
    expect(screen.getByText("Eingang Bauaufsicht")).toBeInTheDocument();
    expect(
      await axe(container, { rules: { "color-contrast": { enabled: false } } })
    ).toHaveNoViolations();

    fireEvent.click(screen.getByLabelText("Zuständigkeitswechsel vermerken"));
    fireEvent.click(screen.getByRole("button", { name: "Übergeben" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Zuständigkeitswechsel");
    fireEvent.change(screen.getByLabelText("Vermerk zum Zuständigkeitswechsel"), {
      target: { value: "Ab heute Bauamt Nord" },
    });
    fireEvent.click(screen.getByLabelText("PDF-Fassung"));
    fireEvent.click(screen.getByRole("button", { name: "Übergeben" }));

    await waitFor(() =>
      expect(mocks.request).toHaveBeenCalledWith("token-1", {
        target_id: "hot_1",
        kind: "case",
        id: "case-1",
        include_original: true,
        include_pdf: true,
        include_metadata: true,
        responsibility_note: "Ab heute Bauamt Nord",
      })
    );
    expect(await screen.findByText(/läuft/)).toBeInTheDocument();
    expect(screen.getByText(/1 Dokument\(e\) ausgelassen/)).toBeInTheDocument();
    await act(async () => {
      vi.advanceTimersByTime(1100);
    });
    expect(await screen.findByText(/übergeben und bestätigt/)).toBeInTheDocument();
    expect(screen.getByText(/FV-77/)).toBeInTheDocument();
    vi.useRealTimers();
  });

  it("says so when no target is available, and offers no note for a document", async () => {
    mocks.targets.mockResolvedValueOnce([]);
    renderModal();
    expect(await screen.findByText(/kein Übergabeziel/)).toBeInTheDocument();

    renderModal("document");
    await screen.findAllByLabelText("Übergabeziel");
    expect(screen.queryByLabelText("Zuständigkeitswechsel vermerken")).not.toBeInTheDocument();
  });
});

describe("HandoverHistory", () => {
  it("lists hand-overs with the note and retries the own failed one", async () => {
    mocks.list.mockResolvedValue([
      transfer({ status: "failed", responsibility_note: "Bauamt Nord" }),
      transfer({ id: "hov_2", status: "sent", requested_by: "someone-else" }),
    ]);
    mocks.retry.mockResolvedValue(transfer());
    render(
      <I18nProvider>
        <HandoverHistory caseId="case-1" />
      </I18nProvider>
    );
    expect(
      await screen.findByRole("heading", { name: "Übergaben an Fachverfahren" })
    ).toBeInTheDocument();
    expect(screen.getByText("Zuständigkeitswechsel: Bauamt Nord")).toBeInTheDocument();
    const retries = screen.getAllByRole("button", { name: "Erneut übergeben" });
    expect(retries).toHaveLength(1);
    fireEvent.click(retries[0]);
    await waitFor(() => expect(mocks.retry).toHaveBeenCalledWith("token-1", "hov_1"));
    expect(mocks.list).toHaveBeenCalledWith("token-1", {
      document_id: undefined,
      case_id: "case-1",
    });
  });

  it("shows nothing without hand-overs", async () => {
    mocks.list.mockResolvedValue([]);
    const { container } = render(
      <I18nProvider>
        <HandoverHistory documentId="d-1" />
      </I18nProvider>
    );
    await waitFor(() => expect(mocks.list).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
