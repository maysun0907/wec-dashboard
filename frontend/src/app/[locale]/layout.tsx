import type { Metadata, Viewport } from "next";
import { Geist, Geist_Mono, Saira_Condensed } from "next/font/google";
import { Analytics } from "@vercel/analytics/next";
import { SpeedInsights } from "@vercel/speed-insights/next";
import { NextIntlClientProvider } from "next-intl";
import { getMessages } from "next-intl/server";
import { notFound } from "next/navigation";
import { JsonLd, websiteSchema } from "@/lib/json-ld";
import { siteUrl } from "@/lib/site-url";
import { isLocale, openGraphLocales } from "@/i18n/config";
import "../globals.css";

// Generate localized pages on first visit, not all languages × seasons ×
// entities during deployment. No visitor preference participates in this key.
export function generateStaticParams() {
  return [];
}

// Archive and editorial pages can be reused for a day. Reads of recent
// calendars and live results lower the route TTL where needed.
export const revalidate = 86400;

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

// Display font for page titles, card headings, and the wordmark — gives
// the dashboard a pit-board / broadcast-graphic feel instead of generic
// SaaS sans. Falls back to Geist for Korean / non-Latin chars.
const sairaCondensed = Saira_Condensed({
  variable: "--font-display",
  subsets: ["latin"],
  weight: ["500", "600", "700", "800"],
});

// metadataBase makes the OG image URLs absolute on Vercel deploys; falls
// back to localhost for `bun dev` so the social-share previews still
// render in tooling that requires an absolute URL.
const canonicalSiteUrl = siteUrl();

// Backend API origin — every page hits this at least once during SSR
// (and client-side for revalidations). next/font already preconnects
// to fonts.gstatic.com, so adding the API origin here covers the only
// other third-party we depend on. React 19 hoists this <link> into
// <head> regardless of placement in the tree.
const API_ORIGIN = (() => {
  const raw = process.env.NEXT_PUBLIC_API_URL;
  if (!raw) return null;
  try {
    return new URL(raw).origin;
  } catch {
    return null;
  }
})();

const SITE_NAME = "WEC Dashboard";
const SITE_DESCRIPTION =
  "Unofficial fan dashboard for the FIA World Endurance Championship — live race weekend countdown, lap-by-lap results, V-max, sector splits, driver/team/manufacturer standings, Hypercar & LMGT3 grids, BoP, circuits, and full season archive from 2012. 한국어 지원.";

export const metadata: Metadata = {
  metadataBase: new URL(canonicalSiteUrl),
  title: {
    default: `${SITE_NAME} — FIA WEC Schedule, Results & Standings`,
    template: `%s · ${SITE_NAME}`,
  },
  description: SITE_DESCRIPTION,
  applicationName: SITE_NAME,
  authors: [{ name: "WEC Dashboard" }],
  creator: "WEC Dashboard",
  publisher: "WEC Dashboard",
  category: "sports",
  openGraph: {
    type: "website",
    siteName: SITE_NAME,
    title: `${SITE_NAME} — FIA WEC Schedule, Results & Standings`,
    description: SITE_DESCRIPTION,
    ...openGraphLocales("en"),
    images: ["/opengraph-image"],
  },
  twitter: {
    card: "summary_large_image",
    title: `${SITE_NAME} — FIA WEC Schedule, Results & Standings`,
    description: SITE_DESCRIPTION,
    images: ["/opengraph-image"],
  },
  robots: {
    index: true,
    follow: true,
    googleBot: {
      index: true,
      follow: true,
      "max-image-preview": "large",
      "max-snippet": -1,
      "max-video-preview": -1,
    },
  },
  appleWebApp: {
    capable: true,
    title: SITE_NAME,
    statusBarStyle: "black-translucent",
  },
  formatDetection: {
    telephone: false,
  },
  icons: { icon: ["/favicon.ico", "/icon.png"], apple: "/apple-icon.png" },
  manifest: "/manifest.webmanifest",
  // Verification tokens injected from env so we don't have to commit
  // them and can swap them per-environment. Set in Vercel:
  //   NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION = <token from Search Console>
  //   NEXT_PUBLIC_NAVER_SITE_VERIFICATION  = <token from Naver Search Advisor>
  verification: {
    ...(process.env.NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION
      ? { google: process.env.NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION }
      : {}),
    ...(process.env.NEXT_PUBLIC_NAVER_SITE_VERIFICATION
      ? {
          other: {
            "naver-site-verification":
              process.env.NEXT_PUBLIC_NAVER_SITE_VERIFICATION,
          },
        }
      : {}),
  },
};

export const viewport: Viewport = {
  themeColor: "#0a0a0a",
  // Notched-phone safe area + lock the meta to dark so iOS / Android
  // chrome don't briefly flash white on launch.
  colorScheme: "dark",
};

export default async function RootLayout({
  children,
  params,
}: Readonly<{
  children: React.ReactNode;
  params: Promise<{ locale: string }>;
}>) {
  const { locale } = await params;
  if (!isLocale(locale)) notFound();
  const messages = await getMessages();
  return (
    <html
      lang={locale}
      className={`dark ${geistSans.variable} ${geistMono.variable} ${sairaCondensed.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col bg-background text-foreground">
        {API_ORIGIN && (
          <link rel="preconnect" href={API_ORIGIN} crossOrigin="anonymous" />
        )}
        <NextIntlClientProvider locale={locale} messages={messages}>
          {children}
        </NextIntlClientProvider>
        <Analytics />
        <SpeedInsights />
        {/* Global WebSite entity for consistent brand attribution. */}
        <JsonLd schema={websiteSchema()} />
      </body>
    </html>
  );
}
