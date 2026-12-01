import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ProvenancePanel } from "@/components/ProvenancePanel";
import { I18nProvider } from "@/i18n";
import type { DocumentSummary } from "@/lib/api";

// „Herkunft" (P105-S6, ADR 0283): shown only for imported documents, with the
// legacy system's values and its versions.
const listDocumentVersionsMock = vi.fn();
vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, listDocumentVersions: (...args: unknown[]) => listDocumentVersionsMock(...args) };
});

vi.mock("@/lib/auth-context", async () => {
  const actual = await vi.importActual<typeof import("@/lib/auth-context")>("@/lib/auth-context");
  return {
    ...actual,
    useAuth: () => ({
      user: { sub: "u1", username: "alice", email: null, realm_roles: [] },
      permissions: [],
      accessToken: "token-123",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

const BASE: DocumentSummary = {
  id: "doc-1",
  title: "Bescheid",
  folder_id: null,
  object_type_id: null,
  attributes: {},
  current_version_number: 2,
  deleted_at: null,
  deleted_by: null,
  created_by: "importer",
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
  retention_until: null,
  full_deletion: false,
  pending_deletion_reason: null,
  registered_at: "2026-12-01T10:00:00Z",
  classification_level: null,
  derivation_type: null,
};

function version(number: number, provenance: Record<string, string> | null) {
  return {
    version_number: number,
    filename: "b.pdf",
    content_type: "application/pdf",
    size_bytes: 1,
    checksum_sha256: "x",
    is_conflict: false,
    based_on_version_number: null,
    comment: null,
    created_by: "importer",
    created_at: "2026-12-01T10:00:00Z",
    classification_level: null,
    provenance,
  };
}

describe("ProvenancePanel", () => {
  beforeEach(() => listDocumentVersionsMock.mockReset());

  it("stays away from documents that weren't imported", () => {
    const { container } = render(
      <I18nProvider>
        <ProvenancePanel document={BASE} />
      </I18nProvider>
    );
    expect(container.textContent).toBe("");
    expect(listDocumentVersionsMock).not.toHaveBeenCalled();
  });

  it("shows the legacy system's values and its versions", async () => {
    listDocumentVersionsMock.mockResolvedValue([
      version(2, { created_by: "k.koch", created_at: "2019-05-10T11:00:00", comment: "Korrektur" }),
      version(1, { created_by: "m.muster", created_at: "2019-03-04T09:15:00" }),
    ]);
    const { container } = render(
      <I18nProvider>
        <ProvenancePanel
          document={{
            ...BASE,
            provenance: {
              system: "Altes DMS (xdomea)",
              source_id: "9cd90d8d",
              path: "Bauvorhaben/Bescheid",
              created_by: "m.muster",
              created_at: "2019-03-04T09:15:00",
              run_id: "run-1",
              test: true,
              extra: { xdomea: { version: "3.1.0", package: "abgabe-03", kennzeichen: "63-03/2013-2" } },
            },
          }}
        />
      </I18nProvider>
    );
    expect(screen.getByRole("heading", { name: /Herkunft/ })).toBeTruthy();
    expect(screen.getByText("Testimport")).toBeTruthy();
    expect(screen.getByText("Altes DMS (xdomea)")).toBeTruthy();
    expect(screen.getByText("3.1.0, Paket abgabe-03")).toBeTruthy();
    expect(screen.getByText("63-03/2013-2")).toBeTruthy();
    expect(screen.getByText("m.muster")).toBeTruthy();
    const summary = await screen.findByText("Versionen im Altsystem (2)");
    fireEvent.click(summary);
    await waitFor(() => expect(screen.getByText(/Version 2: .*k\.koch/)).toBeTruthy());
    expect(screen.getByText(/Korrektur/)).toBeTruthy();
    expect(await axe(container)).toHaveNoViolations();
  });
});
