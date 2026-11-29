import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ComputedField } from "@/components/ComputedField";
import { I18nProvider } from "@/i18n";
import type { ObjectType } from "@/lib/api";
import { useComputedPreview } from "@/lib/computed";

const computeAttributesMock = vi.fn();

vi.mock("@/lib/api", () => ({
  computeAttributes: (...args: unknown[]) => computeAttributesMock(...args),
}));

const TYPE = {
  id: 7,
  name: "Antrag",
  applies_to: "document",
  icon: null,
  attributes: [
    { name: "Eingangsdatum", type: "date" },
    { name: "Frist", type: "date", computed: "Eingangsdatum + 14" },
  ],
} as ObjectType;

// The way MetadataPanel/UploadForm use them: an input, and the computed
// attribute read-only beside it, recomputed while typing.
function Form({ objectType }: { objectType: ObjectType }) {
  const [values, setValues] = useState<Record<string, string>>({});
  const preview = useComputedPreview("token-1", objectType, values);
  return (
    <>
      <label>
        Eingangsdatum
        <input
          value={values.Eingangsdatum ?? ""}
          onChange={(e) => setValues({ Eingangsdatum: e.target.value })}
        />
      </label>
      <ComputedField
        label="Frist"
        value={preview?.Frist}
        expression="Eingangsdatum + 14"
        fieldInput=""
        type="date"
      />
    </>
  );
}

describe("computed attributes in forms (P102-S4, ADR 0276)", () => {
  beforeEach(() => {
    computeAttributesMock.mockReset();
    computeAttributesMock.mockImplementation(async (_t, _id, values) => ({
      attributes: { ...values, Frist: values.Eingangsdatum ? "2027-01-03" : undefined },
      computed: ["Frist"],
    }));
  });

  it("shows the computed attribute read-only and recomputes it while typing", async () => {
    render(
      <I18nProvider>
        <Form objectType={TYPE} />
      </I18nProvider>
    );
    const frist = screen.getByLabelText(/Frist/) as HTMLInputElement;
    expect(frist).toHaveAttribute("readonly");
    expect(screen.getByText("berechnet")).toHaveAttribute("title", "Eingangsdatum + 14");
    expect(frist.placeholder).toMatch(/sobald die Angaben vorliegen/);

    fireEvent.change(screen.getByLabelText("Eingangsdatum"), { target: { value: "2026-12-20" } });
    await waitFor(() => expect(frist.value).toBe("03.01.2027")); // like the date inputs
    // Debounced: one call for the typed value, with the values as entered.
    expect(computeAttributesMock).toHaveBeenLastCalledWith("token-1", 7, {
      Eingangsdatum: "2026-12-20",
    });
  });

  it("asks nothing for a type without computed attributes", async () => {
    render(
      <I18nProvider>
        <Form objectType={{ ...TYPE, attributes: [{ name: "Eingangsdatum", type: "date" }] }} />
      </I18nProvider>
    );
    fireEvent.change(screen.getByLabelText("Eingangsdatum"), { target: { value: "2026-12-20" } });
    await new Promise((resolve) => setTimeout(resolve, 500));
    expect(computeAttributesMock).not.toHaveBeenCalled();
  });
});
