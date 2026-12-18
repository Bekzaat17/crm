"use client";
import type { DistributionRule, PipelineMeta, WebForm } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { ErrorAlert, LoadingState } from "@/components/ui/feedback";
import { useCompany } from "@/components/workspace/company-context";
import { ChannelSettings } from "./channel-settings";
import { DistributionSettings } from "./distribution-settings";
import { WebForms } from "./web-forms";

/** Приём заявок: кому они достаются и откуда приходят с сайта. */
export function IntakeSettings() {
  const { root } = useCompany();
  const meta = useResource<PipelineMeta>(`${root}/pipeline`);
  const rule = useResource<DistributionRule>(`${root}/distribution`);
  const forms = useResource<{ items: WebForm[] }>(`${root}/web-forms`);
  const error = meta.error || rule.error || forms.error;
  if (error)
    return (
      <ErrorAlert
        message={error}
        onRetry={() => {
          meta.reload();
          rule.reload();
          forms.reload();
        }}
      />
    );
  if (!meta.data) return <LoadingState />;
  return (
    <>
      <DistributionSettings
        root={root}
        rule={rule.data}
        staff={meta.data.assignees}
        branches={meta.data.branches}
        onSaved={rule.reload}
      />
      <ChannelSettings root={root} branches={meta.data.branches} />
      <WebForms
        root={root}
        meta={meta.data}
        forms={forms.data?.items || null}
        onSaved={forms.reload}
      />
    </>
  );
}
