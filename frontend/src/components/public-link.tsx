"use client";

import type { ComponentProps } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useLocale } from "next-intl";

import { localizedLinkHref, localeOrDefault } from "@/lib/public-routing";

type Props = ComponentProps<typeof Link> & {
  /** Used when linking from a locale-only page to a season-scoped page. */
  seasonYear?: number;
};

/**
 * `next/link` wrapper for internal routes. It removes the legacy redirect hop
 * by adding the current locale and, where required, season to known app URLs.
 * External links, anchors, URL objects, and unknown paths pass through intact.
 */
export function PublicLink({ href, seasonYear, ...props }: Props) {
  const currentPathname = usePathname();
  const locale = localeOrDefault(useLocale());

  const publicHref = typeof href === "string"
    ? localizedLinkHref(href, locale, currentPathname, seasonYear)
    : href;

  // Tables can expose hundreds of detail links. Do not render their server
  // components speculatively just because they enter the viewport.
  return <Link href={publicHref} prefetch={false} {...props} />;
}
