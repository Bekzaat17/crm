import { redirect } from "next/navigation";

export default async function LegacyAftercare({
  params,
}: {
  params: Promise<{ companyId: string }>;
}) {
  const { companyId } = await params;
  redirect(`/c/${encodeURIComponent(companyId)}/leads?scope=archive`);
}
