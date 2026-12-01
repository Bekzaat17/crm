import { LeadSourceSettings } from "@/components/settings/lead-sources";
import { RequirePerm } from "@/components/settings/settings-tabs";

export default function LeadSourcesPage() {
  return (
    <RequirePerm perm="manage_pipeline">
      <LeadSourceSettings />
    </RequirePerm>
  );
}
