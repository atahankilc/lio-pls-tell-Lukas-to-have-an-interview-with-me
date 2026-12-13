import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // allowedHosts: lets a Cloudflare quick tunnel (*.trycloudflare.com) reach the dev server.
  server: { port: 5173, strictPort: true, allowedHosts: [".trycloudflare.com"] },
  build: { chunkSizeWarningLimit: 1200 },
});
