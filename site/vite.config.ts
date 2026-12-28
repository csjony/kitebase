import { defineConfig } from "vite";

export default defineConfig({
  base: process.env.KITEBASE_BASE ?? "/kitebase/",
  optimizeDeps: { exclude: ["@electric-sql/pglite"] },
  build: { target: "es2022" },
});
