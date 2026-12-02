"use client";

import { useEffect, useMemo, useState, type FormEvent } from "react";
import { useI18n } from "@/i18n";

// „Ablauf als Liste" (P105-S23, ADR 0286 Decision 4): a conforming
// alternative to the BPMN canvas. The same process, as a list of its steps in
// flow order with their outgoing connections; steps can be added after
// another one, renamed, connected, disconnected and deleted, and selected for
// the properties panel. It edits the same bpmn-js model through its own
// services (modeling, autoPlace, selection), so canvas and list never differ;
// every change is one undoable command, like on the canvas.

/* eslint-disable @typescript-eslint/no-explicit-any -- bpmn-js has no types for its services */
type Element = any;
type Modeler = any;

// Types offered when adding a step; the most common ones in OG Doc's
// processes. Every other type stays editable through the canvas or the
// properties panel and is listed here with its own name.
export const ADDABLE_TYPES = [
  "bpmn:UserTask",
  "bpmn:ServiceTask",
  "bpmn:BusinessRuleTask",
  "bpmn:Task",
  "bpmn:ExclusiveGateway",
  "bpmn:ParallelGateway",
  "bpmn:EndEvent",
] as const;

function isStep(element: Element): boolean {
  const bo = element?.businessObject;
  return (
    !!bo &&
    element.type !== "label" &&
    !element.waypoints &&
    typeof bo.$instanceOf === "function" &&
    bo.$instanceOf("bpmn:FlowNode")
  );
}

// Steps in flow order: breadth-first from the start events along the
// sequence flows, then whatever isn't reachable, left to right.
export function orderedSteps(elements: Element[]): Element[] {
  const steps = elements.filter(isStep);
  const seen = new Set<string>();
  const order: Element[] = [];
  const queue = steps
    .filter((s) => s.type === "bpmn:StartEvent")
    .sort((a, b) => a.x - b.x || a.y - b.y);
  while (queue.length) {
    const step = queue.shift()!;
    if (seen.has(step.id)) continue;
    seen.add(step.id);
    order.push(step);
    for (const flow of step.outgoing ?? []) {
      if (flow.target && isStep(flow.target) && !seen.has(flow.target.id)) queue.push(flow.target);
    }
  }
  const rest = steps.filter((s) => !seen.has(s.id)).sort((a, b) => a.x - b.x || a.y - b.y);
  return [...order, ...rest];
}

