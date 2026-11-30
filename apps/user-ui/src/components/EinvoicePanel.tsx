"use client";

import { useEffect, useState } from "react";
import { useI18n } from "@/i18n";
import { getVersionEinvoice, type DocumentSummary, type EinvoiceInfo } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// E-invoices (P103-S2, ADR 0280): what was read from the current version when
// it is an XRechnung or a ZUGFeRD/Factur-X PDF - the format, the parties, the
// references and the amounts. Shown only for an invoice, like the other
// leaf panels of the metadata pane.

function money(value: string | null, currency: string | null, locale: string): string | null {
  if (value === null) return null;
  const number = Number(value);
  if (Number.isNaN(number)) return value;
  try {
    return new Intl.NumberFormat(locale, { style: "currency", currency: currency || "EUR" }).format(
      number
    );
  } catch {
    return `${value} ${currency ?? ""}`.trim();
  }
}

function day(value: string | null, locale: string): string | null {
  if (!value) return null;
  const date = new Date(`${value}T00:00:00`);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString(locale);
}

export function EinvoicePanel({ document: activeDocument }: { document: DocumentSummary }) {
  const { accessToken } = useAuth();
  const { t, locale } = useI18n();
  const [info, setInfo] = useState<EinvoiceInfo | null>(null);
  const version = activeDocument.current_version_number;

  useEffect(() => {
    if (!accessToken) return;
    let cancelled = false;
    getVersionEinvoice(accessToken, activeDocument.id, version)
      .then((result) => {
        if (!cancelled) setInfo(result);
      })
      .catch(() => {
        if (!cancelled) setInfo(null);
      });
    return () => {
      cancelled = true;
    };
  }, [accessToken, activeDocument.id, version]);

  if (!info) return null;
  const invoice = info.invoice;
  const lang = locale === "en" ? "en-GB" : "de-DE";
  const party = (p: EinvoiceInfo["invoice"]["seller"]) =>
    [p.name, [p.postcode, p.city].filter(Boolean).join(" ")].filter(Boolean).join(", ") || null;

  const facts: [string, string | null][] = [
    [t("einvoice.number"), invoice.number],
    [t("einvoice.issueDate"), day(invoice.issue_date, lang)],
    [t("einvoice.dueDate"), day(invoice.due_date, lang)],
    [t("einvoice.seller"), party(invoice.seller)],
    [t("einvoice.sellerVatId"), invoice.seller.vat_id],
    [t("einvoice.buyer"), party(invoice.buyer)],
    [t("einvoice.buyerReference"), invoice.buyer_reference],
    [t("einvoice.orderReference"), invoice.order_reference],
    [t("einvoice.net"), money(invoice.totals.net, invoice.currency, lang)],
    [t("einvoice.tax"), money(invoice.totals.tax, invoice.currency, lang)],
    [t("einvoice.gross"), money(invoice.totals.gross, invoice.currency, lang)],
    [t("einvoice.payable"), money(invoice.totals.payable, invoice.currency, lang)],
    [t("einvoice.iban"), invoice.iban],
    [t("einvoice.paymentReference"), invoice.payment_reference],
    [t("einvoice.lines"), invoice.lines.length ? String(invoice.lines.length) : null],
    [
      t("einvoice.attachments"),
      invoice.attachments.length
        ? invoice.attachments
            .map((a) => a.description || a.filename)
            .filter(Boolean)
            .join(", ") || String(invoice.attachments.length)
        : null,
    ],
  ];

  return (
    <section className="einvoice-panel" aria-label={t("einvoice.heading")}>
      <h2 className="m-0 mb-1 text-base">{t("einvoice.heading")}</h2>
      <p className="m-0 mb-2 text-sm opacity-80">
        {info.kind} · {info.format_name}
      </p>
      <dl className="einvoice-facts m-0 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-sm">
        {facts
          .filter(([, value]) => value)
          .map(([label, value]) => (
            <div key={label} className="contents">
              <dt className="opacity-70">{label}</dt>
              <dd className="m-0 break-words">{value}</dd>
            </div>
          ))}
      </dl>
      {invoice.carrier === "xml" && (
        <p className="m-0 mt-2 text-xs opacity-70">{t("einvoice.xmlHint")}</p>
      )}
    </section>
  );
}
