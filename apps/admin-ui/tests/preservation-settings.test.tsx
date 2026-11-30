import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  PreservationSettings,
  canRetry,
  draftFrom,
  toInput,
} from "@/components/PreservationSettings";
import { I18nProvider } from "@/i18n";

// P104-S2 (ADR 0279): the TR-ESOR connection and the submissions overview.

const mocks = vi.hoisted(() => ({
  getPreservationConfig: vi.fn(),
  updatePreservationConfig: vi.fn(),
  testPreservationConfig: vi.fn(),
  listPreservationRecords: vi.fn(),
  retryPreservationRecord: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  ...Object.fromEntries(
    Object.keys(mocks).map((name) => [
      name,
      (...a: unknown[]) => (mocks as Record<string, (...x: unknown[]) => unknown>)[name](...a),
    ])
  ),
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
      permissions: ["admin.preservation"],
      accessToken: "tok",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

const CONFIG = {
  enabled: false,
  endpoint_url: "https://tr-esor.example.de/s4",
  profile: null,
  client_id: "og-doc",
  timeout_seconds: 120,
  verify_tls: true,
  ca_cert_pem: null,
  client_cert_pem: "-----BEGIN CERTIFICATE-----\nX\n-----END CERTIFICATE-----",
  has_client_key: true,
  max_inline_bytes: 100 * 1024 * 1024,
  default_retention_years: 30,
  include_pdfa: true,
  evidence_check_days: 90,
  last_test_at: null,
  last_test_ok: null,
  last_test_message: null,
  updated_at: null,
  updated_by: null,
};

const RECORD = {
  id: "r1",
  document_id: "doc-1",
  version_number: 2,
  state: "failed" as const,
  aoid: null,
  middleware_version_id: null,
  package_sha256: null,
  package_bytes: null,
  file_sha256: null,
  with_pdfa: false,
  trigger: "on_registration",
  submitted_by: "u1",
  error_message: "ArchiveSubmission: Speicher voll",
  retryable: false,
  attempts: 8,
  submitted_at: null,
  next_retry_at: null,
  credentials_summary: null,
  last_evidence_at: null,
  last_verified_at: null,
  last_verify_ok: null,
  evidence_message: null,
  delete_requested_at: null,
  delete_reason: null,
  deleted_at: null,
  deletion_result: null,
  created_at: "2026-11-30T10:00:00Z",
  updated_at: "2026-11-30T10:05:00Z",
};

function renderPage() {
  return render(
    <I18nProvider>
      <PreservationSettings />
    </I18nProvider>
  );
}

describe("PreservationSettings", () => {
  beforeEach(() => {
    Object.values(mocks).forEach((m) => m.mockReset());
    mocks.getPreservationConfig.mockResolvedValue(CONFIG);
    mocks.listPreservationRecords.mockResolvedValue([RECORD]);
  });

  it("keeps the stored key unless a new one is typed or removal is ticked", () => {
    const draft = draftFrom(CONFIG);
    expect(draft.clientKeyPem).toBe("");
    expect(toInput(draft)).not.toHaveProperty("client_key_pem");
    expect(toInput(draft)).not.toHaveProperty("clear_client_key");
    expect(
      toInput({ ...draft, clientKeyPem: "-----BEGIN PRIVATE KEY-----" }).client_key_pem
    ).toContain("PRIVATE");
    expect(toInput({ ...draft, clearClientKey: true }).clear_client_key).toBe(true);
    expect(toInput({ ...draft, maxInlineMb: "50" }).max_inline_bytes).toBe(50 * 1024 * 1024);
    expect(toInput({ ...draft, evidenceCheckDays: "30" }).evidence_check_days).toBe(30);
  });

  it("offers a retry for failures and open deletions only", () => {
    expect(canRetry(RECORD)).toBe(true);
    expect(canRetry({ ...RECORD, state: "submitted" })).toBe(false);
    expect(
      canRetry({ ...RECORD, state: "submitted", delete_requested_at: "2026-11-30T11:00:00Z" })
    ).toBe(true);
    expect(
      canRetry({
        ...RECORD,
        state: "deleted",
        delete_requested_at: "2026-11-30T11:00:00Z",
        deleted_at: "2026-11-30T11:01:00Z",
      })
    ).toBe(false);
  });

  it("saves the connection without sending the stored key back", async () => {
    mocks.updatePreservationConfig.mockResolvedValue({ ...CONFIG, enabled: true });
    renderPage();
    fireEvent.click(await screen.findByLabelText("Übergabe eingeschaltet"));
    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(mocks.updatePreservationConfig).toHaveBeenCalled());
    const [, input] = mocks.updatePreservationConfig.mock.calls[0];
    expect(input.enabled).toBe(true);
    expect(input).not.toHaveProperty("client_key_pem");
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
  });

  it("shows the connection test with the offered profiles", async () => {
    mocks.testPreservationConfig.mockResolvedValue({
      ok: true,
      message: "Verbunden - 1 Profil(e)",
      profiles: [
        {
          identifier: "urn:profile:min",
          operations: [],
          preservation_goals: [],
          evidence_formats: [],
        },
      ],
    });
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Verbindung testen" }));
    expect(await screen.findByText(/Verbunden - 1 Profil/)).toBeInTheDocument();
    expect(screen.getByText("urn:profile:min")).toBeInTheDocument();
  });

  it("lists submissions, filters by state and retries a failed one", async () => {
    mocks.retryPreservationRecord.mockResolvedValue({ ...RECORD, state: "submitted" });
    renderPage();
    expect(await screen.findByText("ArchiveSubmission: Speicher voll")).toBeInTheDocument();
    expect(screen.getByText("Registrierung")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Zustand"), { target: { value: "failed" } });
    await waitFor(() =>
      expect(mocks.listPreservationRecords).toHaveBeenLastCalledWith("tok", { state: "failed" })
    );

    fireEvent.click(screen.getByRole("button", { name: "Erneut versuchen" }));
    await waitFor(() => expect(mocks.retryPreservationRecord).toHaveBeenCalledWith("tok", "r1"));
  });
});
