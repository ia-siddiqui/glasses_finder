"use client";

import { useState } from "react";

import type { CatalogueFrame } from "@/lib/generated-types";

const AVAILABILITY: Record<CatalogueFrame["availability"], string> = {
  in_stock: "In stock",
  limited: "Limited stock",
  in_store_only: "In store only",
  unknown: "Check stock",
};

const pounds = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP" });

interface FrameCardProps {
  frame: CatalogueFrame;
  retailerName: string;
}

/** Adds the brand to names that leave it out, such as "OX8191". */
function fullName({ name, brand }: CatalogueFrame, retailerName: string): string {
  const isNeeded =
    brand !== null &&
    brand !== retailerName &&
    !name.toLowerCase().includes(brand.toLowerCase());
  return isNeeded ? `${brand} ${name}` : name;
}

/**
 * The retailer's photo, loaded from its own site. It is decorative, because the name
 * below says what it shows, and it disappears if the retailer has removed it.
 */
function Photo({ src }: { src: string }) {
  const [failed, setFailed] = useState(false);
  if (failed || !src.startsWith("https://")) return null;
  return (
    <div className="photo">
      {/* Next.js image optimisation needs a server, which this static site does not have. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={src}
        alt=""
        loading="lazy"
        decoding="async"
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
      />
    </div>
  );
}

export function FrameCard({ frame, retailerName }: FrameCardProps) {
  const name = fullName(frame, retailerName);
  return (
    <article className="card">
      {frame.image_url && <Photo src={frame.image_url} />}
      <h2>{name}</h2>
      <p className="retailer">{retailerName}</p>
      <dl>
        <div>
          <dt>Lens</dt>
          <dd>{frame.lens_mm} mm</dd>
        </div>
        <div>
          <dt>Bridge</dt>
          <dd>{frame.bridge_mm} mm</dd>
        </div>
        {frame.arm_mm !== null && (
          <div>
            <dt>Arm</dt>
            <dd>{frame.arm_mm} mm</dd>
          </div>
        )}
      </dl>
      {frame.colours.length > 0 && <p className="colours">{frame.colours.join(", ")}</p>}
      <p className="price">
        <strong>{pounds.format(frame.price_pence / 100)}</strong>
        <span className="stock">{AVAILABILITY[frame.availability]}</span>
      </p>
      <a href={frame.url} target="_blank" rel="noopener">
        View at {retailerName}
        <span className="visually-hidden">: {name} (opens in a new tab)</span>
      </a>
    </article>
  );
}
