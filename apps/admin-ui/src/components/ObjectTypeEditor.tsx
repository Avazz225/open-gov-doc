"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  ROOT_PARENT_TYPE,
  createObjectType,
  deleteObjectType,
  listObjectTypes,
  listValueLists,
  putObjectTypeLayout,
  updateObjectType,
  type AttributeType,
  type ClassificationLevel,
  type LayoutRow,
  type MetadataMapping,
  type OfficeProperty,
  type ObjectType,
  type ObjectTypeAttribute,
  type PreservationMode,
  type StructureFields,
  type ValueListSummary,
} from "@/lib/api";
import { ObjectTypeStructureFields } from "@/components/structure/ObjectTypeStructureFields";
import {
  emptyStructureFields,
  structureFieldsError,
  structureFieldsFromObjectType,
} from "@/lib/structure";
import { useAuth } from "@/lib/auth-context";
import {
  ObjectTypeRules,
  emptyRules,
  rulesError,
  rulesFromObjectType,
  rulesToPayload,
  type RulesDraft,
} from "@/components/ObjectTypeRules";
import { ObjectTypeMetadataMappings, mappingsError } from "@/components/ObjectTypeMetadataMappings";
import {
  ObjectTypeOfficeProperties,
  officePropertiesError,
} from "@/components/ObjectTypeOfficeProperties";
import { BoundedList, useListFilter } from "@/components/BoundedList";
import { ComputedAttributeField } from "@/components/ComputedAttributeField";

const ATTRIBUTE_TYPES: AttributeType[] = [
  "string",
  "decimal",
  "integer",
  "boolean",
  "date",
  "reference",
  "choice",
];
const CLASSIFICATION_LEVELS: ClassificationLevel[] = [
  "VS-NfD",
  "VS-VERTRAULICH",
  "GEHEIM",
  "STRENG GEHEIM",
];
const ICON_OPTIONS = [
  "folder",
  "folder-open",
  "folder-star",
  "archive",
  "briefcase",
  "invoice",
  "contract",
];
// Must match the backend's smart layout generation (2.2b,
// object_type_service.layout.COLUMNS_PER_ROW), since this only replicates
// the same packing, once at creation time, with the display names assigned
// here (see the rationale in handleSubmit).
const LAYOUT_COLUMNS_PER_ROW = 2;
const LAYOUT_PURPOSES = ["display", "search", "upload"] as const;

interface AttributeDraft {
  name: string;
  label: string;
  type: AttributeType;
  required: boolean;
  pattern: string;
  min: string;
  max: string;
  // Attribute-level pseudonymization eligibility (5.2, Post-Roadmap Phase
  // 41 Session 2, ADR 0156).
  personalData: boolean;
  // Cross-service reference validation (ADR 0193, P71-S3) - only for
  // `type: "reference"`. "" = not yet chosen (rejected at save time, same
  // as an empty `name`), otherwise one of the two fixed instance-holding
  // services this backend actually validates against.
  referenceTarget: "" | "document" | "folder";
  // Computed attribute (P102-S4, ADR 0276): on, with the expression.
  computed: boolean;
  expression: string;
  // Value list (P108-S2, ADR 0292) - only for `type: "choice"`.
  valueList: string;
  multiple: boolean;
}

function emptyAttribute(): AttributeDraft {
  return {
    name: "",
    label: "",
    type: "string",
    required: false,
    pattern: "",
    min: "",
    max: "",
    personalData: false,
    referenceTarget: "",
    computed: false,
    expression: "",
    valueList: "",
    multiple: false,
  };
}

function toBackendAttribute(draft: AttributeDraft): ObjectTypeAttribute {
  const isComputed = draft.computed && draft.expression.trim() !== "";
  const attribute: ObjectTypeAttribute = {
    name: draft.name.trim(),
    type: draft.type,
    // A computed attribute is never required (ADR 0276).
    required: isComputed ? false : draft.required,
  };
  if (isComputed) {
    attribute.computed = draft.expression.trim();
  }
  if (draft.personalData) {
    attribute.personal_data = true;
  }
  if (draft.type === "string" && draft.pattern.trim()) {
    attribute.pattern = draft.pattern.trim();
  }
  if ((draft.type === "decimal" || draft.type === "integer") && draft.min.trim() !== "") {
    attribute.min = Number(draft.min);
  }
  if ((draft.type === "decimal" || draft.type === "integer") && draft.max.trim() !== "") {
    attribute.max = Number(draft.max);
  }
  if (draft.type === "reference" && draft.referenceTarget) {
    attribute.reference_target = draft.referenceTarget;
  }
  if (draft.type === "choice") {
    attribute.value_list = draft.valueList;
    attribute.multiple = draft.multiple;
  }
  return attribute;
}

