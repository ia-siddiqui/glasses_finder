"use client";

import { useState } from "react";

import type { CatalogueFrame, ManifestRetailer } from "@/lib/generated-types";

import { FrameCard } from "./FrameCard";

// Hundreds of cards at once would be slow on an older phone.
export const PAGE_SIZE = 48;

interface ResultsListProps {
  frames: readonly CatalogueFrame[];
  retailers: readonly ManifestRetailer[];
}

export function ResultsList({ frames, retailers }: ResultsListProps) {
  const [shown, setShown] = useState(PAGE_SIZE);
  const names = new Map(retailers.map((retailer) => [retailer.id, retailer.name]));

  return (
    <>
      <ul className="cards">
        {frames.slice(0, shown).map((frame) => (
          <li key={frame.id}>
            <FrameCard frame={frame} retailerName={names.get(frame.retailer) ?? frame.retailer} />
          </li>
        ))}
      </ul>
      {shown < frames.length && (
        <div className="more">
          <p>
            Showing {shown} of {frames.length}
          </p>
          <button type="button" className="button" onClick={() => setShown(shown + PAGE_SIZE)}>
            Show more
          </button>
        </div>
      )}
    </>
  );
}
