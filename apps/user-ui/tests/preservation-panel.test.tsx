import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { PreservationPanel } from "@/components/PreservationPanel";
import { I18nProvider } from "@/i18n";
import type { DocumentSummary, PreservationRecord } from "@/lib/api";

// P104-S3 (ADR 0279): the TR-ESOR panel in the metadata pane.

const mocks = vi.hoisted(() => ({
  listDocumentPreservation: vi.fn(),
  downloadPreservationEvidence: vi.fn(),
  checkPreservationNow: vi.fn(),
  submitForPreservation: vi.fn(),
  permissions: [] as string[],
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    listDocumentPreservation: (...a: unknown[]) => mocks.listDocumentPreservation(...a),
    downloadPreservationEvidence: (...a: unknown[]) => mocks.downloadPreservationEvidence(...a),
    checkPreservationNow: (...a: unknown[]) => mocks.checkPreservationNow(...a),
    submitForPreservation: (...a: unknown[]) => mocks.submitForPreservation(...a),
  };
});

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return {
    ...actual,
    useAuth: () => ({
      user: { sub: "u1", username: "alice", email: null, realm_roles: [] },
      permissions: mocks.permissions,
      accessToken: "token-123",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

const DOCUMENT = {
  id: "doc-1",
  title: "Bescheid",
  folder_id: null,
  object_type_id: null,
  attributes: {},
  current_version_number: 2,
  deleted_at: null,
  deleted_by: null,
  created_by: "alice",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  retention_until: null,
  full_deletion: false,
  pending_deletion_reason: null,
  registered_at: "2026-01-01T00:00:00Z",
  classification_level: null,
  derivation_type: null,
} as DocumentSummary;

const RECORD: PreservationRecord = {
  id: "r1",
  document_id: "doc-1",
  version_number: 1,
  state: "preserved",
  aoid: "AOID-1",
  middleware_version_id: "V1",
  file_sha256: "ab",
  with_pdfa: true,
  trigger: "on_registration",
  error_message: null,
  submitted_at: "2026-11-30T10:00:00Z",
  last_evidence_at: "2026-11-30T10:01:00Z",
  last_verified_at: "2026-11-30T10:01:00Z",
  last_verify_ok: true,
  evidence_message: "Beweisnachweis gültig, Fassung unverändert",
  credentials_summary: null,
};

function renderPanel() {
  return render(
    <I18nProvider>
      <PreservationPanel document={DOCUMENT} />
    </I18nProvider>
  );
}

describe("PreservationPanel", () => {
  beforeEach(() => {
    Object.values(mocks).forEach((m) => typeof m === "function" && m.mockReset());
    mocks.permissions = [];
  });

  it("stays away without records for a reader who can't submit", async () => {
    mocks.listDocumentPreservation.mockResolvedValue([]);
    const { container } = renderPanel();
    await waitFor(() => expect(mocks.listDocumentPreservation).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("shows since when, the archive object and the check, and downloads the evidence", async () => {
    mocks.listDocumentPreservation.mockResolvedValue([RECORD]);
    mocks.downloadPreservationEvidence.mockResolvedValue(new Blob(["ers"]));
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    const { container } = renderPanel();
    expect(await screen.findByText(/beweiswerterhaltend archiviert seit/)).toBeInTheDocument();
    expect(screen.getByText("AOID-1")).toBeInTheDocument();
    expect(screen.getByText(/gültig, Fassung unverändert/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Jetzt prüfen" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Beweisnachweis herunterladen" }));
    await waitFor(() =>
      expect(mocks.downloadPreservationEvidence).toHaveBeenCalledWith("token-123", "r1")
    );
    expect(await axe(container)).toHaveNoViolations();
  });

  it("names a failed check", async () => {
    mocks.listDocumentPreservation.mockResolvedValue([
      {
        ...RECORD,
        state: "submitted",
        last_verify_ok: false,
        evidence_message: "Prüfsumme weicht ab",
      },
    ]);
    renderPanel();
    expect(await screen.findByText(/nicht bestanden: Prüfsumme weicht ab/)).toBeInTheDocument();
  });

  it("lets a submitter check now and hand over the current version", async () => {
    mocks.permissions = ["preservation.submit"];
    mocks.listDocumentPreservation.mockResolvedValue([RECORD]);
    mocks.checkPreservationNow.mockResolvedValue(RECORD);
    mocks.submitForPreservation.mockResolvedValue({ ...RECORD, version_number: 2 });
    renderPanel();
    fireEvent.click(await screen.findByRole("button", { name: "Jetzt prüfen" }));
    await waitFor(() => expect(mocks.checkPreservationNow).toHaveBeenCalledWith("token-123", "r1"));
    fireEvent.click(
      screen.getByRole("button", { name: "Version 2 beweiswerterhaltend archivieren" })
    );
    await waitFor(() =>
      expect(mocks.submitForPreservation).toHaveBeenCalledWith("token-123", "doc-1")
    );
  });
});
