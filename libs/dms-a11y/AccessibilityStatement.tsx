"use client";

// The „Erklärung zur Barrierefreiheit" page of every OG Doc app (P105-S25,
// ADR 0286 Decision 5). Shared by the six apps like libs/dms-showcase:
// imported relatively, resolved against the importing app's node_modules.
// The product's part comes from the criteria catalogue (statement.generated.ts),
// the operator's part (publisher, feedback contact, conciliation body) from
// registry-service's ungated `GET /installation/accessibility`. The statement
// is German, as BITV 2.0 § 7 asks, whatever the interface language.

import { useEffect, useState } from "react";
import { STATEMENT, type StatementTargetId } from "./statement.generated";

export type AppId = Exclude<StatementTargetId, "pdf">;

interface OperatorPart {
  publisher: string | null;
  contact_email: string | null;
  contact_url: string | null;
  conciliation_body: string | null;
  conciliation_url: string | null;
  reviewed_on: string | null;
}

function germanDate(iso: string | null): string | null {
  if (!iso) return null;
  const [y, m, d] = iso.split("-");
  return y && m && d ? `${d}.${m}.${y}` : iso;
}

export function AccessibilityStatement({
  app,
  gatewayBaseUrl,
  productName,
}: {
  app: AppId;
  gatewayBaseUrl: string;
  productName?: string | null;
}) {
  const [operator, setOperator] = useState<OperatorPart | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    fetch(`${gatewayBaseUrl}/api/registry-service/installation/accessibility`)
      .then((response) => (response.ok ? response.json() : Promise.reject(response.status)))
      .then((data: OperatorPart) => {
        if (!cancelled) setOperator(data);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [gatewayBaseUrl]);

  const product = productName || "OG Doc";
  const label = STATEMENT.targets[app];
  const entry = STATEMENT.perApp[app];
  const pdf = STATEMENT.perApp.pdf;
  const publisher = operator?.publisher || "Die betreibende Stelle";
  const reviewed = germanDate(operator?.reviewed_on ?? null);

  return (
    <article lang="de" className="a11y-statement">
      <h1>Erklärung zur Barrierefreiheit</h1>
      <p>
        {publisher} ist bemüht, die Anwendung {product} ({label}) im Einklang mit der
        Barrierefreie-Informationstechnik-Verordnung (BITV 2.0) barrierefrei zugänglich zu machen.
      </p>

      <h2>Stand der Vereinbarkeit mit den Anforderungen</h2>
      <p>
        Diese Anwendung ist wegen der folgenden Unvereinbarkeiten{" "}
        <strong>{STATEMENT.status}</strong> mit {STATEMENT.standard}.
      </p>

      <h2>Nicht barrierefreie Inhalte</h2>
      <ul>
        {entry.partly.map((item) => (
          <li key={item.id}>
            <strong>
              {item.id} {item.title}:
            </strong>{" "}
            {item.note}
          </li>
        ))}
        {entry.open > 0 && (
          <li>
            {entry.open} von {STATEMENT.criteria} Kriterien sind noch nicht abschließend geprüft;
            eine unabhängige Prüfung steht aus.
          </li>
        )}
        {pdf.partly.map((item) => (
          <li key={`pdf-${item.id}`}>
            <strong>
              Erzeugte PDF-Dokumente, {item.id} {item.title}:
            </strong>{" "}
            {item.note}
          </li>
        ))}
        <li>
          Von Nutzenden hochgeladene Dokumente sind deren Inhalte; OG Doc weist beim Export auf nicht
          getaggte PDF-Dateien hin.
        </li>
      </ul>

      <h2>Erstellung dieser Erklärung</h2>
      <p>
        Die Erklärung beruht auf einer Selbstbewertung des Herstellers: automatisierte Prüfung im
        Browser, Prüfung mit der Tastatur und Durchsicht nach Prüfschritten. Eine unabhängige Prüfung
        nach BITV beziehungsweise EN 301 549 liegt noch nicht vor.
        {reviewed && ` Zuletzt überprüft am ${reviewed}.`}
      </p>

      <h2>Barrieren melden: Kontakt</h2>
      {operator && (operator.contact_email || operator.contact_url) ? (
        <ul>
          {operator.contact_email && (
            <li>
              E-Mail: <a href={`mailto:${operator.contact_email}`}>{operator.contact_email}</a>
            </li>
          )}
          {operator.contact_url && (
            <li>
              Kontaktformular: <a href={operator.contact_url}>{operator.contact_url}</a>
            </li>
          )}
        </ul>
      ) : (
        <p role={failed ? "alert" : undefined}>
          {failed
            ? "Die Kontaktangaben konnten nicht geladen werden. Bitte wenden Sie sich an die betreibende Stelle."
            : operator
              ? "Die betreibende Stelle hat noch keinen Kontakt hinterlegt. Bitte wenden Sie sich an Ihre Ansprechperson für OG Doc."
              : "Kontaktangaben werden geladen …"}
        </p>
      )}

      <h2>Schlichtungsverfahren</h2>
      {operator?.conciliation_body ? (
        <p>
          Wenn auch nach Ihrer Rückmeldung keine zufriedenstellende Lösung gefunden wurde, können Sie
          sich an die Schlichtungsstelle wenden: {operator.conciliation_body}
          {operator.conciliation_url && (
            <>
              {" "}
              (<a href={operator.conciliation_url}>{operator.conciliation_url}</a>)
            </>
          )}
          .
        </p>
      ) : (
        <p>
          Wenn auch nach Ihrer Rückmeldung keine zufriedenstellende Lösung gefunden wurde, können Sie
          sich an die zuständige Schlichtungsstelle wenden, für Stellen des Bundes die
          Schlichtungsstelle nach § 16 BGG (
          <a href="https://www.schlichtungsstelle-bgg.de">www.schlichtungsstelle-bgg.de</a>).
        </p>
      )}
    </article>
  );
}
