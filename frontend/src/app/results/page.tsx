import type { Metadata } from "next";
import { Suspense } from "react";

import { ResultsView } from "@/components/ResultsView";

export const metadata: Metadata = { title: "Search results" };

export default function ResultsPage() {
  return (
    <main>
      <h1>Glasses in your size</h1>
      <Suspense fallback={<p role="status">Finding glasses…</p>}>
        <ResultsView />
      </Suspense>
    </main>
  );
}
