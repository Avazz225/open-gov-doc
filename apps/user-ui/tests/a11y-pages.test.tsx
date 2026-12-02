import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityStatement } from "../../../libs/dms-a11y/AccessibilityStatement";
import { HelpContent, helpTitle } from "../../../libs/dms-a11y/HelpContent";
import { STATEMENT } from "../../../libs/dms-a11y/statement.generated";
import { usePageTitle } from "../../../libs/dms-a11y/usePageTitle";

// P105-S25 (ADR 0286 Decision 5): the shared statement, help and page title.

afterEach(() => {
  vi.unstubAllGlobals();
});

function stubFetch(response: Promise<Response>) {
  const fetchMock = vi.fn(() => response);
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("AccessibilityStatement", () => {
  it("shows the catalogue's state and the operator's contact", async () => {
    const fetchMock = stubFetch(
      Promise.resolve(
        new Response(
          JSON.stringify({
            publisher: "Probe-Stadt",
            contact_email: "barrieren@probe.example",
            contact_url: null,
            conciliation_body: null,
            conciliation_url: null,
            reviewed_on: "2026-12-02",
          }),
          { status: 200 }
        )
      )
    );
    render(<AccessibilityStatement app="user-ui" gatewayBaseUrl="http://gw" />);

    expect(fetchMock).toHaveBeenCalledWith(
      "http://gw/api/registry-service/installation/accessibility"
    );
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "Erklärung zur Barrierefreiheit"
    );
    expect(await screen.findByRole("link", { name: "barrieren@probe.example" })).toHaveAttribute(
      "href",
      "mailto:barrieren@probe.example"
    );
    expect(screen.getByText(/Probe-Stadt ist bemüht/)).toBeInTheDocument();
    expect(screen.getByText(/Zuletzt überprüft am 02\.12\.2026/)).toBeInTheDocument();
    expect(screen.getByText(STATEMENT.status)).toBeInTheDocument();
    expect(screen.getByRole("article")).toHaveAttribute("lang", "de");
  });

  it("says so when the contact can't be loaded", async () => {
    stubFetch(Promise.resolve(new Response("", { status: 500 })));
    render(<AccessibilityStatement app="admin-ui" gatewayBaseUrl="http://gw" />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Die Kontaktangaben konnten nicht geladen werden"
    );
  });
});

describe("HelpContent", () => {
  it("renders the generated help with its headings and the PDF link", () => {
    render(<HelpContent app="user-ui" />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(helpTitle("user-ui"));
    expect(screen.getAllByRole("heading", { level: 2 }).length).toBeGreaterThan(2);
    expect(
      screen.getByRole("link", { name: "Diese Hilfe als barrierefreies PDF" })
    ).toHaveAttribute("href", "/hilfe.pdf");
  });
});

describe("usePageTitle", () => {
  function Page({ title }: { title: string }) {
    usePageTitle(title);
    return null;
  }

  it("sets the title and puts it back when something else changes it", async () => {
    const { rerender, unmount } = render(<Page title="Hilfe – OG Doc" />);
    expect(document.title).toBe("Hilfe – OG Doc");

    // What the root layout's metadata or the branding context do.
    document.title = "OG Doc";
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(document.title).toBe("Hilfe – OG Doc");

    rerender(<Page title="Suche – OG Doc" />);
    expect(document.title).toBe("Suche – OG Doc");
    unmount();
    document.title = "OG Doc";
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(document.title).toBe("OG Doc");
  });
});
