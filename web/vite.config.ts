import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { viteSingleFile } from "vite-plugin-singlefile";

// One self-contained HTML file: the page must work offline with no other requests.
export default defineConfig({
  plugins: [react(), viteSingleFile()],
  build: { target: "es2020", chunkSizeWarningLimit: 4000 },
});
