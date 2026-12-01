import { IntakeSettings } from "@/components/settings/intake-settings";
import { RequirePerm } from "@/components/settings/settings-tabs";

export default function IntakeSettingsPage() {
  return (
    <RequirePerm perm="manage_intake">
      <IntakeSettings />
    </RequirePerm>
  );
}