function buildGeneratedLayoutRows(drafts: AttributeDraft[]): LayoutRow[] {
  const rows: LayoutRow[] = [];
  for (let i = 0; i < drafts.length; i += LAYOUT_COLUMNS_PER_ROW) {
    const chunk = drafts.slice(i, i + LAYOUT_COLUMNS_PER_ROW);
    rows.push({
      columns: chunk.map((draft) => ({
        attribute: draft.name.trim(),
        label: draft.label.trim() || draft.name.trim(),
        required: draft.required,
      })),
    });
  }
  return rows;
}

function iconLabel(t: (path: string) => string, value: string): string {
  const translated = t(`objectTypes.icons.${value}`);
  return translated === `objectTypes.icons.${value}` ? value : translated;
}

const objectTypeText = (ot: ObjectType) => `${ot.name} ${ot.applies_to}`;

export function ObjectTypeEditor() {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [objectTypes, setObjectTypes] = useState<ObjectType[]>([]);
  const [valueLists, setValueLists] = useState<ValueListSummary[]>([]);
  // P91-S5: test and package types add up - filter by name.
  const typeFilter = useListFilter(objectTypes, objectTypeText);
  const [error, setError] = useState<string | null>(null);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [name, setName] = useState("");
  const [appliesTo, setAppliesTo] = useState<"document" | "folder">("document");
  const [attributes, setAttributes] = useState<AttributeDraft[]>([]);
  const [icon, setIcon] = useState("");
  const [allowedParentTypes, setAllowedParentTypes] = useState<Set<string>>(new Set());
  const [kennzeichenFormat, setKennzeichenFormat] = useState("");
  // P109-S6 (ADR 0293): folder types - a new file names an Aktenplan unit.
  const [requiresAktenplanUnit, setRequiresAktenplanUnit] = useState(false);
  // "default" = no override (null), otherwise "true"/"false" (tri-state, P5e-S1).
  const [kennzeichenDisplayOverride, setKennzeichenDisplayOverride] = useState<
    "default" | "true" | "false"
  >("default");
  // Minimum signature level (3.10, since P6-S7) - "none" = no requirement.
  const [requiredSignatureLevel, setRequiredSignatureLevel] = useState<
    "none" | "ses" | "aes" | "qes"
  >("none");
  // Retention (5.2, since P7-S1) - applies to BOTH document and folder
  // classes, unlike reference number/signature above. Empty string = no
  // type default.
  const [defaultRetentionDays, setDefaultRetentionDays] = useState("");
  // Tri-state like kennzeichenDisplayOverride above.
  const [deletionReasonRequiredOverride, setDeletionReasonRequiredOverride] = useState<
    "default" | "true" | "false"
  >("default");
  // Disposal & long-term archiving (5.6, since P7-S3) - applies to both
  // appliesTo values, like defaultRetentionDays.
  const [defaultArchiveAfterDays, setDefaultArchiveAfterDays] = useState("");
  const [archiveEncryptionEnabled, setArchiveEncryptionEnabled] = useState(false);
  // Classified-material classification (2.5, since P15-S1, multi-level
  // since P17-S2, 14.2) - only valid for appliesTo="document", the same
  // client-side enforcement pattern as kennzeichenFormat/
  // requiredSignatureLevel above. "" = not classified (no
  // `ClassificationLevel` value is an empty string, so it can be used as a
  // sentinel for the empty <select> selection).
  const [classificationLevel, setClassificationLevel] = useState<ClassificationLevel | "">("");
  // Naming rule, conditions and status transitions (P88-S3).
  const [rules, setRules] = useState<RulesDraft>(emptyRules());
  // Embedded-metadata mappings (P90-S5, ADR 0258) - document types only.
  const [metadataMappings, setMetadataMappings] = useState<MetadataMapping[]>([]);
  // Office properties (P108-S7, ADR 0292).
  const [officeProperties, setOfficeProperties] = useState<OfficeProperty[]>([]);
  // The type for recognized e-invoices without a type (P103-S2, ADR 0280).
  const [einvoiceDefault, setEinvoiceDefault] = useState(false);
  // TR-ESOR preservation mode (P104-S2, ADR 0279), document types only.
  const [preservation, setPreservation] = useState<PreservationMode>("off");
  // Filing structure, parent side (P91-S3, ADR 0255) - folder classes only.
  const [structure, setStructure] = useState<StructureFields>(emptyStructureFields());

  const reload = useCallback(async () => {
    if (!accessToken) return;
    try {
      setObjectTypes(await listObjectTypes(accessToken));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.loadError"));
    }
    // Value lists for `choice` attributes (P108-S2); the editor works
    // without them, so a failure here only leaves the selection empty.
    try {
      setValueLists(await listValueLists(accessToken));
    } catch {
      setValueLists([]);
    }
  }, [accessToken, t]);

  useEffect(() => {
    reload();
  }, [reload]);

  // Only existing folder classes may be referenced (2.2a, only folders can
  // be parent objects) - the class being edited itself is hidden (a
  // self-reference would be structurally meaningless, even though the
  // backend wouldn't throw an error, due to a lack of cycle detection,
  // ADR 0013).
  const folderTypeNames = useMemo(
    () =>
      objectTypes
        .filter((ot) => ot.applies_to === "folder" && ot.id !== editingId)
        .map((ot) => ot.name),
    [objectTypes, editingId]
  );

  function resetForm() {
    setEditingId(null);
    setName("");
    setAppliesTo("document");
    setAttributes([]);
    setIcon("");
    setAllowedParentTypes(new Set());
    setKennzeichenFormat("");
    setRequiresAktenplanUnit(false);
    setKennzeichenDisplayOverride("default");
    setRequiredSignatureLevel("none");
    setDefaultRetentionDays("");
    setDeletionReasonRequiredOverride("default");
    setDefaultArchiveAfterDays("");
    setArchiveEncryptionEnabled(false);
    setClassificationLevel("");
    setRules(emptyRules());
    setMetadataMappings([]);
    setOfficeProperties([]);
    setEinvoiceDefault(false);
    setPreservation("off");
    setStructure(emptyStructureFields());
  }

  function startEdit(ot: ObjectType) {
    setEditingId(ot.id);
    setName(ot.name);
    setAppliesTo(ot.applies_to as "document" | "folder");
    setAttributes(
      ot.attributes.map((a) => ({
        name: a.name,
        label: "",
        type: a.type,
        required: Boolean(a.required),
        pattern: a.pattern ?? "",
        min: a.min !== undefined ? String(a.min) : "",
        max: a.max !== undefined ? String(a.max) : "",
        personalData: Boolean(a.personal_data),
        referenceTarget: a.reference_target ?? "",
        computed: a.computed !== undefined && a.computed !== null,
        expression: a.computed ?? "",
        valueList: a.value_list ?? "",
        multiple: Boolean(a.multiple),
      }))
    );
    setIcon(ot.icon ?? "");
    setAllowedParentTypes(new Set(ot.allowed_parent_types ?? []));
    setKennzeichenFormat(ot.kennzeichen_format ?? "");
    setRequiresAktenplanUnit(ot.requires_aktenplan_unit ?? false);
    setKennzeichenDisplayOverride(
      ot.kennzeichen_display_override === null
        ? "default"
        : ot.kennzeichen_display_override
          ? "true"
          : "false"
    );
    setRequiredSignatureLevel(ot.required_signature_level ?? "none");
    setDefaultRetentionDays(
      ot.default_retention_days === null ? "" : String(ot.default_retention_days)
    );
    setDeletionReasonRequiredOverride(
      ot.deletion_reason_required_override === null
        ? "default"
        : ot.deletion_reason_required_override
          ? "true"
          : "false"
    );
    setDefaultArchiveAfterDays(
      ot.default_archive_after_days === null ? "" : String(ot.default_archive_after_days)
    );
    setArchiveEncryptionEnabled(ot.archive_encryption_enabled);
    setClassificationLevel(ot.classification_level ?? "");
    setRules(rulesFromObjectType(ot));
    setMetadataMappings(ot.metadata_mappings ?? []);
    setOfficeProperties(ot.office_properties ?? []);
    setEinvoiceDefault(ot.einvoice_default ?? false);
    setPreservation(ot.preservation ?? "off");
    setStructure(structureFieldsFromObjectType(ot));
    setError(null);
  }

  function addAttribute() {
    setAttributes((prev) => [...prev, emptyAttribute()]);
  }

  function updateAttribute(index: number, patch: Partial<AttributeDraft>) {
    setAttributes((prev) => prev.map((a, i) => (i === index ? { ...a, ...patch } : a)));
  }

  function removeAttribute(index: number) {
    setAttributes((prev) => prev.filter((_, i) => i !== index));
  }

  function toggleAllowedParentType(value: string) {
    setAllowedParentTypes((prev) => {
      const next = new Set(prev);
      if (next.has(value)) next.delete(value);
      else next.add(value);
      return next;
    });
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!accessToken) return;
    setError(null);

    if (attributes.some((a) => !a.name.trim())) {
      setError(t("objectTypes.invalidAttributeName"));
      return;
    }
    const withoutExpression = attributes.find((a) => a.computed && !a.expression.trim());
    if (withoutExpression) {
      setError(
        t("objectTypes.computed.missingExpression", { name: withoutExpression.name.trim() })
      );
      return;
    }
    const ruleProblem = rulesError(
      rules,
      attributes.map((a) => a.name.trim())
    );
    if (ruleProblem) {
      setError(t(ruleProblem.key, ruleProblem.vars));
      return;
    }
    const rulePayload = rulesToPayload(rules);
    // Folder types can't have mappings (the server rejects them), so a
    // folder type always sends an empty list.
    const mappingsValue = appliesTo === "document" ? metadataMappings : [];
    const mappingProblem = mappingsError(
      mappingsValue,
      attributes.map((a) => ({ name: a.name.trim(), type: a.type }))
    );
    if (mappingProblem) {
      setError(t(mappingProblem.key, mappingProblem.vars));
      return;
    }
    // Office properties: document types only; an empty property name means
    // the `OGDoc.` default and isn't sent.
    const officeValue =
      appliesTo === "document"
        ? officeProperties.map((e) =>
            e.property?.trim()
              ? { field: e.field, property: e.property.trim() }
              : { field: e.field }
          )
        : [];
    const officeProblem = officePropertiesError(
      officeValue,
      attributes.map((a) => a.name.trim()).filter(Boolean)
    );
    if (officeProblem) {
      setError(t(officeProblem.key, officeProblem.vars));
      return;
    }
    // Document types can't carry structure fields (the server refuses them).
    const structureValue = appliesTo === "folder" ? structure : emptyStructureFields();
    const structureProblem = structureFieldsError(structureValue);
    if (structureProblem) {
      setError(t(structureProblem.key, structureProblem.vars));
      return;
    }

    const backendAttributes = attributes.map(toBackendAttribute);
    const allowedParentTypesArray =
      allowedParentTypes.size > 0 ? Array.from(allowedParentTypes) : null;
    const iconValue = appliesTo === "folder" && icon ? icon : null;
    // The reference number generator (2.2, P5e-S1/S3) is only valid for
    // document classes - forced to null analogous to iconValue above,
    // instead of leaving the 422 rejection to the backend if
    // appliesTo="folder" is selected.
    // Since P109-S6 folder types have an Aktenzeichen format too.
    const kennzeichenFormatValue = kennzeichenFormat.trim() ? kennzeichenFormat.trim() : null;
    const kennzeichenDisplayOverrideValue =
      appliesTo === "document" && kennzeichenDisplayOverride !== "default"
        ? kennzeichenDisplayOverride === "true"
        : null;
    // Minimum signature level (3.10) is, like the reference number fields,
    // only valid for document classes - the same client-side enforcement
    // instead of risking a 422 rejection from the backend.
    const requiredSignatureLevelValue =
      appliesTo === "document" && requiredSignatureLevel !== "none" ? requiredSignatureLevel : null;
    // Retention (5.2, P7-S1) - applies to both appliesTo values, so none of
    // the above appliesTo enforcements apply here.
    const defaultRetentionDaysValue =
      defaultRetentionDays.trim() === "" ? null : Number(defaultRetentionDays);
    const deletionReasonRequiredOverrideValue =
      deletionReasonRequiredOverride !== "default"
        ? deletionReasonRequiredOverride === "true"
        : null;
    // Disposal (5.6, P7-S3) - applies to both appliesTo values, like
    // defaultRetentionDaysValue.
    const defaultArchiveAfterDaysValue =
      defaultArchiveAfterDays.trim() === "" ? null : Number(defaultArchiveAfterDays);
    // Classified-material classification (2.5, P15-S1, multi-level since
    // P17-S2) is, like the reference number fields, only valid for document
    // classes.
    const classificationLevelValue =
      appliesTo === "document" && classificationLevel !== "" ? classificationLevel : null;

    try {
      if (editingId === null) {
        const created = await createObjectType(accessToken, {
          name,
          appliesTo,
          attributes: backendAttributes,
          ...rulePayload,
          allowedParentTypes: allowedParentTypesArray,
          icon: iconValue,
          kennzeichenFormat: kennzeichenFormatValue,
          kennzeichenDisplayOverride: kennzeichenDisplayOverrideValue,
          requiredSignatureLevel: requiredSignatureLevelValue,
          defaultRetentionDays: defaultRetentionDaysValue,
          deletionReasonRequiredOverride: deletionReasonRequiredOverrideValue,
          defaultArchiveAfterDays: defaultArchiveAfterDaysValue,
          archiveEncryptionEnabled,
          classificationLevel: classificationLevelValue,
          metadataMappings: mappingsValue,
          officeProperties: officeValue,
          einvoiceDefault: appliesTo === "document" && einvoiceDefault,
          preservation: appliesTo === "document" ? preservation : "off",
          ...(appliesTo === "folder" ? { requiresAktenplanUnit } : {}),
          structure: structureValue,
        });

        // Display names live in the layout, not in the attribute schema
        // (ADR 0014) - only at creation time is an initial smart layout
        // persisted from them, with the labels assigned here, for all three
        // purposes; without deviating labels, it stays with the
        // server-generated default (no unnecessary override). Later
        // adjustments run exclusively through the separate layout designer.
        const labelsAssigned = attributes.some(
          (a) => a.label.trim() && a.label.trim() !== a.name.trim()
        );
        if (labelsAssigned) {
          const rows = buildGeneratedLayoutRows(attributes);
          for (const purpose of LAYOUT_PURPOSES) {
            await putObjectTypeLayout(accessToken, created.id, purpose, {
              rows,
              responsiveBreakpointPx: 600,
            });
          }
        }
      } else {
        await updateObjectType(accessToken, editingId, {
          attributes: backendAttributes,
          ...rulePayload,
          allowedParentTypes: allowedParentTypesArray,
          icon: iconValue,
          kennzeichenFormat: kennzeichenFormatValue,
          kennzeichenDisplayOverride: kennzeichenDisplayOverrideValue,
          requiredSignatureLevel: requiredSignatureLevelValue,
          defaultRetentionDays: defaultRetentionDaysValue,
          deletionReasonRequiredOverride: deletionReasonRequiredOverrideValue,
          defaultArchiveAfterDays: defaultArchiveAfterDaysValue,
          archiveEncryptionEnabled,
          classificationLevel: classificationLevelValue,
          metadataMappings: mappingsValue,
          officeProperties: officeValue,
          einvoiceDefault: appliesTo === "document" && einvoiceDefault,
          preservation: appliesTo === "document" ? preservation : "off",
          ...(appliesTo === "folder" ? { requiresAktenplanUnit } : {}),
          structure: structureValue,
        });
      }
      resetForm();
      await reload();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : t(editingId === null ? "objectTypes.createError" : "objectTypes.updateError")
      );
    }
  }

  async function handleDelete(id: number) {
    if (!accessToken) return;
    try {
      await deleteObjectType(accessToken, id);
      if (editingId === id) resetForm();
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.deleteError"));
    }
  }

  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const fieldInput =
    "box-border rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg disabled:cursor-not-allowed disabled:opacity-60";
  const checkbox = "h-4 w-4 rounded border-border accent-accent";

  return (
    <>
      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}

      <section className="rounded-lg border border-border p-4 mb-6">
        <h2>{editingId === null ? t("objectTypes.newHeading") : t("objectTypes.editHeading")}</h2>
        <form
          aria-label={
            editingId === null ? t("objectTypes.formLabel") : t("objectTypes.editFormLabel")
          }
          onSubmit={handleSubmit}
        >
          <div className="form-grid">
            <label>
              {t("objectTypes.name")}
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                disabled={editingId !== null}
                required
                className={fieldInput}
              />
            </label>
            <label>
              {t("objectTypes.appliesTo")}
              <select
                value={appliesTo}
                onChange={(e) => setAppliesTo(e.target.value as "document" | "folder")}
                disabled={editingId !== null}
                className={fieldInput}
              >
                <option value="document">{t("objectTypes.appliesToDocument")}</option>
                <option value="folder">{t("objectTypes.appliesToFolder")}</option>
              </select>
            </label>
            {appliesTo === "folder" && (
              <>
                <label>
                  {t("objectTypes.aktenzeichenFormatLabel")}
                  <input
                    value={kennzeichenFormat}
                    onChange={(e) => setKennzeichenFormat(e.target.value)}
                    placeholder="{Aktenplankennzeichen}-{YYYY}/{Laufende_Nummer}"
                    className={fieldInput}
                  />
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    className={checkbox}
                    checked={requiresAktenplanUnit}
                    onChange={(e) => setRequiresAktenplanUnit(e.target.checked)}
                  />
                  {t("objectTypes.requiresAktenplanUnit")}
                </label>
              </>
            )}
            {appliesTo === "folder" && (
              <label>
                {t("objectTypes.iconLabel")}
                <select
                  value={icon}
                  onChange={(e) => setIcon(e.target.value)}
                  className={fieldInput}
                >
                  <option value="">{t("objectTypes.iconNone")}</option>
                  {ICON_OPTIONS.map((value) => (
                    <option key={value} value={value}>
                      {iconLabel(t, value)}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {appliesTo === "document" && (
              <>
                <label>
                  {t("objectTypes.kennzeichenFormatLabel")}
                  <input
                    value={kennzeichenFormat}
                    onChange={(e) => setKennzeichenFormat(e.target.value)}
                    placeholder="{YYYY}-{Laufende_Nummer}"
                    className={fieldInput}
                  />
                </label>
                <label>
                  {t("objectTypes.kennzeichenDisplayOverrideLabel")}
                  <select
                    value={kennzeichenDisplayOverride}
                    onChange={(e) =>
                      setKennzeichenDisplayOverride(e.target.value as "default" | "true" | "false")
                    }
                    className={fieldInput}
                  >
                    <option value="default">
                      {t("objectTypes.kennzeichenDisplayOverrideDefault")}
                    </option>
                    <option value="true">{t("objectTypes.kennzeichenDisplayOverrideShow")}</option>
                    <option value="false">{t("objectTypes.kennzeichenDisplayOverrideHide")}</option>
                  </select>
                </label>
                <label>
                  {t("objectTypes.requiredSignatureLevelLabel")}
                  <select
                    value={requiredSignatureLevel}
                    onChange={(e) =>
                      setRequiredSignatureLevel(e.target.value as "none" | "ses" | "aes" | "qes")
                    }
                    className={fieldInput}
                  >
                    <option value="none">{t("objectTypes.requiredSignatureLevelNone")}</option>
                    <option value="ses">{t("objectTypes.requiredSignatureLevelSes")}</option>
                    <option value="aes">{t("objectTypes.requiredSignatureLevelAes")}</option>
                    <option value="qes">{t("objectTypes.requiredSignatureLevelQes")}</option>
                  </select>
                </label>
              </>
            )}
          </div>
          {appliesTo === "document" && (
            <p className="text-sm opacity-80">{t("objectTypes.kennzeichenFormatHint")}</p>
          )}
          {appliesTo === "folder" && (
            <p className="text-sm opacity-80">{t("objectTypes.aktenzeichenFormatHint")}</p>
          )}

          <div className="form-grid">
            <label>
              {t("objectTypes.defaultRetentionDaysLabel")}
              <input
                type="number"
                min="0"
                value={defaultRetentionDays}
                onChange={(e) => setDefaultRetentionDays(e.target.value)}
                placeholder={t("objectTypes.defaultRetentionDaysPlaceholder")}
                className={fieldInput}
              />
            </label>
            <label>
              {t("objectTypes.deletionReasonRequiredOverrideLabel")}
              <select
                value={deletionReasonRequiredOverride}
                onChange={(e) =>
                  setDeletionReasonRequiredOverride(e.target.value as "default" | "true" | "false")
                }
                className={fieldInput}
              >
                <option value="default">
                  {t("objectTypes.deletionReasonRequiredOverrideDefault")}
                </option>
                <option value="true">
                  {t("objectTypes.deletionReasonRequiredOverrideRequired")}
                </option>
                <option value="false">
                  {t("objectTypes.deletionReasonRequiredOverrideOptional")}
                </option>
              </select>
            </label>
            <label>
              {t("objectTypes.defaultArchiveAfterDaysLabel")}
              <input
                type="number"
                min="0"
                value={defaultArchiveAfterDays}
                onChange={(e) => setDefaultArchiveAfterDays(e.target.value)}
                placeholder={t("objectTypes.defaultArchiveAfterDaysPlaceholder")}
                className={fieldInput}
              />
            </label>
            <label className="checkbox-label">
              <input
                type="checkbox"
                checked={archiveEncryptionEnabled}
                onChange={(e) => setArchiveEncryptionEnabled(e.target.checked)}
                className={checkbox}
              />
              {t("objectTypes.archiveEncryptionEnabledLabel")}
            </label>
            {appliesTo === "document" && (
              <label>
                {t("objectTypes.classificationLevelLabel")}
                <select
                  value={classificationLevel}
                  onChange={(e) =>
                    setClassificationLevel(e.target.value as ClassificationLevel | "")
                  }
                  className={fieldInput}
                >
                  <option value="">{t("objectTypes.classificationLevelNone")}</option>
                  {CLASSIFICATION_LEVELS.map((level) => (
                    <option key={level} value={level}>
                      {level}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
          {appliesTo === "document" && (
            <p className="text-sm opacity-80">{t("objectTypes.classificationLevelHint")}</p>
          )}

          <h3>{t("objectTypes.attributesHeading")}</h3>
          {attributes.length === 0 && (
            <p className="italic opacity-70">{t("objectTypes.noAttributes")}</p>
          )}
          {attributes.map((attribute, index) => (
            <div className="attribute-row" key={index}>
              <div className="form-grid">
                <label>
                  {t("objectTypes.attributeName")}
                  <input
                    value={attribute.name}
                    onChange={(e) => updateAttribute(index, { name: e.target.value })}
                    required
                    className={fieldInput}
                  />
                </label>
                {editingId === null && (
                  <label>
                    {t("objectTypes.attributeLabel")}
                    <input
                      value={attribute.label}
                      onChange={(e) => updateAttribute(index, { label: e.target.value })}
                      placeholder={attribute.name}
                      className={fieldInput}
                    />
                  </label>
                )}
                <label>
                  {t("objectTypes.attributeType")}
                  <select
                    value={attribute.type}
                    onChange={(e) =>
                      updateAttribute(index, { type: e.target.value as AttributeType })
                    }
                    className={fieldInput}
                  >
                    {ATTRIBUTE_TYPES.map((type) => (
                      <option key={type} value={type}>
                        {t(`objectTypes.attributeTypes.${type}`)}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="checkbox-label">
                  <input
                    type="checkbox"
                    checked={attribute.required && !attribute.computed}
                    disabled={attribute.computed}
                    onChange={(e) => updateAttribute(index, { required: e.target.checked })}
                    className={checkbox}
                  />
                  {t("objectTypes.attributeRequired")}
                </label>
                <label className="checkbox-label" title={t("objectTypes.computed.toggleHint")}>
                  <input
                    type="checkbox"
                    checked={attribute.computed}
                    onChange={(e) => updateAttribute(index, { computed: e.target.checked })}
                    className={checkbox}
                  />
                  {t("objectTypes.computed.toggle")}
                </label>
                <label className="checkbox-label">
                  <input
                    type="checkbox"
                    checked={attribute.personalData}
                    onChange={(e) => updateAttribute(index, { personalData: e.target.checked })}
                    className={checkbox}
                  />
                  {t("objectTypes.attributePersonalData")}
                </label>
                {attribute.type === "string" && (
                  <label>
                    {t("objectTypes.attributePattern")}
                    <input
                      value={attribute.pattern}
                      onChange={(e) => updateAttribute(index, { pattern: e.target.value })}
                      className={fieldInput}
                    />
                  </label>
                )}
                {(attribute.type === "decimal" || attribute.type === "integer") && (
                  <>
                    <label>
                      {t("objectTypes.attributeMin")}
                      <input
                        type="number"
                        value={attribute.min}
                        onChange={(e) => updateAttribute(index, { min: e.target.value })}
                        className={fieldInput}
                      />
                    </label>
                    <label>
                      {t("objectTypes.attributeMax")}
                      <input
                        type="number"
                        value={attribute.max}
                        onChange={(e) => updateAttribute(index, { max: e.target.value })}
                        className={fieldInput}
                      />
                    </label>
                  </>
                )}
                {attribute.type === "choice" && (
                  <>
                    <label>
                      {t("objectTypes.attributeValueList")}
                      <select
                        value={attribute.valueList}
                        onChange={(e) => updateAttribute(index, { valueList: e.target.value })}
                        className={fieldInput}
                      >
                        <option value="">{t("objectTypes.attributeValueListUnset")}</option>
                        {valueLists.map((list) => (
                          <option key={list.name} value={list.name}>
                            {list.name} ({list.active_entries})
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={attribute.multiple}
                        onChange={(e) => updateAttribute(index, { multiple: e.target.checked })}
                      />
                      {t("objectTypes.attributeMultiple")}
                    </label>
                  </>
                )}
                {attribute.type === "reference" && (
                  <label>
                    {t("objectTypes.attributeReferenceTarget")}
                    <select
                      value={attribute.referenceTarget}
                      onChange={(e) =>
                        updateAttribute(index, {
                          referenceTarget: e.target.value as AttributeDraft["referenceTarget"],
                        })
                      }
                      className={fieldInput}
                    >
                      <option value="">{t("objectTypes.attributeReferenceTargetUnset")}</option>
                      <option value="document">
                        {t("objectTypes.attributeReferenceTargetDocument")}
                      </option>
                      <option value="folder">
                        {t("objectTypes.attributeReferenceTargetFolder")}
                      </option>
                    </select>
                  </label>
                )}
              </div>
              {attribute.computed && (
                <ComputedAttributeField
                  name={attribute.name}
                  type={attribute.type}
                  expression={attribute.expression}
                  attributes={attributes
                    .filter((a) => a.name.trim())
                    .map((a) => toBackendAttribute(a))}
                  onChange={(expression) => updateAttribute(index, { expression })}
                  fieldInput={fieldInput}
                  secondaryBtn={secondaryBtn}
                />
              )}
              <button
                type="button"
                onClick={() => removeAttribute(index)}
                className={`${secondaryBtn} mt-2`}
              >
                {t("objectTypes.removeAttribute")}
              </button>
            </div>
          ))}
          <button type="button" onClick={addAttribute} className={secondaryBtn}>
            {t("objectTypes.addAttribute")}
          </button>

          <ObjectTypeRules
            rules={rules}
            onChange={setRules}
            attributeNames={attributes.map((a) => a.name.trim()).filter(Boolean)}
            fieldInput={fieldInput}
            secondaryBtn={secondaryBtn}
            checkbox={checkbox}
          />

          {appliesTo === "document" && (
            <ObjectTypeMetadataMappings
              mappings={metadataMappings}
              onChange={setMetadataMappings}
              attributes={attributes.map((a) => ({ name: a.name.trim(), type: a.type }))}
              fieldInput={fieldInput}
              secondaryBtn={secondaryBtn}
            />
          )}

          {appliesTo === "document" && (
            <ObjectTypeOfficeProperties
              entries={officeProperties}
              onChange={setOfficeProperties}
              attributeNames={attributes.map((a) => a.name.trim()).filter(Boolean)}
              fieldInput={fieldInput}
              secondaryBtn={secondaryBtn}
            />
          )}

          {appliesTo === "document" && (
            <div className="mt-3">
              <label className="checkbox-label">
                <input
                  type="checkbox"
                  checked={einvoiceDefault}
                  onChange={(e) => setEinvoiceDefault(e.target.checked)}
                  className={checkbox}
                />
                {t("objectTypes.einvoiceDefault.label")}
              </label>
              <p className="m-0 mt-1 text-sm opacity-80">{t("objectTypes.einvoiceDefault.hint")}</p>
            </div>
          )}

          {appliesTo === "document" && (
            <div className="mt-3">
              <label className="flex flex-col gap-1 text-sm">
                {t("objectTypes.preservation.label")}
                <select
                  value={preservation}
                  onChange={(e) => setPreservation(e.target.value as PreservationMode)}
                  className={`${fieldInput} max-w-md`}
                >
                  {(["off", "on_registration", "on_close", "manual"] as const).map((mode) => (
                    <option key={mode} value={mode}>
                      {t(`objectTypes.preservation.modes.${mode}`)}
                    </option>
                  ))}
                </select>
              </label>
              <p className="m-0 mt-1 text-sm opacity-80">{t("objectTypes.preservation.hint")}</p>
            </div>
          )}

          {appliesTo === "folder" && (
            <ObjectTypeStructureFields
              fields={structure}
              onChange={setStructure}
              folderClassNames={objectTypes
                .filter((ot) => ot.applies_to === "folder")
                .map((ot) => ot.name)}
              documentTypeNames={objectTypes
                .filter((ot) => ot.applies_to === "document")
                .map((ot) => ot.name)}
              fieldInput={fieldInput}
              checkbox={checkbox}
            />
          )}

          <h3>{t("objectTypes.allowedParentTypesLabel")}</h3>
          <p className="text-sm opacity-80">{t("objectTypes.allowedParentTypesHint")}</p>
          <div className="checkbox-group">
            <label>
              <input
                type="checkbox"
                checked={allowedParentTypes.has(ROOT_PARENT_TYPE)}
                onChange={() => toggleAllowedParentType(ROOT_PARENT_TYPE)}
                className={checkbox}
              />
              {t("objectTypes.allowedParentTypesRootOption")}
            </label>
            {folderTypeNames.map((typeName) => (
              <label key={typeName}>
                <input
                  type="checkbox"
                  checked={allowedParentTypes.has(typeName)}
                  onChange={() => toggleAllowedParentType(typeName)}
                  className={checkbox}
                />
                {typeName}
              </label>
            ))}
          </div>

          <div className="flex gap-3 mt-4 border-t border-border pt-4">
            <button type="submit" className={primaryBtn}>
              {editingId === null ? t("common.create") : t("objectTypes.save")}
            </button>
            {editingId !== null && (
              <button type="button" onClick={resetForm} className={secondaryBtn}>
                {t("objectTypes.cancelEdit")}
              </button>
            )}
          </div>
        </form>
      </section>

      <BoundedList
        label={t("nav.objectTypes")}
        total={objectTypes.length}
        shown={typeFilter.filtered.length}
        query={typeFilter.query}
        onQueryChange={typeFilter.setQuery}
      >
        <table className="data-table">
          <thead>
            <tr>
              <th>{t("objectTypes.nameColumn")}</th>
              <th>{t("objectTypes.appliesToColumn")}</th>
              <th>{t("objectTypes.attributesColumn")}</th>
              <th>{t("objectTypes.iconColumn")}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {typeFilter.filtered.map((ot) => (
              <tr key={ot.id}>
                <td>{ot.name}</td>
                <td>{ot.applies_to}</td>
                <td>{ot.attributes.length}</td>
                <td>{ot.icon ? iconLabel(t, ot.icon) : "—"}</td>
                <td className="flex gap-3">
                  <button type="button" onClick={() => startEdit(ot)} className={secondaryBtn}>
                    {t("objectTypes.edit")}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDelete(ot.id)}
                    className={secondaryBtn}
                  >
                    {t("common.delete")}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </BoundedList>
      {objectTypes.length === 0 && <p className="italic opacity-70">{t("objectTypes.empty")}</p>}
    </>
  );
}
