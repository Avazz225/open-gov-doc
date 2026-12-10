"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import { EmptyState } from "./EmptyStateIllustration";
import { ChoiceField, type ChoiceValue } from "./ChoiceField";
import { ContactField } from "./ContactField";
import { ParticipantsSection } from "./ParticipantsSection";
import { PaperSection } from "./PaperSection";
import { OfficeProposalPanel } from "./OfficeProposalPanel";
import {
  ApiError,
  type DocumentSummary,
  type LayoutData,
  type ObjectType,
  getObjectType,
  getObjectTypeLayout,
  promoteDocument,
  registerDocument,
  updateDocumentMetadata,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { KENNZEICHEN_ATTRIBUTE } from "@/lib/kennzeichen";
import { ClassificationPanel } from "./ClassificationPanel";
import { ProvenancePanel } from "./ProvenancePanel";
import { DerivedDocumentsPanel } from "./DerivedDocumentsPanel";
import { EinvoicePanel } from "./EinvoicePanel";
import { ComputedField } from "./ComputedField";
import { useComputedPreview } from "@/lib/computed";
import { LayoutFormFields } from "./LayoutFormFields";
import { RecordsQuarantinePanel } from "./RecordsQuarantinePanel";
import { RetentionPanel } from "./RetentionPanel";
import { SignaturesPanel } from "./SignaturesPanel";
import { PreservationPanel } from "./PreservationPanel";

// Must match the document-service setting `kennzeichen_admin_role` (default,
// P5e-S2) - only principals with this role may change an already-assigned
// reference number, everyone else sees it read-only.
const KENNZEICHEN_ADMIN_ROLE = "dms-admin";

function attributeInputType(attrType: string | undefined): string {
  if (attrType === "integer" || attrType === "decimal") return "number";
  if (attrType === "date") return "date";
  return "text";
}

// Lower-left column of the 3-column layout (user feedback after P4-S3, 8):
// metadata of the document selected via the tabs. Since P5b-S4 the
// attribute form fields are no longer hardwired (one field per row in
// attribute order), but arranged via the object type's "display" form
// layout (2.2b) - `LayoutFormFields` renders the row/column grid,
// `objectType.attributes` still supplies the type (for the input field
// type) and value range. Without an object type, only the title remains
// editable. Saves via the `PATCH /documents/{id}` endpoint (document
// service) available since P4-S4.
export function MetadataPanel({
  document: activeDocument,
  onSaved,
  onSigned,
}: {
  document: DocumentSummary | null;
  onSaved: (updated: DocumentSummary) => void;
  onSigned?: (documentId: string) => void;
}) {
  const { accessToken, user } = useAuth();
  const { t } = useI18n();
  const isKennzeichenAdmin = Boolean(user?.realm_roles.includes(KENNZEICHEN_ADMIN_ROLE));
  const [objectType, setObjectType] = useState<ObjectType | null>(null);
  const [layout, setLayout] = useState<LayoutData | null>(null);
  const [title, setTitle] = useState("");
  const [values, setValues] = useState<Record<string, ChoiceValue>>({});
  const [error, setError] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [isRegistering, setIsRegistering] = useState(false);
  const [isPromoting, setIsPromoting] = useState(false);
  const [promoteTargetFolderId, setPromoteTargetFolderId] = useState("");
  // Computed attributes (P102-S4, ADR 0276): recomputed while typing.
  const computedPreview = useComputedPreview(accessToken, objectType, values);

  useEffect(() => {
    setError(null);
    setObjectType(null);
    setLayout(null);
    if (!activeDocument) {
      setTitle("");
      setValues({});
      return;
    }
    setTitle(activeDocument.title);
    setValues(
      Object.fromEntries(
        // A multiple choice (P108-S3) stays a list of keys.
        Object.entries(activeDocument.attributes).map(([key, value]) => [
          key,
          Array.isArray(value) ? value.map(String) : String(value),
        ])
      )
    );
    if (activeDocument.object_type_id !== null && accessToken) {
      const objectTypeId = activeDocument.object_type_id;
      Promise.all([
        getObjectType(accessToken, objectTypeId),
        getObjectTypeLayout(accessToken, objectTypeId, "display"),
      ])
        .then(([fetchedObjectType, fetchedLayout]) => {
          setObjectType(fetchedObjectType);
          setLayout(fetchedLayout);
        })
        .catch(() => setError(t("metadata.loadObjectTypeError")));
    }
  }, [activeDocument, accessToken, t]);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!accessToken || !activeDocument) return;
    setError(null);
    setIsSaving(true);
    try {
      const updated = await updateDocumentMetadata(accessToken, activeDocument.id, {
        title,
        attributes: values,
      });
      onSaved(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("metadata.saveError"));
    } finally {
      setIsSaving(false);
    }
  }

  if (!activeDocument) {
    return (
      <section className="metadata-panel" aria-label={t("metadata.paneLabel")}>
        {/* P83-S4: the same centered empty state as the preview pane above
            it, without a picture (one illustrated empty state per screen) */}
        <EmptyState>
          <p className="italic opacity-70">{t("metadata.noSelection")}</p>
        </EmptyState>
      </section>
    );
  }

  const isDraft = activeDocument.registered_at === null;

  async function handleRegister() {
    if (!accessToken || !activeDocument) return;
    setError(null);
    setIsRegistering(true);
    try {
      const registered = await registerDocument(accessToken, activeDocument.id);
      onSaved(registered);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("metadata.registerError"));
    } finally {
      setIsRegistering(false);
    }
  }

  // Work tray promotion (14.2, post-roadmap phase 31 session 7, ADR 0118) -
  // register plus an optional move to a real destination folder in one
  // step. A blank target folder ID behaves exactly like `handleRegister`
  // above (the backend endpoint itself treats an omitted target the same
  // way) - kept as a separate action rather than replacing "Register"
  // entirely, since promotion (implying "take this out of the informal
  // work tray") is a materially different intent from simply assigning a
  // reference number in place.
  async function handlePromote() {
    if (!accessToken || !activeDocument) return;
    setError(null);
    setIsPromoting(true);
    try {
      const promoted = await promoteDocument(accessToken, activeDocument.id, {
        targetFolderId: promoteTargetFolderId.trim() || null,
      });
      setPromoteTargetFolderId("");
      onSaved(promoted);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("metadata.promoteError"));
    } finally {
      setIsPromoting(false);
    }
  }

  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const fieldInput =
    "box-border w-full rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg disabled:cursor-not-allowed disabled:opacity-60";

  return (
    <section className="metadata-panel" aria-label={t("metadata.paneLabel")}>
      <h2 className="m-0 mb-3 text-base">{t("metadata.heading")}</h2>

      {isDraft && (
        <div className="draft-banner">
          <span className="badge draft">{t("metadata.draftBadge")}</span>
          <p className="text-sm opacity-80">{t("metadata.draftHint")}</p>
          <button
            type="button"
            onClick={handleRegister}
            disabled={isRegistering}
            className={primaryBtn}
          >
            {isRegistering ? t("metadata.registering") : t("metadata.registerAction")}
          </button>

          <label className="w-full">
            {t("metadata.promoteTargetFolderLabel")}
            <input
              value={promoteTargetFolderId}
              onChange={(e) => setPromoteTargetFolderId(e.target.value)}
              placeholder={t("metadata.promoteTargetFolderPlaceholder")}
              className={fieldInput}
            />
          </label>
          <button
            type="button"
            onClick={handlePromote}
            disabled={isPromoting}
            className={secondaryBtn}
          >
            {isPromoting ? t("metadata.promoting") : t("metadata.promoteAction")}
          </button>
        </div>
      )}

      {/* Office properties of a checked-in file (P108-S7b): a proposal to confirm. */}
      <OfficeProposalPanel token={accessToken} document={activeDocument} onApplied={onSaved} />
      <form aria-label={t("metadata.formLabel")} onSubmit={handleSubmit}>
        <label>
          {t("metadata.titleLabel")}
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            required
            className={fieldInput}
          />
        </label>

        {KENNZEICHEN_ATTRIBUTE in activeDocument.attributes && (
          <label>
            {t("metadata.kennzeichenLabel")}
            <input
              value={String(values[KENNZEICHEN_ATTRIBUTE] ?? "")}
              readOnly={!isKennzeichenAdmin}
              disabled={!isKennzeichenAdmin}
              onChange={(e) =>
                setValues((prev) => ({ ...prev, [KENNZEICHEN_ATTRIBUTE]: e.target.value }))
              }
              className={fieldInput}
            />
          </label>
        )}
        {KENNZEICHEN_ATTRIBUTE in activeDocument.attributes && !isKennzeichenAdmin && (
          <p className="text-sm opacity-80">{t("metadata.kennzeichenReadOnlyHint")}</p>
        )}

        {objectType && layout ? (
          <LayoutFormFields
            layout={layout}
            renderField={(field) => {
              const attribute = objectType.attributes.find((a) => a.name === field.attribute);
              if (typeof attribute?.computed === "string") {
                return (
                  <ComputedField
                    label={field.label}
                    value={
                      computedPreview
                        ? computedPreview[field.attribute]
                        : activeDocument.attributes[field.attribute]
                    }
                    expression={attribute.computed}
                    type={attribute.type}
                    fieldInput={fieldInput}
                  />
                );
              }
              if (attribute?.type === "contact") {
                return (
                  <ContactField
                    token={accessToken}
                    attribute={attribute}
                    label={field.label}
                    required={field.required}
                    value={values[field.attribute]}
                    onChange={(value) =>
                      setValues((prev) => ({ ...prev, [field.attribute]: value }))
                    }
                    fieldInput={fieldInput}
                  />
                );
              }
              if (attribute?.type === "choice") {
                return (
                  <ChoiceField
                    token={accessToken}
                    attribute={attribute}
                    label={field.label}
                    required={field.required}
                    value={values[field.attribute]}
                    onChange={(value) =>
                      setValues((prev) => ({ ...prev, [field.attribute]: value }))
                    }
                    fieldInput={fieldInput}
                  />
                );
              }
              return (
                <label>
                  {field.label}
                  {field.required ? " *" : ""}
                  <input
                    type={attributeInputType(attribute?.type)}
                    value={String(values[field.attribute] ?? "")}
                    required={field.required}
                    onChange={(e) =>
                      setValues((prev) => ({ ...prev, [field.attribute]: e.target.value }))
                    }
                    className={fieldInput}
                  />
                </label>
              );
            }}
          />
        ) : activeDocument.object_type_id === null ? (
          <p className="italic opacity-70">{t("metadata.noObjectType")}</p>
        ) : null}

        {error && (
          <p className="text-danger" role="alert">
            {error}
          </p>
        )}

        <button type="submit" disabled={isSaving} className={primaryBtn}>
          {isSaving ? t("metadata.saving") : t("common.save")}
        </button>
      </form>

      <PaperSection
        key={activeDocument.id}
        token={accessToken}
        document={activeDocument}
        onChanged={onSaved}
      />
      <ParticipantsSection token={accessToken} targetKind="document" targetId={activeDocument.id} />
      <ProvenancePanel document={activeDocument} />
      <EinvoicePanel document={activeDocument} />
      <SignaturesPanel document={activeDocument} onSigned={onSigned} />
      <PreservationPanel document={activeDocument} />
      <RetentionPanel document={activeDocument} />
      <ClassificationPanel document={activeDocument} onChanged={onSaved} />
      <RecordsQuarantinePanel document={activeDocument} />
      <DerivedDocumentsPanel document={activeDocument} />
    </section>
  );
}
