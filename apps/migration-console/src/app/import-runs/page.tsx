import { ImportConsole } from "@/components/ImportConsole";
import { RequireAuth } from "@/components/RequireAuth";

export default function ImportRunsPage() {
  return (
    <RequireAuth>
      <ImportConsole />
    </RequireAuth>
  );
}
