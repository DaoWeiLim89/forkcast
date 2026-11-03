import { defineConfig } from "vite";

// Production builds are served by Apache under the course subpath. Local
// development stays at "/" so the existing dev workflow and API proxy still
// work unchanged.
const DEPLOY_BASE = "/cse30246/forkcast/app/";

export default defineConfig(({ command }) => ({
  base: command === "build" ? DEPLOY_BASE : "/",
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8345",
    },
  },
}));
