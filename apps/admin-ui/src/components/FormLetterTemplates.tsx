"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  type FormLetterCandidate,
  type FormLetterScope,
  type FormLetterTemplate,
  type FormLetterTemplateInput,
  type ObjectType,
  deleteFormLetterTemplate,
  getFormLetterTemplateFields,
  listFormLetterCandidates,
  listFormLetterTemplates,
  listObjectTypes,
  saveFormLetterTemplate,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

// Form-letter templates (P102-S6, ADR 0277): a template is an ordinary
// DOCX/ODT document (usually in the root folder „Vorlagen"); this page
// registers it - where it may be used, the title of its letters, the default
// output - and shows the fields it reads, so a typo in a placeholder shows
// before anyone writes a letter with it.

const SCOPES: FormLetterScope[] = ["document", "folder", "case"];

function emptyForm(): FormLetterTemplateInput {
  return {
    name: "",
    description: "",
    template_document_id: "",
    scopes: ["document", "folder"],
    title_pattern: "",
    output_default: "pdf",
    result_object_type_id: null,
    active: true,
  };
}

export function FormLetterTemplates() {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [templates, setTemplates] = useState<FormLetterTemplate[] | null>(null);
  const [candidates, setCandidates] = useState<FormLetterCandidate[]>([]);
  const [documentTypes, setDocumentTypes] = useState<ObjectType[]>([]);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [form, setForm] = useState<FormLetterTemplateInput>(emptyForm());
  const [otherId, setOtherId] = useState("");
  const [fields, setFields] = useState<Record<string, { fields: string[]; error: string | null }>>(
    {}
  );
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [savedName, setSavedName] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!accessToken) return;
    try {
      const [loaded, found, types] = await Promise.all([
        listFormLetterTemplates(accessToken),
        listFormLetterCandidates(accessToken).catch(() => []),
        listObjectTypes(accessToken).catch(() => []),
      ]);
      setTemplates(loaded);
      setCandidates(found);
      setDocumentTypes(types.filter((ot) => ot.applies_to === "document"));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("formLetters.loadError"));
    }
  }, [accessToken, t]);

  useEffect(() => {
    void reload();
  }, [reload]);

  async function loadFields(templateId: string) {
    if (!accessToken) return;
    try {
      const result = await getFormLetterTemplateFields(accessToken, templateId);
      setFields((prev) => ({ ...prev, [templateId]: result }));
    } catch (err) {
      setFields((prev) => ({
        ...prev,
        [templateId]: {
          fields: [],
          error: err instanceof ApiError ? err.message : t("formLetters.fieldsError"),
        },
      }));
    }
  }

  // The fields of every template, once the list is there: a broken template
  // shows its problem in the list itself.
  useEffect(() => {
    for (const template of templates ?? []) {
      if (!(template.id in fields)) void loadFields(template.id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [templates]);

  function startEdit(template: FormLetterTemplate) {
    setEditingId(template.id);
    setSavedName(null);
    setError(null);
    setForm({
      name: template.name,
      description: template.description,
      template_document_id: template.template_document_id,
      scopes: template.scopes,
      title_pattern: template.title_pattern,
      output_default: template.output_default,
      result_object_type_id: template.result_object_type_id,
      active: template.active,
    });
    const known = candidates.some((c) => c.id === template.template_document_id);
    setOtherId(known ? "" : template.template_document_id);
  }

  function reset() {
    setEditingId(null);
    setForm(emptyForm());
    setOtherId("");
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!accessToken) return;
    setError(null);
    setSavedName(null);
    const documentId = otherId.trim() || form.template_document_id;
    if (!documentId) {
      setError(t("formLetters.documentRequired"));
      return;
    }
    if (form.scopes.length === 0) {
      setError(t("formLetters.scopeRequired"));
      return;
    }
    setSaving(true);
    try {
      const saved = await saveFormLetterTemplate(
        accessToken,
        { ...form, template_document_id: documentId },
        editingId ?? undefined
      );
      setSavedName(saved.name);
      reset();
      setFields((prev) => {
        const next = { ...prev };
        delete next[saved.id];
        return next;
      });
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("formLetters.saveError"));
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(template: FormLetterTemplate) {
    if (!accessToken || !window.confirm(t("formLetters.deleteConfirm", { name: template.name }))) {
      return;
    }
    try {
      await deleteFormLetterTemplate(accessToken, template.id);
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("formLetters.saveError"));
    }
  }

  function toggleScope(scope: FormLetterScope) {
    setForm((prev) => ({
      ...prev,
      scopes: prev.scopes.includes(scope)
        ? prev.scopes.filter((s) => s !== scope)
        : [...prev.scopes, scope],
    }));
  }

  const primaryBtn =
    "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const secondaryBtn =
    "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
  const fieldInput =
    "box-border w-full rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";
  const checkbox = "h-4 w-4 rounded border-border accent-accent";

  return (
    <div className="form-letter-admin">
      <section aria-labelledby="form-letter-list-heading">
        <h2 id="form-letter-list-heading">{t("formLetters.listHeading")}</h2>
        {templates === null && !error && <p className="italic opacity-70">{t("common.loading")}</p>}
        {templates?.length === 0 && <p className="italic opacity-70">{t("formLetters.none")}</p>}
        {templates && templates.length > 0 && (
          <div className="form-letter-table">
            <table className="data-table">
              <thead>
                <tr>
                  <th>{t("formLetters.name")}</th>
                  <th>{t("formLetters.document")}</th>
                  <th>{t("formLetters.scopes")}</th>
                  <th>{t("formLetters.fields")}</th>
                  <th>{t("formLetters.state")}</th>
                  <th>
                    <span className="sr-only">{t("formLetters.actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {templates.map((template) => {
                  const info = fields[template.id];
                  return (
                    <tr key={template.id}>
                      <td>
                        <strong>{template.name}</strong>
                        {template.description && (
                          <div className="text-xs opacity-70">{template.description}</div>
                        )}
                      </td>
                      <td>{template.template_title ?? template.template_document_id}</td>
                      <td>{template.scopes.map((s) => t(`formLetters.scope.${s}`)).join(", ")}</td>
                      <td>
                        {!info && <span className="opacity-60">…</span>}
                        {info?.error && (
                          <span className="text-danger" role="alert">
                            {info.error}
                          </span>
                        )}
                        {info && !info.error && (
                          <span className="form-letter-fields">
                            {info.fields.map((f) => (
                              <code key={f}>{f}</code>
                            ))}
                          </span>
                        )}
                      </td>
                      <td>
                        <span className={`badge${template.active ? " ok" : ""}`}>
                          {template.active ? t("formLetters.active") : t("formLetters.inactive")}
                        </span>
                      </td>
                      <td className="whitespace-nowrap">
                        <button
                          type="button"
                          className={secondaryBtn}
                          onClick={() => startEdit(template)}
                        >
                          {t("formLetters.edit")}
                        </button>{" "}
                        <button
                          type="button"
                          className={secondaryBtn}
                          onClick={() => handleDelete(template)}
                        >
                          {t("common.delete")}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <form
        className="form-letter-form"
        aria-label={editingId ? t("formLetters.editFormLabel") : t("formLetters.formLabel")}
        onSubmit={handleSubmit}
      >
        <h2>{editingId ? t("formLetters.editHeading") : t("formLetters.newHeading")}</h2>
        <div className="form-grid">
          <label>
            {t("formLetters.name")}
            <input
              className={fieldInput}
              value={form.name}
              required
              maxLength={256}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          </label>
          <label>
            {t("formLetters.output")}
            <select
              className={fieldInput}
              value={form.output_default}
              onChange={(e) =>
                setForm({ ...form, output_default: e.target.value as "pdf" | "docx" })
              }
            >
              <option value="pdf">PDF</option>
              <option value="docx">DOCX</option>
            </select>
          </label>
          <label>
            {t("formLetters.resultType")}
            <select
              className={fieldInput}
              value={form.result_object_type_id ?? ""}
              onChange={(e) =>
                setForm({
                  ...form,
                  result_object_type_id: e.target.value ? Number(e.target.value) : null,
                })
              }
            >
              <option value="">{t("formLetters.resultTypeNone")}</option>
              {documentTypes.map((ot) => (
                <option key={ot.id} value={ot.id}>
                  {ot.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="form-letter-doc-row">
          <label>
            {t("formLetters.document")}
            <select
              className={fieldInput}
              value={otherId ? "" : form.template_document_id}
              onChange={(e) => {
                setForm({ ...form, template_document_id: e.target.value });
                setOtherId("");
              }}
            >
              <option value="">{t("formLetters.documentChoose")}</option>
              {candidates.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.title} ({c.filename})
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("formLetters.otherDocument")}
            <input
              className={fieldInput}
              value={otherId}
              placeholder={t("formLetters.otherDocumentPlaceholder")}
              onChange={(e) => setOtherId(e.target.value)}
            />
          </label>
        </div>
        <label className="block">
          {t("formLetters.titlePattern")}
          <input
            className={fieldInput}
            value={form.title_pattern}
            maxLength={512}
            placeholder={t("formLetters.titlePatternPlaceholder")}
            onChange={(e) => setForm({ ...form, title_pattern: e.target.value })}
          />
        </label>
        {candidates.length === 0 && (
          <p className="text-sm opacity-70">{t("formLetters.noCandidates")}</p>
        )}
        <label className="block">
          {t("formLetters.description")}
          <textarea
            className={fieldInput}
            rows={2}
            maxLength={2000}
            value={form.description}
            onChange={(e) => setForm({ ...form, description: e.target.value })}
          />
        </label>
        <fieldset className="form-letter-scopes">
          <legend>{t("formLetters.scopes")}</legend>
          {SCOPES.map((scope) => (
            <label key={scope} className="checkbox-label">
              <input
                type="checkbox"
                className={checkbox}
                checked={form.scopes.includes(scope)}
                onChange={() => toggleScope(scope)}
              />
              {t(`formLetters.scope.${scope}`)}
            </label>
          ))}
          <label className="checkbox-label">
            <input
              type="checkbox"
              className={checkbox}
              checked={form.active}
              onChange={(e) => setForm({ ...form, active: e.target.checked })}
            />
            {t("formLetters.activeLabel")}
          </label>
        </fieldset>
        {error && (
          <p className="text-danger" role="alert">
            {error}
          </p>
        )}
        {savedName && (
          <p className="text-sm" role="status">
            {t("formLetters.saved", { name: savedName })}
          </p>
        )}
        <div className="flex gap-2">
          <button type="submit" className={primaryBtn} disabled={saving}>
            {editingId ? t("common.save") : t("formLetters.create")}
          </button>
          {editingId && (
            <button type="button" className={secondaryBtn} onClick={reset}>
              {t("common.cancel")}
            </button>
          )}
        </div>
      </form>

      <details className="form-letter-help">
        <summary>{t("formLetters.helpSummary")}</summary>
        <ul>
          <li>
            <code>{"{{ Aktenzeichen }}"}</code> – {t("formLetters.helpField")}
          </li>
          <li>
            <code>{"{{ kontext.name }}"}</code>, <code>{"{{ heute }}"}</code>,{" "}
            <code>{"{{ ersteller }}"}</code> – {t("formLetters.helpBuiltins")}
          </li>
          <li>
            <code>{"{{ Betrag | betrag }}"}</code>, <code>{"{{ Datum | datum }}"}</code> –{" "}
            {t("formLetters.helpFilters")}
          </li>
          <li>
            <code>{"{% if Dringend %}…{% endif %}"}</code> – {t("formLetters.helpIf")}
          </li>
          <li>
            <code>{"{%p if Unterlagen %}"}</code> … <code>{"{%p endif %}"}</code> –{" "}
            {t("formLetters.helpParagraph")}
          </li>
          <li>
            <code>{"{%tr for p in Positionen %}"}</code> … <code>{"{%tr endfor %}"}</code> –{" "}
            {t("formLetters.helpRows")}
          </li>
        </ul>
        <p className="m-0">{t("formLetters.helpSeries")}</p>
      </details>
    </div>
  );
}
