import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ChoiceField, type ChoiceValue } from "@/components/ChoiceField";
import { I18nProvider } from "@/i18n";
import { clearValueListCache } from "@/lib/valueLists";

const getValueListMock = vi.fn();

vi.mock("@/lib/api", () => ({
  getValueList: (...args: unknown[]) => getValueListMock(...args),
}));

const LIST = {
  name: "Gemarkungen",
  description: "",
  entries: [
    { key: "001", label: "Altstadt", description: "", sort_order: 0, active: true },
    { key: "002", label: "Neustadt", description: "", sort_order: 1, active: true },
    { key: "009", label: "Alter Hafen", description: "", sort_order: 2, active: false },
  ],
};

function Harness({ multiple, initial }: { multiple?: boolean; initial?: ChoiceValue }) {
  const [value, setValue] = useState<ChoiceValue | undefined>(initial);
  return (
    <I18nProvider>
      <ChoiceField
        token="token-1"
        attribute={{ name: "Gemarkung", type: "choice", value_list: "Gemarkungen", multiple }}
        label="Gemarkung"
        value={value}
        onChange={setValue}
        fieldInput=""
      />
      <output data-testid="value">{JSON.stringify(value ?? null)}</output>
    </I18nProvider>
  );
}

beforeEach(() => {
  clearValueListCache();
  getValueListMock.mockReset();
  getValueListMock.mockResolvedValue(LIST);
});

describe("ChoiceField", () => {
  it("offers active entries and stores the key", async () => {
    const { container } = render(<Harness />);
    const select = await screen.findByLabelText("Gemarkung");
    await screen.findByRole("option", { name: "Neustadt" });
    expect(screen.queryByRole("option", { name: /Alter Hafen/ })).toBeNull();
    fireEvent.change(select, { target: { value: "002" } });
    expect(screen.getByTestId("value")).toHaveTextContent('"002"');
    expect(await axe(container)).toHaveNoViolations();
    expect(getValueListMock).toHaveBeenCalledWith("token-1", "Gemarkungen");
  });

  it("keeps a deactivated value the record holds, marked", async () => {
    render(<Harness initial="009" />);
    expect(
      await screen.findByRole("option", { name: "Alter Hafen (deaktiviert)" })
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Gemarkung")).toHaveValue("009");
  });

  it("is a group of checkboxes for a multiple choice", async () => {
    render(<Harness multiple initial={["001"]} />);
    fireEvent.click(await screen.findByLabelText("Neustadt"));
    await waitFor(() => expect(screen.getByTestId("value")).toHaveTextContent('["001","002"]'));
    fireEvent.click(screen.getByLabelText("Altstadt"));
    expect(screen.getByTestId("value")).toHaveTextContent('["002"]');
    expect(screen.getByRole("group", { name: "Gemarkung" })).toBeInTheDocument();
  });
});
