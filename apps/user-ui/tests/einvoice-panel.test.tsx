import { render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { describe, expect, it, vi } from "vitest";
import { EinvoicePanel } from "@/components/EinvoicePanel";
import { I18nProvider } from "@/i18n";
import type { DocumentSummary } from "@/lib/api";

const getVersionEinvoiceMock = vi.fn();

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    getVersionEinvoice: (...args: unknown[]) => getVersionEinvoiceMock(...args),
  };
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

const DOCUMENT: DocumentSummary = {
  id: "doc-1",
  title: "Rechnung Grünwerk",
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
};

const PARTY = {
  trading_name: null,
  vat_id: null,
  street: null,
  country: "DE",
  email: null,
};

const INFO = {
  document_id: "doc-1",
  version_number: 2,
  format_name: "XRechnung 3.0 (UBL)",
  kind: "Rechnung",
  number: "RE-2026-0815",
  invoice: {
    syntax: "UBL",
    carrier: "xml",
    number: "RE-2026-0815",
    issue_date: "2026-11-20",
    due_date: "2026-12-20",
    currency: "EUR",
    buyer_reference: "05315000-BAU-42",
    order_reference: null,
    payment_reference: "RE-2026-0815",
    iban: "DE02120300000000202051",
    bic: null,
    seller: {
      ...PARTY,
      name: "Grünwerk GmbH",
      vat_id: "DE811223344",
      postcode: "34117",
      city: "Kassel",
    },
    buyer: { ...PARTY, name: "Stadt Musterstadt", postcode: "12345", city: "Musterstadt" },
    lines: [{ name: "Heckenschnitt", quantity: "12.5", line_total: "812.50" }],
    totals: { net: "1205.00", tax: "228.95", gross: "1433.95", payable: "1433.95" },
    attachments: [{ description: "Leistungsnachweis", filename: "nachweis.pdf" }],
  },
};

const AXE_OPTIONS = { rules: { "color-contrast": { enabled: false } } };

function renderPanel() {
  return render(
    <I18nProvider>
      <EinvoicePanel document={DOCUMENT} />
    </I18nProvider>
  );
}

describe("EinvoicePanel (P103-S2)", () => {
  it("shows the invoice of the current version", async () => {
    getVersionEinvoiceMock.mockResolvedValue(INFO);
    const { container } = renderPanel();
    expect(await screen.findByText("Rechnung · XRechnung 3.0 (UBL)")).toBeInTheDocument();
    expect(getVersionEinvoiceMock).toHaveBeenCalledWith("token-123", "doc-1", 2);
    expect(screen.getByText("Grünwerk GmbH, 34117 Kassel")).toBeInTheDocument();
    expect(screen.getByText("05315000-BAU-42")).toBeInTheDocument();
    expect(screen.getByText("20.11.2026")).toBeInTheDocument();
    expect(screen.getAllByText(/1\.433,95\s€/)).toHaveLength(2); // gross and amount due
    expect(screen.getByText("Leistungsnachweis")).toBeInTheDocument();
    expect(screen.getByText(/Rechtlich maßgeblich/)).toBeInTheDocument();
    expect(screen.queryByText("Bestellnummer")).not.toBeInTheDocument(); // empty facts are left out
    expect(await axe(container, AXE_OPTIONS)).toHaveNoViolations();
  });

  it("shows nothing for a document that isn't an e-invoice", async () => {
    getVersionEinvoiceMock.mockResolvedValue(null);
    const { container } = renderPanel();
    await waitFor(() => expect(getVersionEinvoiceMock).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
