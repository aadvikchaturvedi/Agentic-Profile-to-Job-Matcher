import { defineConfig } from "vite";

export default defineConfig({
  base: "./",
  build: {
    target: "chrome123",
    modulePreload: { polyfill: false },
    rollupOptions: {
      input: { sidepanel: "sidepanel.html", background: "src/background.ts" },
      output: {
        // The manifest needs a fixed name for the service worker.
        entryFileNames: (c) => (c.name === "background" ? "background.js" : "assets/[name]-[hash].js"),
      },
    },
  },
});
