import path from "node:path";
import { defineConfig } from "vitest/config";
import { publicImages } from "./scripts/public-images";

export default defineConfig({
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  test: {
    env: { WEC_PUBLIC_IMAGE_INDEX: JSON.stringify(publicImages(path.join(__dirname, "public"))) },
    environment: "node",
    include: ["src/**/*.test.ts", "src/**/*.test.tsx"],
  },
});
