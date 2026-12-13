import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Build plain HTML, CSS and JavaScript into out/ so any static host or CDN can serve it.
  // Cache Components and Partial Prefetching are server rendering features. Next.js 16 rejects
  // them in export mode, and this site has no server, so they stay disabled.
  output: "export",
};

export default nextConfig;
