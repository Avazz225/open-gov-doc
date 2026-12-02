"use client";

import { useEffect, useRef, type HTMLAttributes, type MouseEvent, type ReactNode } from "react";

// The modal dialog pattern (P105-S18, ADR 0286, docs/accessibility/patterns.md):
// - role="dialog" + aria-modal with an accessible name;
// - focus moves into the dialog on open (the element marked
//   `data-autofocus`, else the first focusable one, else the dialog itself)
//   and back to the element that opened it on close;
// - Tab and Shift+Tab stay inside the dialog (WCAG 2.4.3);
// - Escape closes it (2.1.2: no keyboard trap);
// - a click on the backdrop closes it too; the backdrop is presentational,
//   the keyboard way is Escape.

const FOCUSABLE =
  'a[href], area[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), ' +
  'select:not([disabled]), textarea:not([disabled]), iframe, [contenteditable="true"], ' +
  '[tabindex]:not([tabindex="-1"])';

function focusables(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
    (el) =>
      !el.closest("[inert], [hidden]") &&
      // Not rendered (display:none, collapsed details): skipped. jsdom has no
      // checkVisibility, so everything counts as visible there.
      (typeof el.checkVisibility !== "function" || el.checkVisibility())
  );
}

export function ModalDialog({
  label,
  onClose,
  className = "modal-content",
  children,
  ...dialogProps
}: {
  label: string;
  onClose: () => void;
  className?: string;
  children: ReactNode;
} & Omit<
  HTMLAttributes<HTMLDivElement>,
  "role" | "aria-modal" | "aria-label" | "className" | "onKeyDown"
>) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    const dialog = dialogRef.current;
    if (dialog) {
      const preferred = dialog.querySelector<HTMLElement>("[data-autofocus]");
      const target = preferred ?? focusables(dialog)[0] ?? dialog;
      target.focus();
    }
    return () => {
      if (opener && opener.isConnected && typeof opener.focus === "function") {
        opener.focus();
      }
    };
  }, []);

  // Escape and the Tab trap, as a native listener on the dialog: jsx-a11y's
  // exceptions name elements (`<dialog>`), not the dialog role, so a JSX
  // onKeyDown on role="dialog" would be reported although it is the ARIA
  // pattern.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.defaultPrevented || !dialog) return;
      if (event.key === "Escape") {
        event.stopPropagation();
        onCloseRef.current();
        return;
      }
      if (event.key !== "Tab") return;
      const items = focusables(dialog);
      if (items.length === 0) {
        event.preventDefault();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      if (event.shiftKey && (active === first || active === dialog)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && active === last) {
        event.preventDefault();
        first.focus();
      }
    }
    dialog.addEventListener("keydown", handleKeyDown);
    return () => dialog.removeEventListener("keydown", handleKeyDown);
  }, []);

  function handleBackdropClick(event: MouseEvent<HTMLDivElement>) {
    if (event.target === event.currentTarget) onCloseRef.current();
  }

  return (
    <div className="modal-backdrop" role="presentation" onClick={handleBackdropClick}>
      <div
        {...dialogProps}
        ref={dialogRef}
        className={className}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        tabIndex={-1}
      >
        {children}
      </div>
    </div>
  );
}
