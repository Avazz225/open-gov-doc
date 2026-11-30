"use client";

import { useI18n } from "@/i18n";
import type {
  AttributeType,
  EinvoiceSource,
  MetadataMapping,
  MetadataOverwritePolicy,
  MetadataSource,
} from "@/lib/api";

// Embedded-metadata mappings (P90-S5, ADR 0258): which property of an
// uploaded file (PDF info/XMP, Office/OpenDocument core properties) fills
// which attribute of a document type, and whether it may overwrite what the
// uploader entered. The vocabulary must match object-type-service's
// `EMBEDDED_METADATA_SOURCES`; the checks below mirror its
// `_validate_metadata_mappings` so a mistake is named next to the form.

export const METADATA_SOURCES: MetadataSource[] = [
  "title",
  "subject",
  "author",
  "keywords",
  "description",
  "category",
  "language",
  "created",
  "modified",
  "last_modified_by",
  "application",
];
const DATE_SOURCES = new Set<MetadataSource>(["created", "modified"]);

// E-invoice fields (P103-S2, ADR 0280), mirroring dms-einvoice's `SOURCES`:
// each has a kind that decides which attribute types it may fill.
type EinvoiceKind = "text" | "date" | "amount";
export const EINVOICE_SOURCES: [EinvoiceSource, EinvoiceKind][] = [
  ["einvoice.number", "text"],
  ["einvoice.issue_date", "date"],
  ["einvoice.due_date", "date"],
  ["einvoice.kind", "text"],
  ["einvoice.format", "text"],
  ["einvoice.currency", "text"],
  ["einvoice.seller_name", "text"],
  ["einvoice.seller_vat_id", "text"],
  ["einvoice.buyer_name", "text"],
  ["einvoice.buyer_reference", "text"],
  ["einvoice.order_reference", "text"],
  ["einvoice.net_amount", "amount"],
  ["einvoice.tax_amount", "amount"],
  ["einvoice.gross_amount", "amount"],
  ["einvoice.payable_amount", "amount"],
  ["einvoice.iban", "text"],
  ["einvoice.payment_reference", "text"],
];
const EINVOICE_KINDS = new Map<MetadataSource, EinvoiceKind>(EINVOICE_SOURCES);
const KIND_TARGETS: Record<EinvoiceKind, Set<AttributeType>> = {
  text: new Set(["string"]),
  date: new Set(["date", "string"]),
  amount: new Set(["decimal", "string"]),
};

// Attribute types a source can fill: a file property fills text, the two
// date properties also dates; an e-invoice field by its kind.
function targetTypes(source: MetadataSource): Set<AttributeType> {
  const kind = EINVOICE_KINDS.get(source);
  if (kind) return KIND_TARGETS[kind];
  return DATE_SOURCES.has(source) ? new Set(["string", "date"]) : new Set(["string"]);
}

// The label of a source; e-invoice keys carry a dot, which the i18n lookup
// would read as a path, so they have their own section.
export function sourceLabelKey(source: MetadataSource): string {
  return EINVOICE_KINDS.has(source)
    ? `objectTypes.mappings.einvoiceSources.${source.slice("einvoice.".length)}`
    : `objectTypes.mappings.sources.${source}`;
}

export interface MappingAttribute {
  name: string;
  type: AttributeType;
}

export function emptyMapping(): MetadataMapping {
  return { source: "title", attribute: "", overwrite: "if_empty" };
}

export function targetsFor(source: MetadataSource, attributes: MappingAttribute[]): MappingAttribute[] {
  const allowed = targetTypes(source);
  return attributes.filter((a) => a.name && allowed.has(a.type));
}

export function mappingsError(
  mappings: MetadataMapping[],
  attributes: MappingAttribute[]
): { key: string; vars?: Record<string, string | number> } | null {
  const byName = new Map(attributes.map((a) => [a.name, a]));
  const seen = new Set<string>();
  for (const [index, mapping] of mappings.entries()) {
    const vars = { index: index + 1, name: mapping.attribute };
    if (!mapping.attribute) return { key: "objectTypes.mappings.incomplete", vars };
    const attribute = byName.get(mapping.attribute);
    if (!attribute) return { key: "objectTypes.mappings.unknownAttribute", vars };
    if (!targetsFor(mapping.source, [attribute]).length) {
      return { key: "objectTypes.mappings.typeMismatch", vars };
    }
    if (seen.has(mapping.attribute)) return { key: "objectTypes.mappings.duplicate", vars };
    seen.add(mapping.attribute);
  }
  return null;
}

