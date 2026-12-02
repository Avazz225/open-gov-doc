import { fireEvent, render, screen } from "@testing-library/react";
import { axe } from "jest-axe";
import { useRef, useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { ModalDialog } from "@/components/ModalDialog";
import { Splitter } from "@/components/Splitter";

// P105-S18 (ADR 0286): the shared modal dialog pattern and the keyboard
// splitter.

const AXE_OPTIONS = { rules: { "color-contrast": { enabled: false } } };

function Harness({ onClose }: { onClose?: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Öffnen
      </button>
      {open && (
        <ModalDialog
          label="Testdialog"
          onClose={() => {
            onClose?.();
            setOpen(false);
          }}
        >
          <button type="button">Erster</button>
          <input aria-label="Name" data-autofocus />
          <button type="button">Letzter</button>
        </ModalDialog>
      )}
    </>
  );
}

describe("ModalDialog", () => {
  it("moves focus in, traps Tab, closes on Escape and returns focus", async () => {
    const onClose = vi.fn();
    const { container } = render(<Harness onClose={onClose} />);
    const opener = screen.getByRole("button", { name: "Öffnen" });
    opener.focus();
    fireEvent.click(opener);
    const dialog = screen.getByRole("dialog", { name: "Testdialog" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(screen.getByLabelText("Name")).toHaveFocus();
    expect(await axe(container, AXE_OPTIONS)).toHaveNoViolations();

    screen.getByRole("button", { name: "Letzter" }).focus();
    fireEvent.keyDown(dialog, { key: "Tab" });
    expect(screen.getByRole("button", { name: "Erster" })).toHaveFocus();
    fireEvent.keyDown(dialog, { key: "Tab", shiftKey: true });
    expect(screen.getByRole("button", { name: "Letzter" })).toHaveFocus();

    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });

  it("closes on a backdrop click but not on a click inside", () => {
    const onClose = vi.fn();
    render(<Harness onClose={onClose} />);
    fireEvent.click(screen.getByRole("button", { name: "Öffnen" }));
    fireEvent.click(screen.getByRole("button", { name: "Erster" }));
    expect(onClose).not.toHaveBeenCalled();
    const backdrop = screen.getByRole("dialog").parentElement!;
    fireEvent.click(backdrop);
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

function SplitterHarness({ onResize }: { onResize: (px: number) => void }) {
  const ref = useRef<HTMLDivElement>(null);
  return (
    <div ref={ref}>
      <Splitter orientation="vertical" containerRef={ref} onResize={onResize} label="Breite" />
    </div>
  );
}

describe("Splitter", () => {
  it("moves with the arrow keys, Shift for bigger steps", () => {
    const onResize = vi.fn();
    render(<SplitterHarness onResize={onResize} />);
    const splitter = screen.getByRole("separator", { name: "Breite" });
    // jsdom has no layout: container and splitter both sit at 0.
    fireEvent.keyDown(splitter, { key: "ArrowRight" });
    fireEvent.keyDown(splitter, { key: "ArrowLeft", shiftKey: true });
    fireEvent.keyDown(splitter, { key: "ArrowUp" });
    expect(onResize.mock.calls).toEqual([[16], [-64]]);
  });
});
