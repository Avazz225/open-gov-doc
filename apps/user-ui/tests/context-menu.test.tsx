import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useState } from "react";
import { ContextMenu, menuPosition } from "@/components/ContextMenu";

describe("ContextMenu", () => {
  it("renders items at the given position and calls onSelect + onClose when clicked", () => {
    const onSelect = vi.fn();
    const onClose = vi.fn();
    render(
      <ContextMenu x={10} y={20} items={[{ label: "Löschen", onSelect }]} onClose={onClose} />
    );

    fireEvent.click(screen.getByText("Löschen"));

    expect(onSelect).toHaveBeenCalled();
    expect(onClose).toHaveBeenCalled();
  });

  it("does not call onSelect for a disabled item", () => {
    const onSelect = vi.fn();
    render(
      <ContextMenu
        x={0}
        y={0}
        items={[{ label: "Löschen", onSelect, disabled: true }]}
        onClose={vi.fn()}
      />
    );

    fireEvent.click(screen.getByText("Löschen"));

    expect(onSelect).not.toHaveBeenCalled();
  });

  it("closes when clicking outside the menu", () => {
    const onClose = vi.fn();
    render(
      <div>
        <button type="button">Outside</button>
        <ContextMenu
          x={0}
          y={0}
          items={[{ label: "Löschen", onSelect: vi.fn() }]}
          onClose={onClose}
        />
      </div>
    );

    fireEvent.mouseDown(screen.getByText("Outside"));

    expect(onClose).toHaveBeenCalled();
  });

  it("supports multiple independent items (seit P7-S1d, Favoriten-Eintrag neben Löschen)", () => {
    const onSelectDelete = vi.fn();
    const onSelectFavorite = vi.fn();
    const onClose = vi.fn();
    render(
      <ContextMenu
        x={0}
        y={0}
        items={[
          { label: "Löschen", onSelect: onSelectDelete },
          { label: "Zu Favoriten hinzufügen", onSelect: onSelectFavorite },
        ]}
        onClose={onClose}
      />
    );

    fireEvent.click(screen.getByText("Zu Favoriten hinzufügen"));

    expect(onSelectFavorite).toHaveBeenCalled();
    expect(onSelectDelete).not.toHaveBeenCalled();
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("closes on Escape", () => {
    const onClose = vi.fn();
    render(
      <ContextMenu
        x={0}
        y={0}
        items={[{ label: "Löschen", onSelect: vi.fn() }]}
        onClose={onClose}
      />
    );

    fireEvent.keyDown(document, { key: "Escape" });

    expect(onClose).toHaveBeenCalled();
  });

  it("works by keyboard: first item focused, arrows wrap, Tab closes, focus returns (P105-S19)", () => {
    function Harness() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button type="button" onClick={() => setOpen(true)}>
            Zeile
          </button>
          {open && (
            <ContextMenu
              x={0}
              y={0}
              label="Aktionen"
              items={[
                { label: "Öffnen", onSelect: vi.fn() },
                { label: "Gesperrt", onSelect: vi.fn(), disabled: true },
                { label: "Löschen", onSelect: vi.fn() },
              ]}
              onClose={() => setOpen(false)}
            />
          )}
        </>
      );
    }
    render(<Harness />);
    const opener = screen.getByRole("button", { name: "Zeile" });
    opener.focus();
    fireEvent.click(opener);
    expect(screen.getByRole("menu", { name: "Aktionen" })).toBeInTheDocument();
    const first = screen.getByRole("menuitem", { name: "Öffnen" });
    const last = screen.getByRole("menuitem", { name: "Löschen" });
    expect(first).toHaveFocus();
    fireEvent.keyDown(first, { key: "ArrowDown" });
    expect(last).toHaveFocus(); // the disabled one is skipped
    fireEvent.keyDown(last, { key: "ArrowDown" });
    expect(first).toHaveFocus(); // wraps
    fireEvent.keyDown(first, { key: "End" });
    expect(last).toHaveFocus();
    fireEvent.keyDown(last, { key: "Tab" });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });

  it("opens below the focused element for the menu key, at the pointer for a right click", () => {
    const host = document.createElement("li");
    const button = document.createElement("button");
    host.appendChild(button);
    document.body.appendChild(host);
    button.focus();
    button.getBoundingClientRect = () =>
      ({ left: 40, bottom: 70, top: 50, right: 90, width: 50, height: 20 }) as DOMRect;
    expect(menuPosition({ clientX: 0, clientY: 0, button: 0, currentTarget: host })).toEqual({
      x: 40,
      y: 70,
    });
    expect(menuPosition({ clientX: 5, clientY: 6, button: 2, currentTarget: host })).toEqual({
      x: 5,
      y: 6,
    });
    host.remove();
  });

  it("stays inside a small viewport and scrolls (P105-S49)", () => {
    Object.defineProperty(window, "innerHeight", { configurable: true, value: 844 });
    Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
    const items = Array.from({ length: 14 }, (_, i) => ({
      label: `Eintrag ${i}`,
      onSelect: () => {},
    }));
    render(<ContextMenu x={380} y={800} items={items} onClose={() => {}} label="Menü" />);
    const menu = screen.getByRole("menu");
    expect(menu.style.top).toBe("524px");
    expect(menu.style.left).toBe("190px");
    expect(menu.style.overflowY).toBe("auto");
    expect(menu.style.maxHeight).toBe("calc(100dvh - 524px - 8px)");
  });
});
