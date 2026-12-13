import { Suspense } from "react";

import { SearchForm } from "@/components/SearchForm";

export default function HomePage() {
  return (
    <main>
      <h1>Find glasses that fit</h1>
      <p>Search several UK opticians at once by lens and bridge width.</p>
      <Suspense fallback={<p role="status">Loading sizes…</p>}>
        <SearchForm />
      </Suspense>
      <section className="help">
        <h2>Where to find your sizes</h2>
        <p>
          Look inside an arm of glasses that fit you well. Numbers such as <strong>52-18-140</strong>{" "}
          are the lens width, the bridge width and the arm length, in millimetres.
        </p>
      </section>
    </main>
  );
}
