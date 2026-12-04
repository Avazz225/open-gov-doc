"use client";

import { useEffect, useRef, type KeyboardEvent as ReactKeyboardEvent } from "react";

// Where a context menu opens. The menu key and Shift+F10 fire `contextmenu`
// on the focused element without a pointer (button 0, not 2); the menu then
// opens below that element instead of at the click point (P105-S19).
export function menuPosition(event: {
  clientX: number;
  clientY: number;
  button: number;
  currentTarget: EventTarget;
}): { x: number; y: number } {
  const focused = document.activeElement as HTMLElement | null;
  const host = event.currentTarget as HTMLElement;
  if (event.button !== 2 && focused && host.contains(focused)) {
    const rect = focused.getBoundingClientRect();
    return { x: rect.left, y: rect.bottom };
  }
  return { x: event.clientX, y: event.clientY };
}

// Inside the viewport (P105-S49): a long menu (a folder's has a dozen
// entries) opened low on a phone ran off the screen, and its last entries
// couldn't be reached. It starts at most so low that a good part of it fits,
// never wider than the screen, and scrolls when still too tall.
function menuStyle(x: number, y: number) {
  if (typeof window === "undefined") return { top: y, left: x };
  const top = Math.max(8, Math.min(y, window.innerHeight - 320));
  const left = Math.max(8, Math.min(x, window.innerWidth - 200));
  return {
    top,
    left,
    maxHeight: `calc(100dvh - ${top}px - 8px)`,
    maxWidth: "calc(100vw - 16px)",
    overflowY: "auto" as const,
  };
}

export interface ContextMenuItem {
  label: string;
  onSelect: () => void;
  disabled?: boolean;
}

// Generic context menu (5.2, since P7-S1c) - positioned at the click point,
// closes on a click outside or Escape. Since P105-S19 (ADR 0286) it follows
// the WAI-ARIA menu pattern, so it works by keyboard too:
// - the first enabled item takes focus when the menu opens;
// - Arrow Up/Down move (wrapping), Home/End jump; Enter/Space select;
// - Escape and Tab close it, and focus returns to where it was before
//   (the row's button for a menu opened with Shift+F10 or the menu key).
export function ContextMenu({
  x,
  y,
  items,
  onClose,
  label,
}: {
  x: number;
  y: number;
  items: ContextMenuItem[];
  onClose: () => void;
  label?: string;
}) {
  const menuRef = useRef<HTMLDivElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    const menu = menuRef.current;
    menu?.querySelector<HTMLButtonElement>('[role="menuitem"]:not(:disabled)')?.focus();
    function handlePointerDown(event: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        onCloseRef.current();
      }
    }
    // Escape anywhere closes it, also when focus has left the menu.
    function handleEscape(event: KeyboardEvent) {
      if (event.key === "Escape") onCloseRef.current();
    }
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleEscape);
      // Back to the opener, unless focus already went somewhere else on
      // purpose (an item opened a dialog or moved to another view).
      const active = document.activeElement;
      if (
        opener &&
        opener.isConnected &&
        (!active || active === document.body || menu?.contains(active))
      ) {
        opener.focus();
      }
    };
  }, []);

  function handleKeyDown(event: ReactKeyboardEvent<HTMLButtonElement>) {
    const enabled = Array.from(
      menuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not(:disabled)') ?? []
    );
    const index = enabled.indexOf(event.currentTarget);
    let next: HTMLButtonElement | undefined;
    if (event.key === "ArrowDown") next = enabled[(index + 1) % enabled.length];
    else if (event.key === "ArrowUp") next = enabled[(index - 1 + enabled.length) % enabled.length];
    else if (event.key === "Home") next = enabled[0];
    else if (event.key === "End") next = enabled[enabled.length - 1];
    else if (event.key === "Tab") {
      event.preventDefault();
      onCloseRef.current();
      return;
    }
    if (next) {
      event.preventDefault();
      next.focus();
    }
  }

  return (
    <div
      ref={menuRef}
      className="fixed z-[10001] min-w-[12rem] rounded-md border border-border bg-surface p-1 text-surface-fg shadow-sm"
      role="menu"
      aria-label={label}
      style={menuStyle(x, y)}
    >
      {items.map((item) => (
        <button
          key={item.label}
          type="button"
          role="menuitem"
          tabIndex={-1}
          className="block w-full cursor-pointer rounded-sm border-0 bg-transparent px-3 py-2 text-left text-inherit enabled:hover:bg-accent enabled:hover:text-accent-fg focus-visible:bg-accent focus-visible:text-accent-fg disabled:cursor-not-allowed disabled:opacity-50"
          disabled={item.disabled}
          onKeyDown={handleKeyDown}
          onClick={() => {
            item.onSelect();
            onClose();
          }}
        >
          {item.label}
        </button>
      ))}
    </div>
  );
}
