import { vi } from "vitest";

import { files } from "./sample";

/** Serves the sample catalogue. Change `served` to add, break or remove files. */
export function fakeCatalogue() {
  const served: Record<string, unknown> = { ...files };
  const requests: string[] = [];
  vi.stubGlobal("fetch", (url: string) => {
    const name = url.replace("/data/", "");
    requests.push(name);
    if (!(name in served)) return Promise.resolve(new Response("", { status: 404 }));
    const body = served[name];
    if (body instanceof Error) return Promise.reject(body);
    return Promise.resolve(new Response(typeof body === "string" ? body : JSON.stringify(body)));
  });
  return { served, requests };
}
