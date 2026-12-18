"use client";
import { useState } from "react";
import { Plus } from "lucide-react";
import type { PipelineMeta } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { useCompany } from "@/components/workspace/company-context";
import { ErrorAlert } from "@/components/ui/feedback";
import { QuickInquiryDialog } from "@/components/intake/quick-inquiry-dialog";

export function NewInquiry({ refresh }: { refresh: () => void }) {
  const { root } = useCompany();
  const [creating, setCreating] = useState(false);
  const meta = useResource<PipelineMeta>(creating ? `${root}/pipeline` : null);
  return (
    <>
      <button
        className="button primary"
        disabled={creating && meta.loading}
        onClick={() => setCreating(true)}
      >
        <Plus size={16} />
        Новая заявка
      </button>
      <ErrorAlert message={meta.error} onRetry={meta.reload} />
      {creating && meta.data && (
        <QuickInquiryDialog
          meta={meta.data}
          onCreated={refresh}
          onClose={() => setCreating(false)}
        />
      )}
    </>
  );
}