export function ObjectTypeMetadataMappings({
  mappings,
  onChange,
  attributes,
  fieldInput,
  secondaryBtn,
}: {
  mappings: MetadataMapping[];
  onChange: (next: MetadataMapping[]) => void;
  attributes: MappingAttribute[];
  fieldInput: string;
  secondaryBtn: string;
}) {
  const { t } = useI18n();

  function update(index: number, patch: Partial<MetadataMapping>) {
    onChange(mappings.map((m, i) => (i === index ? { ...m, ...patch } : m)));
  }

  return (
    <fieldset className="mt-4 rounded-md border border-border p-3">
      <legend className="px-1 font-semibold">{t("objectTypes.mappings.heading")}</legend>
      <p className="mt-0 text-sm opacity-80">{t("objectTypes.mappings.hint")}</p>
      {mappings.length === 0 && <p className="text-sm italic opacity-70">{t("objectTypes.mappings.none")}</p>}
      <ol className="m-0 flex list-none flex-col gap-2 p-0">
        {mappings.map((mapping, index) => {
          const targets = targetsFor(mapping.source, attributes);
          const currentMissing = mapping.attribute && !targets.some((a) => a.name === mapping.attribute);
          return (
            <li
              key={index}
              className="flex flex-wrap items-end gap-2 rounded-md bg-hover-bg p-2"
              aria-label={t("objectTypes.mappings.rowLabel", { index: index + 1 })}
            >
              <label className="flex min-w-0 flex-col gap-1 text-sm">
                {t("objectTypes.mappings.source")}
                <select
                  value={mapping.source}
                  onChange={(e) => update(index, { source: e.target.value as MetadataSource })}
                  className={`${fieldInput} max-w-[14rem]`}
                >
                  <optgroup label={t("objectTypes.mappings.fileProperties")}>
                    {METADATA_SOURCES.map((source) => (
                      <option key={source} value={source}>
                        {t(sourceLabelKey(source))}
                      </option>
                    ))}
                  </optgroup>
                  <optgroup label={t("objectTypes.mappings.einvoice")}>
                    {EINVOICE_SOURCES.map(([source]) => (
                      <option key={source} value={source}>
                        {t(sourceLabelKey(source))}
                      </option>
                    ))}
                  </optgroup>
                </select>
              </label>
              {/* Only where the row fits on one line; stacked, the arrow would dangle. */}
              <span className="hidden pb-2 sm:inline" aria-hidden="true">
                →
              </span>
              <label className="flex min-w-0 flex-col gap-1 text-sm">
                {t("objectTypes.mappings.attribute")}
                <select
                  value={mapping.attribute}
                  onChange={(e) => update(index, { attribute: e.target.value })}
                  className={`${fieldInput} max-w-[14rem]`}
                >
                  <option value="">{t("objectTypes.rules.chooseAttribute")}</option>
                  {targets.map((a) => (
                    <option key={a.name} value={a.name}>
                      {a.name}
                    </option>
                  ))}
                  {currentMissing && (
                    <option value={mapping.attribute}>
                      {t("objectTypes.rules.undeclared", { name: mapping.attribute })}
                    </option>
                  )}
                </select>
              </label>
              <label className="flex min-w-0 flex-col gap-1 text-sm">
                {t("objectTypes.mappings.overwrite")}
                <select
                  value={mapping.overwrite}
                  onChange={(e) => update(index, { overwrite: e.target.value as MetadataOverwritePolicy })}
                  className={`${fieldInput} max-w-[16rem]`}
                >
                  <option value="if_empty">{t("objectTypes.mappings.ifEmpty")}</option>
                  <option value="always">{t("objectTypes.mappings.always")}</option>
                </select>
              </label>
              <button
                type="button"
                className={secondaryBtn}
                aria-label={t("objectTypes.mappings.remove", { index: index + 1 })}
                onClick={() => onChange(mappings.filter((_, i) => i !== index))}
              >
                ×
              </button>
            </li>
          );
        })}
      </ol>
      <button type="button" className={`${secondaryBtn} mt-2`} onClick={() => onChange([...mappings, emptyMapping()])}>
        {t("objectTypes.mappings.add")}
      </button>
    </fieldset>
  );
}
