"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowDown, ArrowUp, X } from "lucide-react";
import { useI18n } from "@/i18n";
import {
  addRouteStep,
  ApiError,
  closeRouteStep,
  createCase,
  getCirculationRoute,
  listProcessDefinitions,
  listRoutePresets,
  lookupUserByUsername,
  recallRouteStep,
  removeRouteStep,
  reorderRoute,
  ROUTE_KIND_OUTCOMES,
  ROUTE_REFUSALS,
  ROUTE_VOTUM_REQUIRED,
  type CirculationRoute,
  type ProcessDefinition,
  type RouteEntry,
  type RouteKind,
  type RoutePreset,
  type RouteStep,
} from "@/lib/api";
import { principalName, usePrincipalNames } from "@/lib/usePrincipalNames";
import { UiIcon } from "@/lib/ui-icons";
import { signedBy, SigningStrip, type StripDocument } from "./SigningStrip";

// Circulation folders with an editable route (P93-S3, ADR 0249 Part A b):
// the route editor in a case's detail, and "Neue Umlaufmappe" on the list.
// The route is data in workflow-service - adding a co-signer, striking a
// step or sending the folder back to the author never changes the model.

// P109-S4: the Geschäftsgang verbs (ADR 0293); `zeichnen` from older routes
// reads as `schlusszeichnen`.
const KINDS: RouteKind[] = [
  "mitzeichnen",
  "votum",
  "kenntnis",
  "bearbeiten",
  "billigen",
  "schlusszeichnen",
];

// The kinds to offer; a legacy kind already chosen stays selectable.
function kindOptions(selected: RouteKind): RouteKind[] {
  return KINDS.includes(selected) ? KINDS : [...KINDS, selected];
}
const MIN_REASON = 3;

const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1.5 text-sm text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const secondaryBtn =
  "rounded-md border border-border bg-hover-bg px-3 py-1.5 text-sm text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
const iconBtn =
  "inline-flex h-8 w-8 items-center justify-center rounded-md border border-border bg-hover-bg text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-40";
const fieldInput =
  "box-border w-full rounded-md border border-border bg-bg px-2 py-1.5 text-sm text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";

// --- One route entry: kind, person or group, note -------------------------

interface EntryDraft {
  kind: RouteKind;
  assigneeType: "principal" | "group";
  assignee: string; // a username for a person, a name for a group
  note: string;
}

const emptyDraft = (kind: RouteKind = "mitzeichnen"): EntryDraft => ({
  kind,
  assigneeType: "principal",
  assignee: "",
  note: "",
});

// A person is typed as a username and stored as their principal id.
async function resolveDraft(token: string, draft: EntryDraft): Promise<RouteEntry> {
  const assignee =
    draft.assigneeType === "principal"
      ? (await lookupUserByUsername(token, draft.assignee.trim())).id
      : draft.assignee.trim();
  return {
    kind: draft.kind,
    assignee_type: draft.assigneeType,
    assignee,
    note: draft.note.trim() || null,
  };
}

function EntryFields({
  draft,
  onChange,
  idPrefix,
}: {
  draft: EntryDraft;
  onChange: (draft: EntryDraft) => void;
  idPrefix: string;
}) {
  const { t } = useI18n();
  return (
    <div className="grid gap-2 sm:grid-cols-[minmax(0,10rem)_minmax(0,8rem)_minmax(0,1fr)]">
      <label className="flex flex-col gap-1 text-sm" htmlFor={`${idPrefix}-kind`}>
        {t("circulation.kind")}
        <select
          id={`${idPrefix}-kind`}
          className={fieldInput}
          value={draft.kind}
          onChange={(e) => onChange({ ...draft, kind: e.target.value as RouteKind })}
        >
          {kindOptions(draft.kind).map((kind) => (
            <option key={kind} value={kind}>
              {t(`circulation.kinds.${kind}`)}
            </option>
          ))}
        </select>
      </label>
      <label className="flex flex-col gap-1 text-sm" htmlFor={`${idPrefix}-type`}>
        {t("circulation.assigneeType")}
        <select
          id={`${idPrefix}-type`}
          className={fieldInput}
          value={draft.assigneeType}
          onChange={(e) =>
            onChange({ ...draft, assigneeType: e.target.value as "principal" | "group" })
          }
        >
          <option value="principal">{t("circulation.person")}</option>
          <option value="group">{t("circulation.group")}</option>
        </select>
      </label>
      <label className="flex flex-col gap-1 text-sm" htmlFor={`${idPrefix}-assignee`}>
        {draft.assigneeType === "principal"
          ? t("circulation.username")
          : t("circulation.groupName")}
        <input
          id={`${idPrefix}-assignee`}
          className={fieldInput}
          value={draft.assignee}
          onChange={(e) => onChange({ ...draft, assignee: e.target.value })}
        />
      </label>
      <label className="flex flex-col gap-1 text-sm sm:col-span-3" htmlFor={`${idPrefix}-note`}>
        {t("circulation.note")}
        <input
          id={`${idPrefix}-note`}
          className={fieldInput}
          value={draft.note}
          onChange={(e) => onChange({ ...draft, note: e.target.value })}
        />
      </label>
    </div>
  );
}

