"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, useEffect, useRef, useState } from "react";

import { groupOf, limitsOf, loadManifest, preloadGroup } from "@/lib/catalogue";
import type { CatalogueGroup, Manifest } from "@/lib/generated-types";
import {
  EMPTY_SIZE,
  GROUPS,
  checkSize,
  fitToLimits,
  formatSearch,
  parseSearch,
  toSizeInput,
  type SizeCheck,
} from "@/lib/query";
import { useLoad } from "@/lib/useLoad";

import { GenderPicker } from "./GenderPicker";
import { LoadError } from "./LoadError";
import { MeasurementControl } from "./MeasurementControl";

export function SearchForm() {
  const manifest = useLoad(loadManifest);
  if (manifest.status === "loading") return <p role="status">Loading sizes…</p>;
  if (manifest.status === "failed") return <LoadError onRetry={manifest.retry} />;
  return <LoadedForm manifest={manifest.data} />;
}

const errorOf = (check: SizeCheck | null) => (check && !check.ok ? check : undefined);

function LoadedForm({ manifest }: { manifest: Manifest }) {
  const router = useRouter();
  // "Change search" links back here with the previous search in the address.
  const previous = parseSearch(useSearchParams());
  const groups = GROUPS.filter((item) => groupOf(manifest, item));
  const form = useRef<HTMLFormElement>(null);

  const [group, setGroup] = useState<CatalogueGroup | null>(
    previous && groups.includes(previous.group) ? previous.group : null,
  );
  const [lens, setLens] = useState(() => (previous ? toSizeInput(previous.lens) : EMPTY_SIZE));
  const [bridge, setBridge] = useState(() =>
    previous ? toSizeInput(previous.bridge) : EMPTY_SIZE,
  );
  // Errors appear after the first attempt, then update as the user corrects them.
  const [submitted, setSubmitted] = useState(false);

  useEffect(() => {
    if (group) preloadGroup(manifest, group);
  }, [manifest, group]);

  const entry = group && groupOf(manifest, group);
  const limits = entry ? limitsOf(entry) : null;
  const checks = limits && {
    lens: checkSize(lens, limits.lens),
    bridge: checkSize(bridge, limits.bridge),
  };

  const changeGroup = (next: CatalogueGroup) => {
    const nextEntry = groupOf(manifest, next);
    if (!nextEntry) return;
    const nextLimits = limitsOf(nextEntry);
    setGroup(next);
    setLens(fitToLimits(lens, nextLimits.lens));
    setBridge(fitToLimits(bridge, nextLimits.bridge));
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!group || !checks) return;
    setSubmitted(true);
    if (checks.lens.ok && checks.bridge.ok) {
      const search = { group, lens: checks.lens.range, bridge: checks.bridge.range };
      if (search.lens || search.bridge) router.push(`/results?${formatSearch(search)}`);
      return;
    }
    const [id, check] = checks.lens.ok ? ["bridge", checks.bridge] : ["lens", checks.lens];
    if (!check.ok) form.current?.querySelector<HTMLElement>(`#${id}-${check.field}`)?.focus();
  };

  const neither = lens.mode === "any" && bridge.mode === "any";

  return (
    <form ref={form} className="search" onSubmit={submit} noValidate>
      <GenderPicker groups={groups} value={group} onChange={changeGroup} />
      {limits && (
        <>
          <MeasurementControl
            id="lens"
            label="Lens width"
            value={lens}
            limits={limits.lens}
            error={submitted ? errorOf(checks && checks.lens) : undefined}
            onChange={setLens}
          />
          <MeasurementControl
            id="bridge"
            label="Bridge width"
            value={bridge}
            limits={limits.bridge}
            error={submitted ? errorOf(checks && checks.bridge) : undefined}
            onChange={setBridge}
          />
          {submitted && neither && (
            <p role="alert" className="error">
              Choose a lens width, a bridge width or both.
            </p>
          )}
          <button type="submit" className="button">
            Find glasses
          </button>
        </>
      )}
    </form>
  );
}
