import { ScenarioSettings } from "@/components/settings/scenarios";
import { RequirePerm } from "@/components/settings/settings-tabs";

export default function ScenariosPage() {
  return (
    <RequirePerm perm="manage_automation">
      <ScenarioSettings />
    </RequirePerm>
  );
}
