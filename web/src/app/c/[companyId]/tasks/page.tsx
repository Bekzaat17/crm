import { Suspense } from "react";
import { TasksPage } from "@/components/tasks/tasks-page";

export default function Tasks() {
  return (
    <Suspense>
      <TasksPage />
    </Suspense>
  );
}
