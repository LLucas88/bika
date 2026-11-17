import type { NextConfig } from "next";
const config: NextConfig = {
  output: "standalone",
  async rewrites() {
    if (process.env.BI_CLOUD_READER !== "1") return [];
    return [
      {
        source: "/cloud-api/:path*",
        destination: "https://192.0.2.10/local-bi/v1/:path*",
      },
      {
        source: "/auth/:path*",
        destination: "https://192.0.2.10/local-bi/auth/:path*",
      },
    ];
  },
  async redirects() {
    return process.env.BI_CLOUD_READER === "1"
      ? [{ source: "/access", destination: "/reports/cloud", permanent: false }]
      : [];
  },
  logging:
    process.env.BI_CLOUD_READER === "1"
      ? { incomingRequests: false, fetches: { fullUrl: false } }
      : undefined,
  poweredByHeader: false,
  distDir: process.env.BI_NEXT_DIST_DIR || ".next",
  transpilePackages: ["@bi/ui", "@bi/contracts"],
  experimental: { cpus: 1 },
};
export default config;
