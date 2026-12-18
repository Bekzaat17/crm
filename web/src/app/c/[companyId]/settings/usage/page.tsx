import { UsageJournal } from "@/components/settings/usage-journal";
import { RequirePerm } from "@/components/settings/settings-tabs";

export default function Page() {
  return (
    <RequirePerm perm="view_all_leads">
      <UsageJournal />
    </RequirePerm>
  );
}
