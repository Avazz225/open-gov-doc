"use client";

import { useEffect, useState } from "react";
import { getValueList, type ValueList } from "@/lib/api";

// Value lists for `choice` fields (P108-S3, ADR 0292): read once per list and
// page load, shared by every form that shows the list.
const cache = new Map<string, Promise<ValueList>>();

export function clearValueListCache(): void {
  cache.clear();
}

export function useValueList(token: string | null, name: string | undefined): ValueList | null {
  const [list, setList] = useState<ValueList | null>(null);
  useEffect(() => {
    if (!token || !name) return;
    let active = true;
    let pending = cache.get(name);
    if (!pending) {
      pending = getValueList(token, name);
      cache.set(name, pending);
      // A failed read is tried again next time instead of being kept.
      pending.catch(() => cache.delete(name));
    }
    pending.then(
      (loaded) => {
        if (active) setList(loaded);
      },
      () => {
        if (active) setList(null);
      }
    );
    return () => {
      active = false;
    };
  }, [token, name]);
  return list;
}

// The label of a stored key, for read-only places; the key itself when the
// list isn't loaded or doesn't know it.
export function choiceLabel(list: ValueList | null, key: string): string {
  return list?.entries.find((entry) => entry.key === key)?.label ?? key;
}
