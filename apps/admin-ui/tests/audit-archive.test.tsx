import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuditArchive } from "@/components/AuditArchive";
import { AuditCoverageNotice } from "@/components/AuditCoverageNotice";
import { I18nProvider } from "@/i18n";

// P101-S3b (ADR 0274): the audit archive page and the coverage notice.

const mocks = vi.hoisted(() => ({
  getAuditArchive: vi.fn(),
  listAuditRestores: vi.fn(),
  getAuditRetention: vi.fn(),
  startAuditVerifyRun: vi.fn(),
  getAuditVerifyRun: vi.fn(),
  runAuditArchive: vi.fn(),
  requestAuditRestore: vi.fn(),
  endAuditRestore: vi.fn(),
  putAuditRetention: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  getAuditArchive: (...a: unknown[]) => mocks.getAuditArchive(...a),
  listAuditRestores: (...a: unknown[]) => mocks.listAuditRestores(...a),
  getAuditRetention: (...a: unknown[]) => mocks.getAuditRetention(...a),
  startAuditVerifyRun: (...a: unknown[]) => mocks.startAuditVerifyRun(...a),
  getAuditVerifyRun: (...a: unknown[]) => mocks.getAuditVerifyRun(...a),
  runAuditArchive: (...a: unknown[]) => mocks.runAuditArchive(...a),
  requestAuditRestore: (...a: unknown[]) => mocks.requestAuditRestore(...a),
  endAuditRestore: (...a: unknown[]) => mocks.endAuditRestore(...a),
  putAuditRetention: (...a: unknown[]) => mocks.putAuditRetention(...a),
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
      permissions: ["audit.read", "audit.archive", "audit.retention"],
      accessToken: "tok",
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    }),
  };
});

const STATUS = {
  enabled: true,
  live_months: 6,
  live_window_days: null,
  boundary: "2026-05-01T00:00:00+00:00",
  live_rows: 1710856,
  oldest_live: "2026-09-24T00:00:00+00:00",
  verification: {
    last_run_at: "2026-11-29T10:00:00+00:00",
    ok: true,
    checkpoint_id: 99,
    broken_at_id: null,
    error: null,
  },
  segments: [
    {
      number: 1,
      month: "2026-09",
      first_id: 1,
      last_id: 63263,
      count: 63263,
      pinned: 12087,
      file_size: 6607240,
      status: "offloaded",
      manifest_sha256: "ab",
      timestamp: "2026-11-28T15:42:18+00:00",
      offloaded_at: "2026-11-28T15:43:00+00:00",
      version: 2,
      redacted: 40,
    },
  ],
};

const RETENTION = {
  classes: [
    { name: "permanent", days: null, default_days: null, floor_days: null },
    { name: "standard", days: 3650, default_days: 3650, floor_days: 2190 },
    { name: "operational", days: 730, default_days: 730, floor_days: 183 },
  ],
  default_rules: [],
  rules: [],
  pinned_types: ["document.exported"],
  updated_by: null,
  updated_at: null,
};

function renderPage() {
  return render(
    <I18nProvider>
      <AuditArchive />
    </I18nProvider>
  );
}

