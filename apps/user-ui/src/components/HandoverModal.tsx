"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";
import {
  ApiError,
  getHandover,
  listHandoverTargets,
  requestHandover,
  type HandoverKind,
  type HandoverTarget,
  type HandoverTransfer,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { ModalDialog } from "./ModalDialog";

// „An Fachverfahren übergeben“ (P105-S35, ADR 0287 Decision 6): the user
// picks a target and what goes along (original, PDF, metadata); for a case
// they may record a change of responsibility. The transfer runs in the
// background; the dialog follows it until it is sent or failed.

const POLL_MS = 1000;

export interface HandoverContext {
  kind: HandoverKind;
  id: string;
  name: string;
}

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const secondaryBtn =
  "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const fieldInput =
  "box-border w-full rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";

export function HandoverModal({
  context,
  onClose,
  onDone,
}: {
  context: HandoverContext;
  onClose: () => void;
  onDone?: () => void;
}) {
  const { accessToken } = useAuth();
  const { t } = useI18n();
  const [targets, setTargets] = useState<HandoverTarget[] | null>(null);
  const [targetId, setTargetId] = useState("");
  const [original, setOriginal] = useState(true);
  const [pdf, setPdf] = useState(false);
  const [metadata, setMetadata] = useState(true);
  const [responsibility, setResponsibility] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [transfer, setTransfer] = useState<HandoverTransfer | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (!accessToken) return;
    let cancelled = false;
    listHandoverTargets(accessToken, context.kind, context.id)
      .then((found) => {
        if (cancelled) return;
        setTargets(found);
        if (found.length === 1) setTargetId(found[0].id);
      })
      .catch((err) => {
        if (cancelled) return;
        setTargets([]);
        setError(err instanceof ApiError ? err.message : t("handover.loadError"));
      });
    return () => {
      cancelled = true;
    };
  }, [accessToken, context.kind, context.id, t]);

  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
    },
    []
  );

  function follow(id: string) {
    if (!accessToken) return;
    timer.current = setTimeout(async () => {
      try {
        const current = await getHandover(accessToken, id);
        setTransfer(current);
        if (current.status === "pending") follow(id);
        else onDone?.();
      } catch {
        follow(id);
      }
    }, POLL_MS);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!accessToken) return;
    if (!targetId) {
      setError(t("handover.targetRequired"));
      return;
    }
    if (!original && !pdf && !metadata) {
      setError(t("handover.contentRequired"));
      return;
    }
    if (responsibility && !note.trim()) {
      setError(t("handover.noteRequired"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const started = await requestHandover(accessToken, {
        target_id: targetId,
        kind: context.kind,
        id: context.id,
        include_original: original,
        include_pdf: pdf,
        include_metadata: metadata,
        responsibility_note: responsibility ? note.trim() : null,
      });
      setTransfer(started);
      follow(started.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("handover.loadError"));
    } finally {
      setBusy(false);
    }
  }

  const title = t("handover.title", { name: context.name });
  const finished = transfer && transfer.status !== "pending";

  return (
    <ModalDialog label={title} onClose={onClose}>
      <div className="modal-header">
        <h2 className="m-0 text-base">{title}</h2>
        <button
          type="button"
          className="modal-close"
          aria-label={t("upload.close")}
          onClick={onClose}
        >
          ×
        </button>
      </div>
      {error && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}
      {transfer ? (
        <div className="flex flex-col gap-2" role="status">
          <p className="m-0">
            {t(`handover.status.${transfer.status}`, { target: transfer.target_name })}
          </p>
          {transfer.status === "acknowledged" && transfer.acknowledgement && (
            <p className="m-0 text-sm">
              {t("handover.reference", { reference: transfer.acknowledgement })}
            </p>
          )}
          {transfer.status === "failed" && transfer.error && (
            <p className="m-0 text-sm text-danger">{transfer.error}</p>
          )}
          {transfer.documents.length > 0 && (
            <p className="m-0 text-sm">
              {t("handover.documentCount", { count: transfer.documents.length })}
            </p>
          )}
          {transfer.skipped_count > 0 && (
            <p className="m-0 text-sm">
              {t("handover.skipped", { count: transfer.skipped_count })}
            </p>
          )}
          {finished && (transfer.manifest?.missing.length ?? 0) > 0 && (
            <p className="m-0 text-sm">
              {t("handover.missing", { count: transfer.manifest!.missing.length })}
            </p>
          )}
          <div>
            <button type="button" className={primaryBtn} onClick={onClose} data-autofocus>
              {t("handover.close")}
            </button>
          </div>
        </div>
      ) : targets === null ? (
        <p>{t("handover.loading")}</p>
      ) : targets.length === 0 ? (
        <>
          <p className="italic opacity-70">{t("handover.noTargets")}</p>
          <div>
            <button type="button" className={secondaryBtn} onClick={onClose}>
              {t("handover.close")}
            </button>
          </div>
        </>
      ) : (
        <form className="flex flex-col gap-3" onSubmit={submit} noValidate>
          <label className="flex flex-col gap-1 text-sm">
            {t("handover.target")}
            <select
              className={fieldInput}
              value={targetId}
              onChange={(e) => setTargetId(e.target.value)}
              data-autofocus
            >
              <option value="">{t("handover.targetChoose")}</option>
              {targets.map((target) => (
                <option key={target.id} value={target.id}>
                  {target.name}
                </option>
              ))}
            </select>
          </label>
          {targets.find((x) => x.id === targetId)?.description && (
            <p className="m-0 text-sm opacity-80">
              {targets.find((x) => x.id === targetId)!.description}
            </p>
          )}
          {context.kind !== "document" && (
            <p className="m-0 text-sm opacity-80">{t(`handover.scope.${context.kind}`)}</p>
          )}
          <fieldset className="m-0 flex flex-col gap-1 border-0 p-0">
            <legend className="mb-1 p-0 text-sm font-semibold">{t("handover.content")}</legend>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={original}
                onChange={(e) => setOriginal(e.target.checked)}
              />
              {t("handover.original")}
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={pdf} onChange={(e) => setPdf(e.target.checked)} />
              {t("handover.pdf")}
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={metadata}
                onChange={(e) => setMetadata(e.target.checked)}
              />
              {t("handover.metadata")}
            </label>
          </fieldset>
          {context.kind === "case" && (
            <fieldset className="m-0 flex flex-col gap-1 border-0 p-0">
              <legend className="sr-only">{t("handover.responsibility")}</legend>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={responsibility}
                  onChange={(e) => setResponsibility(e.target.checked)}
                />
                {t("handover.responsibility")}
              </label>
              {responsibility && (
                <label className="flex flex-col gap-1 text-sm">
                  {t("handover.note")}
                  <textarea
                    className={fieldInput}
                    rows={3}
                    value={note}
                    maxLength={2000}
                    onChange={(e) => setNote(e.target.value)}
                  />
                </label>
              )}
            </fieldset>
          )}
          <div className="flex flex-wrap gap-3">
            <button type="submit" className={primaryBtn} disabled={busy}>
              {busy ? t("handover.sending") : t("handover.submit")}
            </button>
            <button type="button" className={secondaryBtn} onClick={onClose}>
              {t("common.cancel")}
            </button>
          </div>
        </form>
      )}
    </ModalDialog>
  );
}
