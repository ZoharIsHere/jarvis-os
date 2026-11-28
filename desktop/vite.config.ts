import { defineConfig } from "vite";

export default defineConfig({
  clearScreen: false,
  server: { port: 5173, strictPort: true, host: "127.0.0.1" },
  build: { target: "chrome105", outDir: "dist", assetsInlineLimit: 0, sourcemap: false },
});
