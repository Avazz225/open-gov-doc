"use client";

import { useEffect, useRef, type PointerEvent as ReactPointerEvent, type RefObject } from "react";

// Keyboard steps in px (P105-S18, ADR 0286: the WAI-ARIA window splitter).
const STEP = 16;
const BIG_STEP = 64;

// Generic drag handle for resizable panels (user feedback after P4-S3,
// 3-way split explorer layout, 8). Deliberately without an external layout
// library - computes the new size on every "pointermove" relative to
// `containerRef`'s bounding box, instead of accumulating deltas (more
// robust against lost events).
export function Splitter({
  orientation,
  containerRef,
  onResize,
  label,
}: {
  orientation: "vertical" | "horizontal";
  containerRef: RefObject<HTMLElement | null>;
  onResize: (offsetPx: number) => void;
  label: string;
}) {
  function handlePointerDown(event: ReactPointerEvent) {
    event.preventDefault();

    function handleMove(moveEvent: PointerEvent) {
      const rect = containerRef.current?.getBoundingClientRect();
      if (!rect) return;
      const offset =
        orientation === "vertical" ? moveEvent.clientX - rect.left : moveEvent.clientY - rect.top;
      onResize(offset);
    }

    function handleUp() {
      window.removeEventListener("pointermove", handleMove);
      window.removeEventListener("pointerup", handleUp);
    }

    window.addEventListener("pointermove", handleMove);
    window.addEventListener("pointerup", handleUp);
  }

  // Arrow keys move the splitter (Shift: bigger steps), so resizing doesn't
  // need a pointer (WCAG 2.1.1, 2.5.7). The current offset is read from the
  // splitter's own position in the container. A native listener: jsx-a11y
  // counts role="separator" as non-interactive, although a focusable
  // separator is the WAI-ARIA window splitter.
  const ownRef = useRef<HTMLDivElement>(null);
  const resizeRef = useRef(onResize);
  resizeRef.current = onResize;
  useEffect(() => {
    const own = ownRef.current;
    if (!own) return;
    function handleKeyDown(event: KeyboardEvent) {
      const back = orientation === "vertical" ? "ArrowLeft" : "ArrowUp";
      const forward = orientation === "vertical" ? "ArrowRight" : "ArrowDown";
      if (event.key !== back && event.key !== forward) return;
      const rect = containerRef.current?.getBoundingClientRect();
      if (!rect || !own) return;
      event.preventDefault();
      const box = own.getBoundingClientRect();
      const current = orientation === "vertical" ? box.left - rect.left : box.top - rect.top;
      const step = event.shiftKey ? BIG_STEP : STEP;
      resizeRef.current(current + (event.key === forward ? step : -step));
    }
    own.addEventListener("keydown", handleKeyDown);
    return () => own.removeEventListener("keydown", handleKeyDown);
  }, [orientation, containerRef]);

  return (
    <div
      className={`splitter splitter-${orientation}`}
      ref={ownRef}
      onPointerDown={handlePointerDown}
      role="separator"
      aria-orientation={orientation}
      aria-label={label}
      tabIndex={0}
    />
  );
}
