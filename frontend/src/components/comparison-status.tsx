"use client";

import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";

export function ComparisonLoading() {
  const t = useTranslations("nav");
  return <p role="status" className="py-6 text-sm text-muted-foreground">{t("loading")}</p>;
}

export function ComparisonStatus({ loading, failed, retry }: {
  loading: boolean;
  failed: boolean;
  retry: () => void;
}) {
  const t = useTranslations("common");
  return (
    <>
      {loading && <ComparisonLoading />}
      {failed && (
        <div className="flex items-center gap-3 text-sm text-muted-foreground">
          <p role="alert">{t("renderError")}</p>
          <Button variant="outline" size="sm" onClick={retry}>{t("tryAgain")}</Button>
        </div>
      )}
    </>
  );
}
