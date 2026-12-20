"use client";

import dynamic from "next/dynamic";
import type { ComponentType } from "react";
import { NearViewport } from "./near-viewport";

// Keep chart code out of the first response, including when a comparison
// has no selection. Reserve the same space until the chart is ready.
function deferred<Props extends object>(Chart: ComponentType<Props>, height: number) {
  return function DeferredChart(props: Props) {
    return (
      <div style={{ minHeight: height }}>
        <NearViewport fallback={<div style={{ height }} aria-hidden />}>
          <Chart {...props} />
        </NearViewport>
      </div>
    );
  };
}

export const FormChart = deferred(
  dynamic(() => import("./form-chart").then((m) => m.FormChart), { ssr: false }),
  200,
);

export const FormCompareChart = deferred(
  dynamic(() => import("./form-compare-chart").then((m) => m.FormCompareChart), { ssr: false }),
  280,
);

export const ProgressionChart = deferred(
  dynamic(() => import("./progression-chart").then((m) => m.ProgressionChart), { ssr: false }),
  280,
);

export const CarProgressionCard = deferred(
  dynamic(() => import("./car-progression-card").then((m) => m.CarProgressionCard), { ssr: false }),
  200,
);

export const RoundPodiumChart = deferred(
  dynamic(() => import("./round-podium-chart").then((m) => m.RoundPodiumChart), { ssr: false }),
  180,
);