export function ProcessListView({
  modeler,
  onShowProperties,
}: {
  modeler: Modeler;
  onShowProperties: () => void;
}) {
  const { t } = useI18n();
  const [version, setVersion] = useState(0);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [names, setNames] = useState<Record<string, string>>({});
  const [newType, setNewType] = useState<string>(ADDABLE_TYPES[0]);
  const [newName, setNewName] = useState("");
  const [newAfter, setNewAfter] = useState("");
  const [connectFrom, setConnectFrom] = useState("");
  const [connectTo, setConnectTo] = useState("");

  useEffect(() => {
    const bump = () => setVersion((v) => v + 1);
    modeler.on("commandStack.changed", bump);
    modeler.on("import.done", bump);
    return () => {
      modeler.off("commandStack.changed", bump);
      modeler.off("import.done", bump);
    };
  }, [modeler]);

  const steps = useMemo(
    () => orderedSteps(modeler.get("elementRegistry").getAll()),
    // `version` changes whenever the model does.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [modeler, version]
  );

  const typeName = (type: string) => {
    const key = `listView.types.${type.replace("bpmn:", "")}`;
    const text = t(key);
    return text === key ? type.replace("bpmn:", "") : text;
  };
  const stepName = (step: Element) =>
    step.businessObject?.name?.trim() || `${typeName(step.type)} (${step.id})`;

  function act(fn: () => void, done: string) {
    setError(null);
    try {
      fn();
      setMessage(done);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  function rename(event: FormEvent, step: Element) {
    event.preventDefault();
    const name = (names[step.id] ?? step.businessObject?.name ?? "").trim();
    act(() => modeler.get("modeling").updateLabel(step, name), t("listView.renamed", { name }));
  }

  function select(step: Element) {
    modeler.get("selection").select(step);
    onShowProperties();
  }

  function remove(step: Element) {
    if (!window.confirm(t("listView.confirmDelete", { name: stepName(step) }))) return;
    act(
      () => modeler.get("modeling").removeElements([step]),
      t("listView.deleted", { name: stepName(step) })
    );
  }

  function disconnect(flow: Element) {
    act(
      () => modeler.get("modeling").removeConnection(flow),
      t("listView.disconnected", { from: stepName(flow.source), to: stepName(flow.target) })
    );
  }

  function add(event: FormEvent) {
    event.preventDefault();
    const source = steps.find((s) => s.id === newAfter);
    if (!source) {
      setError(t("listView.chooseAfter"));
      return;
    }
    act(
      () => {
        const shape = modeler.get("elementFactory").createShape({ type: newType });
        const created = modeler.get("autoPlace").append(source, shape);
        if (newName.trim()) modeler.get("modeling").updateLabel(created, newName.trim());
      },
      t("listView.added", { type: typeName(newType), after: stepName(source) })
    );
    setNewName("");
  }

  function connect(event: FormEvent) {
    event.preventDefault();
    const from = steps.find((s) => s.id === connectFrom);
    const to = steps.find((s) => s.id === connectTo);
    if (!from || !to || from === to) {
      setError(t("listView.chooseConnect"));
      return;
    }
    act(
      () => {
        const rules = modeler.get("bpmnRules");
        if (!rules.canConnect(from, to)) throw new Error(t("listView.cannotConnect"));
        modeler.get("modeling").connect(from, to, { type: "bpmn:SequenceFlow" });
      },
      t("listView.connected", { from: stepName(from), to: stepName(to) })
    );
  }

  const field = "box-border rounded-md border border-border bg-bg px-2 py-1 text-sm text-fg";
  const btn =
    "rounded-md border border-border bg-hover-bg px-2 py-1 text-sm text-fg transition-colors hover:bg-accent-bg";

  return (
    <section
      className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-4"
      aria-labelledby="list-view-heading"
    >
      <h2 id="list-view-heading" className="m-0 text-base">
        {t("listView.heading")}
      </h2>
      <p className="m-0 text-sm opacity-80">{t("listView.hint")}</p>
      <p className="sr-only" role="status">
        {message}
      </p>
      {error && (
        <p className="m-0 text-sm text-danger" role="alert">
          {error}
        </p>
      )}

      <ol className="m-0 flex list-none flex-col gap-3 p-0" aria-label={t("listView.steps")}>
        {steps.map((step, index) => (
          <li key={step.id} className="rounded-md border border-border p-3">
            <div className="flex flex-wrap items-baseline gap-2">
              <span className="text-sm opacity-70">
                {index + 1}. {typeName(step.type)}
              </span>
              <strong className="break-words">{stepName(step)}</strong>
            </div>
            <form className="mt-2 flex flex-wrap items-end gap-2" onSubmit={(e) => rename(e, step)}>
              <label className="flex flex-col gap-1 text-sm">
                {t("listView.name")}
                <input
                  className={field}
                  value={names[step.id] ?? step.businessObject?.name ?? ""}
                  onChange={(e) => setNames((n) => ({ ...n, [step.id]: e.target.value }))}
                />
              </label>
              <button type="submit" className={btn}>
                {t("listView.rename")}
              </button>
              <button type="button" className={btn} onClick={() => select(step)}>
                {t("listView.properties")}
              </button>
              <button type="button" className={btn} onClick={() => remove(step)}>
                {t("listView.delete")}
              </button>
            </form>
            {(step.outgoing ?? []).length > 0 && (
              <ul
                className="mt-2 flex list-none flex-col gap-1 p-0 text-sm"
                aria-label={t("listView.outgoing", { name: stepName(step) })}
              >
                {(step.outgoing ?? []).map((flow: Element) => (
                  <li key={flow.id} className="flex flex-wrap items-center gap-2">
                    <span>
                      → {stepName(flow.target)}
                      {flow.businessObject?.name ? ` („${flow.businessObject.name}“)` : ""}
                    </span>
                    <button type="button" className={btn} onClick={() => select(flow)}>
                      {t("listView.flowProperties")}
                    </button>
                    <button type="button" className={btn} onClick={() => disconnect(flow)}>
                      {t("listView.disconnect")}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ol>

      <form
        className="flex flex-wrap items-end gap-2 rounded-md border border-border p-3"
        onSubmit={add}
      >
        <h3 className="m-0 w-full text-sm">{t("listView.addHeading")}</h3>
        <label className="flex flex-col gap-1 text-sm">
          {t("listView.type")}
          <select className={field} value={newType} onChange={(e) => setNewType(e.target.value)}>
            {ADDABLE_TYPES.map((type) => (
              <option key={type} value={type}>
                {typeName(type)}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          {t("listView.name")}
          <input className={field} value={newName} onChange={(e) => setNewName(e.target.value)} />
        </label>
        <label className="flex flex-col gap-1 text-sm">
          {t("listView.after")}
          <select className={field} value={newAfter} onChange={(e) => setNewAfter(e.target.value)}>
            <option value="">{t("listView.choose")}</option>
            {steps.map((step) => (
              <option key={step.id} value={step.id}>
                {stepName(step)}
              </option>
            ))}
          </select>
        </label>
        <button type="submit" className={btn}>
          {t("listView.add")}
        </button>
      </form>

      <form
        className="flex flex-wrap items-end gap-2 rounded-md border border-border p-3"
        onSubmit={connect}
      >
        <h3 className="m-0 w-full text-sm">{t("listView.connectHeading")}</h3>
        <label className="flex flex-col gap-1 text-sm">
          {t("listView.from")}
          <select
            className={field}
            value={connectFrom}
            onChange={(e) => setConnectFrom(e.target.value)}
          >
            <option value="">{t("listView.choose")}</option>
            {steps.map((step) => (
              <option key={step.id} value={step.id}>
                {stepName(step)}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          {t("listView.to")}
          <select
            className={field}
            value={connectTo}
            onChange={(e) => setConnectTo(e.target.value)}
          >
            <option value="">{t("listView.choose")}</option>
            {steps.map((step) => (
              <option key={step.id} value={step.id}>
                {stepName(step)}
              </option>
            ))}
          </select>
        </label>
        <button type="submit" className={btn}>
          {t("listView.connect")}
        </button>
      </form>
    </section>
  );
}
