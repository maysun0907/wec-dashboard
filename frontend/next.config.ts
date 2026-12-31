import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";
import path from "node:path";
import { publicImages } from "./scripts/public-images";
import { LOCALES } from "./src/i18n/config";

const withNextIntl = createNextIntlPlugin("./src/i18n/request.ts");

const nextConfig: NextConfig = {
  reactCompiler: true,
  // Keep the build below the API admission budget, including cold caches.
  experimental: {
    staticGenerationMaxConcurrency: 3,
    staticGenerationMinPagesPerWorker: 16000,
    // Consolidate small client chunks while keeping large shared bundles reusable.
    turbopackChunking: { minChunkSize: 100000, maxChunkCountPerGroup: 8 },
  },
  poweredByHeader: false,
  env: { WEC_PUBLIC_IMAGE_INDEX: JSON.stringify(publicImages(path.join(__dirname, "public"))) },
  // WEC's 2018–19 Super Season is stored by its ending year. Canonicalize
  // old links at the routing layer without rendering a second, empty archive.
  redirects() {
    return [{
      source: `/:locale(${LOCALES.join("|")})/2018/:path*`,
      destination: "/:locale/2019/:path*",
      permanent: true,
    }];
  },
  async headers() {
    return [
      // Only files in public/. Numeric profile URLs and seasonal pages must
      // retain their own ISR policy, even when the parent paths overlap.
      ...["/wec-logo.png", "/:folder(cars|drivers|circuits)/:image([a-zA-Z0-9_-]+\\.(?:webp|png|jpg|svg))"].map((source) => ({
        source,
        headers: [{ key: "Cache-Control", value: "public, max-age=86400, stale-while-revalidate=604800" }],
      })),
      {
        source: "/(.*)",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          {
            key: "Referrer-Policy",
            value: "strict-origin-when-cross-origin",
          },
          {
            key: "Permissions-Policy",
            value: "camera=(), geolocation=(), microphone=()",
          },
        ],
      },
    ];
  },
  // Allow next/image to optimize remote assets we surface in the
  // dashboard. Two upstream sources today:
  //   * fiawec.com — official manufacturer logos, car renders and
  //     round posters (PNG, 200 KB - 3 MB raw).
  //   * upload.wikimedia.org — driver headshots and circuit imagery
  //     pulled from Wikipedia summaries.
  // Without this whitelist next/image refuses to load the URL.
  images: {
    // Serve remote assets straight from their source CDN instead of
    // routing every request through Vercel's image optimizer.
    // The assets we surface (manufacturer logos, driver headshots,
    // car renders) are already small and effectively static for a
    // season, so per-request optimization buys us nothing — and the
    // optimizer's transform quota was capping out and returning 402s,
    // which broke every image on the page at once.
    unoptimized: true,
    remotePatterns: [
      { protocol: "https", hostname: "www.fiawec.com" },
      { protocol: "https", hostname: "fiawec.com" },
      { protocol: "https", hostname: "upload.wikimedia.org" },
      { protocol: "https", hostname: "thumb.wikimedia.org" },
      // Past-season car renders / manufacturer logos are pulled from
      // Wayback Machine snapshots — see backend/app/ingest/fiawec_assets.py.
      { protocol: "https", hostname: "web.archive.org" },
      // 2018+ FIA assets are hosted on Google Cloud Storage. Wayback
      // captures store the original URL, so when the archive serves
      // a `/web/{ts}im_/https://storage.googleapis.com/...png`, the
      // browser follows that pattern.
      { protocol: "https", hostname: "storage.googleapis.com" },
    ],
  },
};

export default withNextIntl(nextConfig);