function useAssigneeLabel(token: string, ids: string[]) {
  const { t } = useI18n();
  const names = usePrincipalNames(token, ids);
  return useCallback(
    (entry: { assignee_type: string; assignee: string }) =>
      entry.assignee_type === "group"
        ? t("circulation.groupLabel", { name: entry.assignee })
        : principalName(names, entry.assignee),
    [names, t]
  );
}

// --- The route in a case's detail -----------------------------------------

type Redirect = "author" | `step:${string}` | "other";
type AddAt = "next" | "end" | "withCurrent";

// A position of the route: its live steps (several = in parallel), or one
// struck step shown where it was.
interface PositionGroup {
  key: string;
  struck: boolean;
  steps: RouteStep[];
}

function groupPositions(steps: RouteStep[]): PositionGroup[] {
  const groups: PositionGroup[] = [];
  const live = new Map<number, PositionGroup>();
  for (const step of steps) {
    if (step.status === "removed" || step.status === "recalled") {
      groups.push({ key: step.id, struck: true, steps: [step] });
      continue;
    }
    const group = live.get(step.position);
    if (group) {
      group.steps.push(step);
    } else {
      const created = { key: step.id, struck: false, steps: [step] };
      live.set(step.position, created);
      groups.push(created);
    }
  }
  return groups;
}

