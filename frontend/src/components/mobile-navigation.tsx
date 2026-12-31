"use client";

import type { RefObject } from "react";
import { useTranslations } from "next-intl";
import { Search } from "lucide-react";
import { PublicLink } from "@/components/public-link";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { cn } from "@/lib/utils";
import { NAV_LINKS, isActive } from "./navigation-links";

type Props = {
  seasonYear: number;
  activePathname: string;
  open: boolean;
  setOpen: (open: boolean) => void;
  trigger: RefObject<HTMLButtonElement | null>;
};

export default function MobileNavigation({ seasonYear, activePathname, open, setOpen, trigger }: Props) {
  const t = useTranslations("nav");
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetContent
        side="right"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          trigger.current?.focus({ preventScroll: true });
        }}
        closeLabel={t("closeMenu")}
        className="overflow-hidden border-l border-border bg-popover data-[side=right]:w-80"
      >
        <SheetTitle className="sr-only">{t("navigation")}</SheetTitle>
        <SheetDescription className="sr-only">
          {t("navigationDescription")}
        </SheetDescription>
        <nav className="flex min-h-0 flex-1 flex-col gap-1 overflow-y-auto overscroll-contain p-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-12">
          <button
            type="button"
            onClick={() => {
              setOpen(false);
              // Defer dispatch so the sheet's close animation finishes
              // before the search dialog mounts and steals focus.
              setTimeout(
                () => window.dispatchEvent(new Event("wec:open-search")),
                150,
              );
            }}
            className="mb-3 flex items-center gap-2 rounded-sm border border-border bg-secondary/40 px-3 py-2.5 text-left text-sm text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
          >
            <Search className="size-4" />
            <span>{t("search")}</span>
          </button>
          {NAV_LINKS.map(({ href, key }) => {
            const active = isActive(activePathname, href);
            return (
              <PublicLink
                key={href}
                href={href}
                seasonYear={seasonYear}
                onClick={() => setOpen(false)}
                className={cn(
                  "border-l-2 border-transparent px-3 py-2.5 text-base transition-colors",
                  active
                    ? "border-[var(--racing-red)] bg-secondary/60 text-foreground"
                    : "text-muted-foreground hover:border-foreground/25 hover:bg-secondary/60 hover:text-foreground",
                )}
              >
                {t(key)}
              </PublicLink>
            );
          })}
        </nav>
      </SheetContent>
    </Sheet>
  );
}
