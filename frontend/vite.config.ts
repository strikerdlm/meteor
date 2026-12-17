import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: { host: "127.0.0.1", proxy: { "/api": "http://127.0.0.1:8000" } },
  build: {
    outDir: "../meteor_auto/static",
    emptyOutDir: true,
    license: { fileName: "THIRD-PARTY.md" },
    // Keep shared Three math and geometry separable from the WebGL renderer.
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [{ name: "three-core", test: /three\.core\.js$/ }],
        },
      },
    },
  },
});