export function CirculationRouteSection({
  token,
  instanceId,
  onChanged,
  documents,
}: {
  token: string;
  instanceId: string;
  onChanged?: () => void;
  // The folder's documents, for the Zeichnungsleiste (P109-S4).
  documents?: StripDocument[];
}) {
  const { t, locale } = useI18n();
  const [route, setRoute] = useState<CirculationRoute | null>(null);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [addDraft, setAddDraft] = useState<EntryDraft>(emptyDraft());
  const [addAt, setAddAt] = useState<AddAt>("next");
  const [addParallel, setAddParallel] = useState(false);
  const [recallStepId, setRecallStepId] = useState<string | null>(null);
  const [redirect, setRedirect] = useState<Redirect>("author");
  const [redirectDraft, setRedirectDraft] = useState<EntryDraft>(emptyDraft("bearbeiten"));
  const [closeStepId, setCloseStepId] = useState<string | null>(null);
  const [outcome, setOutcome] = useState("");
  const [votum, setVotum] = useState("");

  const reload = useCallback(async () => {
    try {
      setRoute(await getCirculationRoute(token, instanceId));
    } catch {
      // Not a circulation (404) or not reachable: no route section.
      setRoute(null);
    }
  }, [token, instanceId]);

  useEffect(() => {
    reload();
  }, [reload]);

  const ids = useMemo(
    () =>
      route
        ? [
            route.created_by,
            ...route.steps.flatMap((s) => [s.assignee, s.closed_by ?? "", s.acting_for ?? ""]),
            ...(route.closable ?? []).map((c) => c.on_behalf_of ?? ""),
          ].filter(Boolean)
        : [],
    [route]
  );
  const label = useAssigneeLabel(token, ids);
  const names = usePrincipalNames(token, ids);

  if (!route) return null;

  const steps = route.steps;
  const groups = groupPositions(steps);
  const pendingGroups = groups.filter((g) => !g.struck && g.steps[0].status === "pending");
  const current = steps.filter((s) => s.status === "current");
  const recallStep = current.find((s) => s.id === recallStepId) ?? null;
  const closable = new Map((route.closable ?? []).map((c) => [c.step_id, c.on_behalf_of]));
  const closeStep = steps.find((s) => s.id === closeStepId && closable.has(s.id)) ?? null;
  const running = route.instance_status === "running";
  const editable = route.can_edit && running;
  const reasonOk = reason.trim().length >= MIN_REASON;
  const earlier = steps
    .filter((s) => s.status === "done" && s.assignee !== route.created_by && s.kind !== "ruecklauf")
    .filter((s, i, all) => all.findIndex((o) => o.assignee === s.assignee) === i);

  async function change(action: () => Promise<CirculationRoute>, done: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      setRoute(await action());
      setReason("");
      setNotice(done);
      onChanged?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("circulation.changeError"));
      if (err instanceof ApiError && err.status === 409) await reload();
    } finally {
      setBusy(false);
    }
  }

  const version = route.workflow_version;

  function groupLabel(group: PositionGroup): string {
    return group.steps.map((s) => label(s)).join(" + ");
  }

  function move(group: PositionGroup, delta: -1 | 1) {
    const order = pendingGroups.map((g) => g.steps.map((s) => s.id));
    const from = pendingGroups.indexOf(group);
    const to = from + delta;
    if (to < 0 || to >= order.length) return;
    [order[from], order[to]] = [order[to], order[from]];
    return change(
      () => reorderRoute(token, instanceId, { groups: order, reason, expectedVersion: version }),
      t("circulation.reordered")
    );
  }

  async function handleAdd(e: React.FormEvent) {
    e.preventDefault();
    if (!addDraft.assignee.trim()) return;
    await change(async () => {
      const step = await resolveDraft(token, addDraft);
      const result = await addRouteStep(token, instanceId, {
        step,
        index: addAt === "next" ? 0 : null,
        reason,
        expectedVersion: version,
        parallel: addAt !== "withCurrent" && addParallel,
        withCurrent: addAt === "withCurrent",
      });
      setAddDraft(emptyDraft());
      setAddParallel(false);
      return result;
    }, t("circulation.added"));
  }

  async function handleRecall(e: React.FormEvent) {
    e.preventDefault();
    if (!recallStep) return;
    await change(async () => {
      let entry: RouteEntry;
      if (redirect === "author") {
        entry = {
          kind: redirectDraft.kind,
          assignee_type: "principal",
          assignee: route!.created_by,
          note: redirectDraft.note.trim() || null,
        };
      } else if (redirect.startsWith("step:")) {
        const source = steps.find((s) => s.id === redirect.slice(5))!;
        entry = {
          kind: redirectDraft.kind,
          assignee_type: source.assignee_type,
          assignee: source.assignee,
          note: redirectDraft.note.trim() || null,
        };
      } else {
        entry = await resolveDraft(token, redirectDraft);
      }
      const result = await recallRouteStep(token, instanceId, {
        redirect: entry,
        reason,
        expectedVersion: version,
        stepId: current.length > 1 ? recallStep.id : null,
      });
      setRecallStepId(null);
      setRedirectDraft(emptyDraft("bearbeiten"));
      return result;
    }, t("circulation.recalled"));
  }

  function openClose(step: RouteStep) {
    setCloseStepId((open) => (open === step.id ? null : step.id));
    setOutcome(ROUTE_KIND_OUTCOMES[step.kind]?.[0] ?? "erledigt");
    setVotum("");
  }

  const votumRequired =
    closeStep !== null && (ROUTE_VOTUM_REQUIRED.has(outcome) || closeStep.kind === "votum");

  async function handleClose(e: React.FormEvent) {
    e.preventDefault();
    if (!closeStep || (votumRequired && !votum.trim())) return;
    const onBehalfOf = closable.get(closeStep.id) ?? null;
    await change(
      async () => {
        const result = await closeRouteStep(token, instanceId, closeStep.id, {
          outcome,
          votum: votum.trim() || null,
          expectedVersion: version,
          onBehalfOf,
        });
        setCloseStepId(null);
        setVotum("");
        return result;
      },
      t(ROUTE_REFUSALS.has(outcome) ? "circulation.closedBack" : "circulation.closed")
    );
  }

  function statusText(step: RouteStep): string {
    const when = step.closed_at ? new Date(step.closed_at).toLocaleString(locale) : "";
    switch (step.status) {
      case "done":
        return step.outcome
          ? t("circulation.status.doneOutcome", {
              outcome: t(`circulation.outcomes.${step.outcome}`),
              who: signedBy(step, names, t),
              when,
            })
          : t("circulation.status.done", { who: signedBy(step, names, t), when });
      case "current":
        return t("circulation.status.current");
      case "pending":
        return t("circulation.status.pending");
      case "removed":
        return t("circulation.status.removed", { reason: step.close_reason ?? "" });
      default:
        return t("circulation.status.recalled", { reason: step.close_reason ?? "" });
    }
  }

  function stepRow(step: RouteStep, prefix: string | null, struck: boolean) {
    const onBehalfOf = closable.get(step.id);
    return (
      <div
        key={step.id}
        data-status={step.status}
        className="flex flex-wrap items-start justify-between gap-2"
      >
        <div className="flex min-w-0 flex-col">
          <span className={struck ? "line-through" : undefined}>
            {prefix ? `${prefix} ` : ""}
            {t(`circulation.kinds.${step.kind}`)}: <strong>{label(step)}</strong>
          </span>
          {step.note && <span className="text-sm opacity-80">{step.note}</span>}
          <span className="text-xs opacity-70">{statusText(step)}</span>
          {step.votum && (
            <span className="text-sm whitespace-pre-line">
              {t("circulation.votumShown", { votum: step.votum })}
            </span>
          )}
        </div>
        <div className="flex flex-wrap gap-1">
          {running && onBehalfOf !== undefined && step.status === "current" && (
            <button
              type="button"
              className={primaryBtn}
              aria-expanded={closeStepId === step.id}
              onClick={() => openClose(step)}
            >
              {step.kind === "ruecklauf"
                ? t("circulation.decideReturn")
                : onBehalfOf
                  ? t("circulation.closeFor", { name: principalName(names, onBehalfOf) })
                  : t("circulation.closeStep")}
            </button>
          )}
          {editable && step.status === "current" && step.kind !== "ruecklauf" && (
            <button
              type="button"
              className={secondaryBtn}
              aria-expanded={recallStepId === step.id}
              aria-label={
                current.length > 1
                  ? t("circulation.recallOf", { name: label(step) })
                  : t("circulation.recall")
              }
              onClick={() => setRecallStepId((open) => (open === step.id ? null : step.id))}
            >
              {t("circulation.recall")}
            </button>
          )}
          {editable && step.status === "pending" && (
            <button
              type="button"
              className={iconBtn}
              aria-label={t("circulation.remove", { name: label(step) })}
              title={t("circulation.remove", { name: label(step) })}
              disabled={busy || !reasonOk}
              onClick={() =>
                change(
                  () =>
                    removeRouteStep(token, instanceId, step.id, {
                      reason,
                      expectedVersion: version,
                    }),
                  t("circulation.removed")
                )
              }
            >
              <UiIcon icon={X} />
            </button>
          )}
        </div>
      </div>
    );
  }

  let number = 0;
  return (
    <section aria-label={t("circulation.heading")} className="flex flex-col gap-3">
      <h3 className="m-0">{t("circulation.heading")}</h3>
      <ol aria-label={t("circulation.heading")} className="m-0 flex list-none flex-col gap-2 p-0">
        {groups.map((group) => {
          if (!group.struck) number += 1;
          const status = group.steps.some((s) => s.status === "current")
            ? "current"
            : group.steps[0].status;
          const pendingIndex = pendingGroups.indexOf(group);
          const parallel = group.steps.length > 1;
          return (
            <li
              key={group.key}
              data-status={status}
              className={`flex flex-col gap-2 rounded-md border px-3 py-2 ${
                status === "current" ? "border-accent bg-accent-bg" : "border-border"
              } ${group.struck ? "opacity-60" : ""}`}
            >
              {parallel && (
                <span className="text-xs font-semibold opacity-80">
                  {t("circulation.parallelPosition", { number, count: group.steps.length })}
                </span>
              )}
              {group.steps.map((step) =>
                stepRow(step, group.struck ? "–" : parallel ? "∥" : `${number}.`, group.struck)
              )}
              {editable && pendingIndex >= 0 && (
                <div className="flex gap-1">
                  <button
                    type="button"
                    className={iconBtn}
                    aria-label={t("circulation.moveUp", { name: groupLabel(group) })}
                    title={t("circulation.moveUp", { name: groupLabel(group) })}
                    disabled={busy || !reasonOk || pendingIndex === 0}
                    onClick={() => move(group, -1)}
                  >
                    <UiIcon icon={ArrowUp} />
                  </button>
                  <button
                    type="button"
                    className={iconBtn}
                    aria-label={t("circulation.moveDown", { name: groupLabel(group) })}
                    title={t("circulation.moveDown", { name: groupLabel(group) })}
                    disabled={busy || !reasonOk || pendingIndex === pendingGroups.length - 1}
                    onClick={() => move(group, 1)}
                  >
                    <UiIcon icon={ArrowDown} />
                  </button>
                </div>
              )}
            </li>
          );
        })}
      </ol>

      {closeStep && (
        <form
          aria-label={t("circulation.closeHeading")}
          className="flex flex-col gap-2 rounded-md border border-accent p-3"
          onSubmit={handleClose}
        >
          <h4 className="m-0 text-sm">
            {t("circulation.closeHeading")}: {t(`circulation.kinds.${closeStep.kind}`)}
          </h4>
          {closable.get(closeStep.id) && (
            <p className="m-0 text-sm">
              {t("circulation.asDeputy", {
                name: principalName(names, closable.get(closeStep.id) ?? null),
              })}
            </p>
          )}
          <label className="flex flex-col gap-1 text-sm" htmlFor="circulation-outcome">
            {t("circulation.outcome")}
            <select
              id="circulation-outcome"
              className={fieldInput}
              value={outcome}
              onChange={(e) => setOutcome(e.target.value)}
            >
              {(ROUTE_KIND_OUTCOMES[closeStep.kind] ?? ["erledigt"]).map((o) => (
                <option key={o} value={o}>
                  {t(`circulation.outcomes.${o}`)}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-sm" htmlFor="circulation-votum">
            {votumRequired ? t("circulation.votumRequired") : t("circulation.votumOptional")}
            <textarea
              id="circulation-votum"
              className={fieldInput}
              rows={3}
              value={votum}
              required={votumRequired}
              onChange={(e) => setVotum(e.target.value)}
            />
          </label>
          {ROUTE_REFUSALS.has(outcome) && (
            <p className="m-0 text-sm" role="note">
              {t("circulation.refusalHint", { name: principalName(names, route.created_by) })}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <button
              type="submit"
              className={primaryBtn}
              disabled={busy || (votumRequired && !votum.trim())}
            >
              {t("circulation.closeSubmit")}
            </button>
            <button type="button" className={secondaryBtn} onClick={() => setCloseStepId(null)}>
              {t("common.cancel")}
            </button>
          </div>
        </form>
      )}

      {!running && <p className="m-0 text-sm italic opacity-70">{t("circulation.finished")}</p>}
      {error && (
        <p className="m-0 text-sm text-danger" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="m-0 rounded-md bg-accent-bg px-3 py-2 text-sm" role="status">
          {notice}
        </p>
      )}

      <SigningStrip route={route} names={names} documents={documents} />

      {editable && (
        <div className="flex flex-col gap-3 rounded-md border border-border p-3">
          <div className="flex flex-col gap-1 text-sm">
            <label className="flex flex-col gap-1" htmlFor="circulation-reason">
              {t("circulation.reason")}
            </label>
            <input
              id="circulation-reason"
              className={fieldInput}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder={t("circulation.reasonPlaceholder")}
              aria-describedby="circulation-reason-hint"
            />
            <span id="circulation-reason-hint" className="text-xs opacity-70">
              {t("circulation.reasonHint")}
            </span>
          </div>

          {recallStep && (
            <form
              aria-label={t("circulation.recallHeading")}
              className="flex flex-col gap-2"
              onSubmit={handleRecall}
            >
              <h4 className="m-0 text-sm">
                {t("circulation.recallHeading")}
                {current.length > 1 ? `: ${label(recallStep)}` : ""}
              </h4>
              <label className="flex flex-col gap-1 text-sm" htmlFor="circulation-redirect">
                {t("circulation.redirectTo")}
                <select
                  id="circulation-redirect"
                  className={fieldInput}
                  value={redirect}
                  onChange={(e) => {
                    const value = e.target.value as Redirect;
                    setRedirect(value);
                    setRedirectDraft(
                      emptyDraft(value === "author" ? "bearbeiten" : recallStep.kind)
                    );
                  }}
                >
                  <option value="author">
                    {t("circulation.toAuthor", {
                      name: principalName(names, route.created_by),
                    })}
                  </option>
                  {earlier.map((s) => (
                    <option key={s.id} value={`step:${s.id}`}>
                      {label(s)}
                    </option>
                  ))}
                  <option value="other">{t("circulation.toOther")}</option>
                </select>
              </label>
              {redirect === "other" ? (
                <EntryFields
                  draft={redirectDraft}
                  onChange={setRedirectDraft}
                  idPrefix="circulation-redirect-entry"
                />
              ) : (
                <div className="grid gap-2 sm:grid-cols-[minmax(0,10rem)_minmax(0,1fr)]">
                  <label
                    className="flex flex-col gap-1 text-sm"
                    htmlFor="circulation-redirect-kind"
                  >
                    {t("circulation.kind")}
                    <select
                      id="circulation-redirect-kind"
                      className={fieldInput}
                      value={redirectDraft.kind}
                      onChange={(e) =>
                        setRedirectDraft({ ...redirectDraft, kind: e.target.value as RouteKind })
                      }
                    >
                      {kindOptions(redirectDraft.kind).map((kind) => (
                        <option key={kind} value={kind}>
                          {t(`circulation.kinds.${kind}`)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label
                    className="flex flex-col gap-1 text-sm"
                    htmlFor="circulation-redirect-note"
                  >
                    {t("circulation.note")}
                    <input
                      id="circulation-redirect-note"
                      className={fieldInput}
                      value={redirectDraft.note}
                      onChange={(e) => setRedirectDraft({ ...redirectDraft, note: e.target.value })}
                    />
                  </label>
                </div>
              )}
              <div>
                <button
                  type="submit"
                  className={primaryBtn}
                  disabled={
                    busy || !reasonOk || (redirect === "other" && !redirectDraft.assignee.trim())
                  }
                >
                  {t("circulation.recallSubmit")}
                </button>
              </div>
            </form>
          )}

          <form
            aria-label={t("circulation.addHeading")}
            className="flex flex-col gap-2"
            onSubmit={handleAdd}
          >
            <h4 className="m-0 text-sm">{t("circulation.addHeading")}</h4>
            <EntryFields draft={addDraft} onChange={setAddDraft} idPrefix="circulation-add" />
            <div className="flex flex-wrap items-end gap-3">
              <label className="flex flex-col gap-1 text-sm" htmlFor="circulation-add-at">
                {t("circulation.addAt")}
                <select
                  id="circulation-add-at"
                  className={fieldInput}
                  value={addAt}
                  onChange={(e) => setAddAt(e.target.value as AddAt)}
                >
                  <option value="next">{t("circulation.addNext")}</option>
                  <option value="end">{t("circulation.addEnd")}</option>
                  {current.length > 0 && (
                    <option value="withCurrent">{t("circulation.addWithCurrent")}</option>
                  )}
                </select>
              </label>
              {addAt !== "withCurrent" && (
                <label
                  className="flex items-center gap-2 text-sm"
                  htmlFor="circulation-add-parallel"
                >
                  <input
                    id="circulation-add-parallel"
                    type="checkbox"
                    checked={addParallel}
                    disabled={pendingGroups.length === 0}
                    onChange={(e) => setAddParallel(e.target.checked)}
                  />
                  {addAt === "next"
                    ? t("circulation.parallelToNext")
                    : t("circulation.parallelToLast")}
                </label>
              )}
              <button
                type="submit"
                className={primaryBtn}
                disabled={busy || !reasonOk || !addDraft.assignee.trim()}
              >
                {t("circulation.add")}
              </button>
            </div>
          </form>
        </div>
      )}
    </section>
  );
}

// --- "Neue Umlaufmappe" ----------------------------------------------------

interface PlannedStep {
  entry: RouteEntry;
  display: string;
}

export function NewCirculationSection({
  token,
  onCaseCreated,
}: {
  token: string;
  onCaseCreated: (caseId: string) => void;
}) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [definitions, setDefinitions] = useState<ProcessDefinition[]>([]);
  const [definitionId, setDefinitionId] = useState("");
  const [name, setName] = useState("");
  const [planned, setPlanned] = useState<PlannedStep[]>([]);
  const [draft, setDraft] = useState<EntryDraft>(emptyDraft());
  const [parallel, setParallel] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // P109-S4b: route presets, and the people typed for their open steps.
  const [presets, setPresets] = useState<RoutePreset[]>([]);
  const [presetId, setPresetId] = useState("");
  const [assigning, setAssigning] = useState<Record<number, string>>({});

  useEffect(() => {
    if (!open || !token) return;
    listRoutePresets(token)
      .then(setPresets)
      .catch(() => setPresets([]));
    listProcessDefinitions(token)
      .then((defs) => {
        setDefinitions(defs);
        // The shipped template first, then any other circulation definition.
        const preferred =
          defs.find((d) => d.is_circulation && d.name === "Umlauf") ??
          defs.find((d) => d.is_circulation) ??
          defs[0];
        setDefinitionId((current) => current || (preferred ? String(preferred.id) : ""));
      })
      .catch(() => setDefinitions([]));
  }, [open, token]);

  const definition = definitions.find((d) => String(d.id) === definitionId);
  const needsRoute = Boolean(definition?.is_circulation);

  async function addPlanned() {
    if (!draft.assignee.trim()) return;
    setError(null);
    try {
      const entry = await resolveDraft(token, draft);
      const who =
        draft.assigneeType === "group"
          ? t("circulation.groupLabel", { name: entry.assignee })
          : draft.assignee.trim();
      // P109-S4: beside the step before it (same position).
      const placed = parallel && planned.length > 0 ? { ...entry, parallel: true } : entry;
      setPlanned((list) => [...list, { entry: placed, display: who }]);
      setDraft(emptyDraft());
      setParallel(false);
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 404
          ? t("circulation.userNotFound", { name: draft.assignee.trim() })
          : err instanceof ApiError
            ? err.message
            : t("circulation.changeError")
      );
    }
  }

  function choosePreset(id: string) {
    setPresetId(id);
    setAssigning({});
    const preset = presets.find((p) => p.id === id);
    if (!preset) return;
    setPlanned(
      preset.steps.map((step, index) => ({
        entry: {
          kind: step.kind,
          assignee_type: step.assignee_type,
          assignee: step.assignee ?? "",
          note: step.note,
          parallel: index > 0 && step.parallel,
        },
        display: !step.assignee
          ? ""
          : step.assignee_type === "group"
            ? t("circulation.groupLabel", { name: step.assignee })
            : step.assignee,
      }))
    );
  }

  // An open step of a preset gets its person (a username) or group.
  async function assignOpen(index: number) {
    const value = (assigning[index] ?? "").trim();
    const step = planned[index];
    if (!value || !step) return;
    setError(null);
    try {
      const entry = await resolveDraft(token, {
        kind: step.entry.kind,
        assigneeType: step.entry.assignee_type,
        assignee: value,
        note: step.entry.note ?? "",
      });
      const display =
        step.entry.assignee_type === "group"
          ? t("circulation.groupLabel", { name: entry.assignee })
          : value;
      setPlanned((list) =>
        list.map((p, i) =>
          i === index ? { entry: { ...entry, parallel: p.entry.parallel }, display } : p
        )
      );
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 404
          ? t("circulation.userNotFound", { name: value })
          : t("circulation.changeError")
      );
    }
  }

  const openSteps = planned.filter((p) => !p.entry.assignee).length;

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim() || !definition || openSteps > 0) return;
    setBusy(true);
    setError(null);
    try {
      const created = await createCase(token, {
        name: name.trim(),
        processDefinitionId: definition.id,
        route: needsRoute ? planned.map((p) => p.entry) : undefined,
      });
      setOpen(false);
      setName("");
      setPlanned([]);
      onCaseCreated(created.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("circulation.createError"));
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <div className="mt-4">
        <button type="button" className={primaryBtn} onClick={() => setOpen(true)}>
          {t("circulation.newCase")}
        </button>
      </div>
    );
  }

  return (
    <form
      aria-label={t("circulation.newCase")}
      className="mt-4 flex flex-col gap-3 rounded-md border border-border p-3"
      onSubmit={handleCreate}
    >
      <h3 className="m-0">{t("circulation.newCase")}</h3>
      <label className="flex flex-col gap-1 text-sm" htmlFor="new-circulation-name">
        {t("circulation.caseName")}
        <input
          id="new-circulation-name"
          className={fieldInput}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      <label className="flex flex-col gap-1 text-sm" htmlFor="new-circulation-process">
        {t("circulation.process")}
        <select
          id="new-circulation-process"
          className={fieldInput}
          value={definitionId}
          onChange={(e) => setDefinitionId(e.target.value)}
        >
          {definitions.map((d) => (
            <option key={d.id} value={d.id}>
              {d.is_circulation
                ? t("circulation.processCirculation", { name: d.name, version: d.version })
                : `${d.name} v${d.version}`}
            </option>
          ))}
        </select>
      </label>

      {needsRoute && (
        <div className="flex flex-col gap-2">
          <h4 className="m-0 text-sm">{t("circulation.initialRoute")}</h4>
          {presets.length > 0 && (
            <div className="flex flex-col gap-1 text-sm">
              <label className="flex flex-col gap-1" htmlFor="new-circulation-preset">
                {t("circulation.preset")}
                <select
                  id="new-circulation-preset"
                  className={fieldInput}
                  value={presetId}
                  onChange={(e) => choosePreset(e.target.value)}
                  aria-describedby="new-circulation-preset-hint"
                >
                  <option value="">{t("circulation.noPreset")}</option>
                  {presets.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </label>
              <span id="new-circulation-preset-hint" className="text-xs opacity-70">
                {presets.find((p) => p.id === presetId)?.description ?? t("circulation.presetHint")}
              </span>
            </div>
          )}
          {planned.length === 0 ? (
            <p className="m-0 text-sm italic opacity-70">{t("circulation.noStepsYet")}</p>
          ) : (
            <ol className="m-0 flex list-none flex-col gap-1 p-0">
              {planned.map((p, index) => (
                <li
                  key={`${p.entry.assignee}-${index}`}
                  className="flex items-center justify-between gap-2 rounded-md border border-border px-3 py-1.5 text-sm"
                >
                  <span>
                    {p.entry.parallel ? t("circulation.parallelMark") : `${index + 1}.`}{" "}
                    {t(`circulation.kinds.${p.entry.kind}`)}:{" "}
                    {p.entry.assignee ? (
                      <strong>{p.display}</strong>
                    ) : (
                      <em>{t("circulation.openAssignee")}</em>
                    )}
                    {p.entry.note ? ` – ${p.entry.note}` : ""}
                  </span>
                  {!p.entry.assignee && (
                    <span className="flex flex-wrap items-center gap-1">
                      <input
                        className={`${fieldInput} sm:w-48`}
                        aria-label={
                          p.entry.assignee_type === "group"
                            ? t("circulation.assignGroup", { number: index + 1 })
                            : t("circulation.assignPerson", { number: index + 1 })
                        }
                        value={assigning[index] ?? ""}
                        onChange={(e) =>
                          setAssigning((map) => ({ ...map, [index]: e.target.value }))
                        }
                      />
                      <button
                        type="button"
                        className={secondaryBtn}
                        disabled={!(assigning[index] ?? "").trim()}
                        onClick={() => assignOpen(index)}
                      >
                        {t("circulation.assign")}
                      </button>
                    </span>
                  )}
                  <button
                    type="button"
                    className={iconBtn}
                    aria-label={t("circulation.remove", {
                      name: p.display || t(`circulation.kinds.${p.entry.kind}`),
                    })}
                    onClick={() => setPlanned((list) => list.filter((_, i) => i !== index))}
                  >
                    <UiIcon icon={X} />
                  </button>
                </li>
              ))}
            </ol>
          )}
          {openSteps > 0 && (
            <p className="m-0 text-sm" role="note">
              {t("circulation.openStepsHint")}
            </p>
          )}
          <EntryFields draft={draft} onChange={setDraft} idPrefix="new-circulation-step" />
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-2 text-sm" htmlFor="new-circulation-parallel">
              <input
                id="new-circulation-parallel"
                type="checkbox"
                checked={parallel}
                disabled={planned.length === 0}
                onChange={(e) => setParallel(e.target.checked)}
              />
              {t("circulation.parallelToPrevious")}
            </label>
            <button
              type="button"
              className={secondaryBtn}
              disabled={!draft.assignee.trim()}
              onClick={addPlanned}
            >
              {t("circulation.addToRoute")}
            </button>
          </div>
        </div>
      )}

      {error && (
        <p className="m-0 text-sm text-danger" role="alert">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <button
          type="submit"
          className={primaryBtn}
          disabled={
            busy ||
            !name.trim() ||
            !definition ||
            (needsRoute && (planned.length === 0 || openSteps > 0))
          }
        >
          {t("circulation.start")}
        </button>
        <button type="button" className={secondaryBtn} onClick={() => setOpen(false)}>
          {t("common.cancel")}
        </button>
      </div>
    </form>
  );
}
