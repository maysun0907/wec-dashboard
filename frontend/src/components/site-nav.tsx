"use client";

import dynamic from "next/dynamic";
import { useRef, useState } from "react";
import { usePathname } from "next/navigation";
import { useTranslations } from "next-intl";
import { Menu } from "lucide-react";
import { PublicLink } from "@/components/public-link";
import { Button } from "@/components/ui/button";
import { NAV_LINKS, isActive } from "./navigation-links";
import { cn } from "@/lib/utils";
import { parsePublicPath } from "@/lib/public-routing";

const MobileNavigation = dynamic(() => import("./mobile-navigation"), { ssr: false });

/** Desktop horizontal nav. Hidden below lg; on smaller screens use <MobileMenu />. */
export function SiteNav({ seasonYear }: { seasonYear: number }) {
  const pathname = usePathname();
  const activePathname = parsePublicPath(pathname)?.internalPath ?? pathname;
  const t = useTranslations("nav");
  return (
    <nav className="hidden min-w-0 flex-1 items-center gap-0.5 overflow-x-auto text-[11px] font-semibold uppercase tracking-[0.08em] scrollbar-none lg:flex">
      {NAV_LINKS.map(({ href, key }) => {
        const active = isActive(activePathname, href);
        return (
          <PublicLink
            key={href}
            href={href}
            seasonYear={seasonYear}
            className={cn(
              "shrink-0 border-b-2 border-transparent px-2.5 py-2 transition-colors xl:px-3",
              active
                ? "border-[var(--racing-red)] text-foreground"
                : "text-muted-foreground hover:border-foreground/25 hover:text-foreground",
            )}
          >
            {t(key)}
          </PublicLink>
        );
      })}
    </nav>
  );
}

/** Hamburger trigger + sheet content. Renders only below lg so it can
 *  sit at the rightmost end of the header without crowding the desktop
 *  layout. */
export function MobileMenu({ seasonYear }: { seasonYear: number }) {
  const pathname = usePathname();
  const activePathname = parsePublicPath(pathname)?.internalPath ?? pathname;
  const t = useTranslations("nav");
  const trigger = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState<boolean | null>(null);

  return (
    <>
      <Button
        type="button"
        ref={trigger}
        variant="ghost"
        size="icon"
        data-mobile-menu-trigger
        className="inline-flex shrink-0 border border-border/90 bg-secondary/55 text-foreground shadow-sm hover:border-foreground/35 hover:bg-secondary lg:hidden"
        aria-label={t("openMenu")}
        aria-haspopup="dialog"
        aria-expanded={open === true}
        title={t("openMenu")}
        onClick={() => setOpen(true)}
      >
        <Menu className="size-5" />
      </Button>
      {open !== null && (
        <MobileNavigation
          seasonYear={seasonYear}
          activePathname={activePathname}
          open={open}
          setOpen={setOpen}
          trigger={trigger}
        />
      )}
    </>
  );
}
