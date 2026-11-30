"use client";

import { useEffect, useState } from "react";
import { useI18n } from "@/i18n";
import { getBatchSplit, type BatchSplit } from "@/lib/api";

// Batch scanning (P103-S2b, ADR 0281): after a batch scan is uploaded,
// ocr-service splits it in the background. This shows how far it is and
// what came out, polling every two seconds for up to three minutes; the
// split goes on even if the dialog is closed.

const POLL_MS = 2000;
const MAX_POLLS = 90;

function pageList(pages: number[]): string {
  const spans: string[] = [];
  let start = pages[0];
  let previous = pages[0];
  for (const page of pages.slice(1).concat([Number.NaN])) {
    if (page === previous + 1) {
      previous = page;
      continue;
    }
    spans.push(start === previous ? String(start) : `${start}–${previous}`);
    start = page;
    previous = page;
  }
  return spans.join(", ");
}

export function BatchSplitProgress({
  token,
  documentId,
  onFinished,
}: {
  token: string;
  documentId: string;
  onFinished: () => void;
}) {
  const { t } = useI18n();
  const [split, setSplit] = useState<BatchSplit | null>(null);
  const [timedOut, setTimedOut] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let polls = 0;
    async function poll() {
      while (!cancelled && polls < MAX_POLLS) {
        polls += 1;
        const current = await getBatchSplit(token, documentId).catch(() => null);
        if (cancelled) return;
        if (current) setSplit(current);
        if (current && current.status !== "running") {
          onFinished();
          return;
        }
        await new Promise((resolve) => setTimeout(resolve, POLL_MS));
      }
      if (!cancelled) setTimedOut(true);
    }
    poll();
    return () => {
      cancelled = true;
    };
    // onFinished is the caller's reload; only a new scan restarts polling.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, documentId]);

  if (!split || split.status === "running") {
    return (
      <p className="batch-split-progress" role="status">
        {timedOut ? t("batchSplit.stillRunning") : t("batchSplit.running")}
      </p>
    );
  }
  if (split.status === "failed") {
    return (
      <p className="text-danger" role="alert">
        {t("batchSplit.failed", { reason: split.error ?? "" })}
      </p>
    );
  }
  if (split.status === "unchanged") {
    return (
      <p className="batch-split-progress" role="status">
        {t("batchSplit.unchanged", { pages: split.page_count })}
      </p>
    );
  }
  return (
    <div className="batch-split-progress" role="status">
      <p className="m-0">
        {t("batchSplit.done", { count: split.parts.length, pages: split.page_count })}
      </p>
      <ul className="m-0 mt-1 pl-5 text-sm">
        {split.parts.map((part) => (
          <li key={part.document_id}>
            {part.title}{" "}
            <span className="opacity-70">
              (
              {t(part.pages.length === 1 ? "batchSplit.page" : "batchSplit.pages", {
                pages: pageList(part.pages),
              })}
              )
            </span>
          </li>
        ))}
      </ul>
      <p className="m-0 mt-1 text-xs opacity-70">
        {t("batchSplit.removed", {
          separators: split.separators.length,
          blank: split.blank_pages.length,
        })}{" "}
        {t(`batchSplit.disposition.${split.disposition ?? "kept"}`)}
      </p>
    </div>
  );
}