describe("AuditArchive", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem("dms-admin-lang", "de");
    mocks.getAuditArchive.mockResolvedValue(STATUS);
    mocks.listAuditRestores.mockResolvedValue([]);
    mocks.getAuditRetention.mockResolvedValue(RETENTION);
  });

  it("shows the chain, the segments, and checks everything", async () => {
    mocks.startAuditVerifyRun.mockResolvedValue({
      id: "v1",
      scope: "all",
      status: "done",
      actor: "u1",
      started_at: "",
      finished_at: "",
      result: {
        ok: false,
        segments: 1,
        archived_events: 63263,
        live_events: 5,
        problems: [{ segment: 1, error: "Segmentdatei verändert" }],
      },
    });
    renderPage();
    await screen.findByText(/Hash-Kette intakt/);
    const table = document.getElementById("audit-segments")!;
    expect(within(table).getAllByRole("row")[1]).toHaveTextContent("2026-09 (#1)");
    expect(within(table).getAllByRole("row")[1]).toHaveTextContent(/12[.,]?087/);
    fireEvent.click(screen.getByRole("button", { name: "Alles prüfen (Archiv und live)" }));
    await screen.findByText("Nicht intakt:");
    expect(screen.getByText("Segment 1: Segmentdatei verändert")).toBeInTheDocument();
    expect(mocks.startAuditVerifyRun).toHaveBeenCalledWith("tok", "all");
  });

  it("restores a month and keeps the retention floors", async () => {
    mocks.requestAuditRestore.mockResolvedValue({});
    mocks.putAuditRetention.mockResolvedValue({
      ...RETENTION,
      classes: RETENTION.classes.map((c) => (c.name === "operational" ? { ...c, days: 1095 } : c)),
      rules: [{ prefix: "document.viewed", class: "operational" }],
    });
    renderPage();
    await screen.findByText(/Hash-Kette intakt/);
    fireEvent.change(screen.getByLabelText("Monat"), { target: { value: "2026-09" } });
    fireEvent.change(screen.getByLabelText("Tage"), { target: { value: "10" } });
    fireEvent.click(screen.getByRole("button", { name: "Zurückholen" }));
    await waitFor(() =>
      expect(mocks.requestAuditRestore).toHaveBeenCalledWith("tok", "2026-09", 10)
    );

    const operational = screen.getByLabelText(/Technisch/) as HTMLInputElement;
    expect(operational.min).toBe("183");
    fireEvent.change(operational, { target: { value: "1095" } });
    fireEvent.click(screen.getByRole("button", { name: "Zuordnung hinzufügen" }));
    fireEvent.change(screen.getByLabelText("Ereignistyp"), {
      target: { value: "document.viewed" },
    });
    fireEvent.change(screen.getByLabelText("Klasse"), { target: { value: "operational" } });
    fireEvent.click(screen.getByRole("button", { name: "Fristen speichern" }));
    await screen.findByText("Fristen gespeichert.");
    expect(mocks.putAuditRetention).toHaveBeenCalledWith(
      "tok",
      { standard: 3650, operational: 1095 },
      [{ prefix: "document.viewed", class: "operational" }]
    );
  });
});

describe("AuditCoverageNotice", () => {
  it("names archived months that may match and links to their restore", () => {
    localStorage.setItem("dms-admin-lang", "de");
    render(
      <I18nProvider>
        <AuditCoverageNotice
          coverage={{
            complete_since: "2026-06-01T00:00:00+00:00",
            archived_months: [
              { month: "2026-03", restored_until: null, possible_hits: true },
              {
                month: "2026-04",
                restored_until: "2026-12-29T00:00:00+00:00",
                possible_hits: true,
              },
            ],
            missing: ["2026-03"],
          }}
        />
      </I18nProvider>
    );
    expect(screen.getByRole("note")).toHaveTextContent(
      "Ausgelagert und möglicherweise mit Treffern: 2026-03."
    );
    expect(screen.getByRole("note")).toHaveTextContent(/Zurückgeholt: 2026-04/);
    expect(screen.getByRole("link", { name: "Im Audit-Archiv zurückholen" })).toHaveAttribute(
      "href",
      expect.stringMatching(/^\/audit-archive\/?\?restore=2026-03$/)
    );
  });

  it("says when every possibly matching month is restored", () => {
    localStorage.setItem("dms-admin-lang", "de");
    render(
      <I18nProvider>
        <AuditCoverageNotice
          coverage={{
            complete_since: "2026-11-19T00:00:00+00:00",
            archived_months: [
              {
                month: "2026-09",
                restored_until: "2026-12-09T00:00:00+00:00",
                possible_hits: true,
              },
            ],
            missing: [],
          }}
        />
      </I18nProvider>
    );
    expect(screen.getByRole("note")).toHaveTextContent(
      /sind zurückgeholt und im Ergebnis enthalten/
    );
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("stays silent without archived months", () => {
    const { container } = render(
      <I18nProvider>
        <AuditCoverageNotice
          coverage={{ complete_since: null, archived_months: [], missing: [] }}
        />
      </I18nProvider>
    );
    expect(container).toBeEmptyDOMElement();
  });
});
