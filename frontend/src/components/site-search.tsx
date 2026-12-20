"use client";

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { Search } from "lucide-react";

const SearchDialog = dynamic(() => import("./search-dialog"), { ssr: false });

export function SiteSearch({ year }: { year: number }) {
  // Keep the search bundle off the initial route. Retain its catalog on reopen.
  const [open, setOpen] = useState<boolean | null>(null);
  const t = useTranslations("nav");

  // ⌘K / Ctrl+K and the `wec:open-search` custom event used by the
  // mobile hamburger menu's "Search" entry.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((prev) => !prev);
      }
    };
    const onOpen = () => setOpen(true);
    window.addEventListener("keydown", onKey);
    window.addEventListener("wec:open-search", onOpen);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("wec:open-search", onOpen);
    };
  }, []);

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="inline-flex size-8 shrink-0 items-center justify-center rounded-sm border border-border bg-secondary/40 text-muted-foreground transition-colors hover:border-foreground/30 hover:bg-secondary hover:text-foreground"
        aria-label={t("searchTitle")}
        title={`${t("search")} (⌘K)`}
      >
        <Search className="size-4" />
      </button>

      {open !== null && <SearchDialog year={year} open={open} setOpen={setOpen} />}
    </>
  );
}
