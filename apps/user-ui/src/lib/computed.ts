"use client";

import { useEffect, useState } from "react";
import { type ObjectType, computeAttributes } from "@/lib/api";

// Computed attributes (P102-S4, ADR 0276): the server sets them from their
// expressions on every save. Forms show them read-only and recompute them
// while the inputs change - one debounced call to object-type-service, which
// evaluates exactly as saving will.

const DEBOUNCE_MS = 400;

export function computedNames(objectType: ObjectType | null | undefined): Set<string> {
  return new Set(
    (objectType?.attributes ?? []).filter((a) => typeof a.computed === "string").map((a) => a.name)
  );
}

/** Computed values for `values`, or `null` before the first answer. Without
 * computed attributes no request is made. */
export function useComputedPreview(
  token: string | null,
  objectType: ObjectType | null | undefined,
  values: Record<string, unknown>
): Record<string, unknown> | null {
  const [preview, setPreview] = useState<Record<string, unknown> | null>(null);
  const names = computedNames(objectType);
  const key = JSON.stringify(values);
  const typeId = objectType?.id;
  const hasComputed = names.size > 0;

  useEffect(() => {
    setPreview(null);
  }, [typeId]);

  useEffect(() => {
    if (!token || typeId === undefined || !hasComputed) return;
    let cancelled = false;
    const timer = setTimeout(() => {
      computeAttributes(token, typeId, JSON.parse(key))
        .then((result) => {
          if (!cancelled) setPreview(result.attributes);
        })
        .catch(() => {
          // A preview only: saving computes on the server anyway.
        });
    }, DEBOUNCE_MS);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [token, typeId, hasComputed, key]);

  return preview;
}
