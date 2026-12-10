"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import { ChoiceField, type ChoiceValue } from "./ChoiceField";
import {
  ApiError,
  type DocumentSummary,
  type FacetObjectType,
  type LayoutData,
  type SearchFacets,
  type SearchResult,
  getObjectTypeLayout,
  getSearchFacets,
  searchDocuments,
} from "@/lib/api";
import { LayoutFormFields } from "./LayoutFormFields";

const RANGE_TYPES = new Set(["date", "decimal", "integer"]);

// Falls back to a one-attribute-per-row layout (identical to the
// arrangement before P5b-S4) if the "search" layout of the selected object
// type cannot be loaded - search shouldn't become completely unusable due
// to an object-type-service outage.
function fallbackLayout(objectType: FacetObjectType | undefined): LayoutData {
  return {
    rows: (objectType?.attributes ?? []).map((attribute) => ({
      columns: [{ attribute: attribute.name, label: attribute.name, required: false }],
    })),
    responsive_breakpoint_px: 600,
    is_custom: false,
  };
}

// Left column in "search" view mode (user request, P5-S4) - replaces
// ExplorerPane/MetadataPanel, while PreviewPane remains unchanged and
// controlled by the active tab (see DocumentWorkspace). Selecting an
// object type shows the matching attribute filters, arranged since P5b-S4
// via the object type's "search" form layout (2.2b) instead of a fixed
// one-field-per-row order - range filter for date/decimal/integer, exact
// match otherwise. Clicking a result opens it like any other document via
// the existing tab/preview machinery.
export function SearchPane({
  token,
  onOpenDocument,
}: {
  token: string;
  onOpenDocument: (doc: DocumentSummary) => void;
}) {
  const { t } = useI18n();
  const [facets, setFacets] = useState<SearchFacets | null>(null);
  const [query, setQuery] = useState("");
  const [objectTypeId, setObjectTypeId] = useState<string>("");
  const [layout, setLayout] = useState<LayoutData | null>(null);
  const [attrValues, setAttrValues] = useState<Record<string, ChoiceValue>>({});
  const [attrRangeValues, setAttrRangeValues] = useState<
    Record<string, { gte: string; lte: string }>
  >({});
  const [results, setResults] = useState<SearchResult[]>([]);
  const [hasSearched, setHasSearched] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    getSearchFacets(token)
      .then(setFacets)
      .catch(() => setFacets({ object_types: [] }));
  }, [token]);

  const selectedObjectType: FacetObjectType | undefined = facets?.object_types.find(
    (ot) => String(ot.id) === objectTypeId
  );

  useEffect(() => {
    if (!token || !selectedObjectType) {
      setLayout(null);
      return;
    }
    getObjectTypeLayout(token, selectedObjectType.id, "search")
      .then(setLayout)
      .catch(() => setLayout(fallbackLayout(selectedObjectType)));
  }, [token, selectedObjectType]);

  function handleObjectTypeChange(value: string) {
    setObjectTypeId(value);
    setAttrValues({});
    setAttrRangeValues({});
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!token) return;
    setIsLoading(true);
    setError(null);
    setHasSearched(true);
    try {
      const attrFilters: Record<string, string | string[]> = {};
      for (const [name, value] of Object.entries(attrValues)) {
        // A choice (P108-S3) sends its keys: any of them matches.
        if (Array.isArray(value) ? value.length > 0 : value) attrFilters[`attr.${name}`] = value;
      }
      for (const [name, range] of Object.entries(attrRangeValues)) {
        if (range.gte) attrFilters[`attr.${name}.gte`] = range.gte;
        if (range.lte) attrFilters[`attr.${name}.lte`] = range.lte;
      }
      const response = await searchDocuments(token, {
        q: query || undefined,
        objectTypeId: objectTypeId ? Number(objectTypeId) : undefined,
        attrFilters,
      });
      setResults(response.results);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("search.loadError"));
      setResults([]);
    } finally {
      setIsLoading(false);
    }
  }

  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const fieldInput =
    "box-border rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";

  return (
    <section className="search-pane" aria-label={t("search.paneLabel")}>
      <form onSubmit={handleSubmit} className="search-form">
        <input
          type="text"
          className={fieldInput}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder={t("search.placeholder")}
          aria-label={t("search.queryLabel")}
        />
        <p className="text-sm opacity-80">{t("search.syntaxHint")}</p>
        <label className="search-object-type">
          {t("search.objectTypeLabel")}
          <select
            className={fieldInput}
            value={objectTypeId}
            onChange={(event) => handleObjectTypeChange(event.target.value)}
          >
            <option value="">{t("search.allObjectTypes")}</option>
            {facets?.object_types.map((ot) => (
              <option key={ot.id} value={ot.id}>
                {ot.name}
              </option>
            ))}
          </select>
        </label>

        {selectedObjectType && layout && (
          <LayoutFormFields
            layout={layout}
            renderField={(field) => {
              const attribute = selectedObjectType.attributes.find(
                (a) => a.name === field.attribute
              );
              const type = attribute?.type ?? "string";
              if (attribute && type === "choice") {
                return (
                  <ChoiceField
                    token={token}
                    attribute={attribute}
                    label={field.label}
                    value={attrValues[field.attribute]}
                    onChange={(value) =>
                      setAttrValues((prev) => ({ ...prev, [field.attribute]: value }))
                    }
                    fieldInput={fieldInput}
                    anyOf
                  />
                );
              }
              return RANGE_TYPES.has(type) ? (
                <fieldset className="search-attr-range">
                  <legend>{field.label}</legend>
                  <input
                    type="text"
                    className={fieldInput}
                    aria-label={`${field.label} ${t("search.rangeFrom")}`}
                    placeholder={t("search.rangeFrom")}
                    value={attrRangeValues[field.attribute]?.gte ?? ""}
                    onChange={(event) =>
                      setAttrRangeValues((prev) => ({
                        ...prev,
                        [field.attribute]: {
                          ...prev[field.attribute],
                          gte: event.target.value,
                          lte: prev[field.attribute]?.lte ?? "",
                        },
                      }))
                    }
                  />
                  <input
                    type="text"
                    className={fieldInput}
                    aria-label={`${field.label} ${t("search.rangeTo")}`}
                    placeholder={t("search.rangeTo")}
                    value={attrRangeValues[field.attribute]?.lte ?? ""}
                    onChange={(event) =>
                      setAttrRangeValues((prev) => ({
                        ...prev,
                        [field.attribute]: {
                          ...prev[field.attribute],
                          lte: event.target.value,
                          gte: prev[field.attribute]?.gte ?? "",
                        },
                      }))
                    }
                  />
                </fieldset>
              ) : (
                <label className="search-attr-exact">
                  {field.label}
                  <input
                    type="text"
                    className={fieldInput}
                    value={String(attrValues[field.attribute] ?? "")}
                    onChange={(event) =>
                      setAttrValues((prev) => ({ ...prev, [field.attribute]: event.target.value }))
                    }
                  />
                </label>
              );
            }}
          />
        )}

        <button type="submit" className={primaryBtn}>
          {t("search.submit")}
        </button>
      </form>

      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}
      {/* P105-S20 (WCAG 4.1.3): the outcome of a search is announced without
          moving focus. Both regions exist before their text changes. */}
      <p className="italic opacity-70 empty:hidden" role="status">
        {isLoading
          ? t("search.loading")
          : hasSearched && results.length === 0
            ? t("search.noResults")
            : ""}
      </p>
      <p className="sr-only" role="status">
        {!isLoading && hasSearched && results.length > 0
          ? t("search.resultCount", { count: results.length })
          : ""}
      </p>

      <ul className="search-results">
        {results.map((result) => (
          <li key={result.id}>
            <button type="button" className="search-result" onClick={() => onOpenDocument(result)}>
              <span className="search-result-title">{result.title}</span>
              {result.folder_name && (
                <span className="search-result-folder">{result.folder_name}</span>
              )}
              {result.snippet && <span className="search-result-snippet">{result.snippet}</span>}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
