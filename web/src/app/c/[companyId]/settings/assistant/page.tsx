import { AssistantSettings } from "@/components/settings/assistant-settings";
import { RequirePerm } from "@/components/settings/settings-tabs";

export default function AssistantSettingsPage() {
  return (
    <RequirePerm perm="manage_ai">
      <AssistantSettings />
    </RequirePerm>
  );
}
