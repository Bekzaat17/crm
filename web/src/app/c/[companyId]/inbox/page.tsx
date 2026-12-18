import { Suspense } from "react";
import { InboxPage } from "@/components/intake/inbox-page";

export default function Inbox() {
  return (
    <Suspense>
      <InboxPage />
    </Suspense>
  );
}
