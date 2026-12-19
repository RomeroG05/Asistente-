import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// En desarrollo (npm run dev) el WebSocket se reenvía al daemon de Jarvis.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/ws": { target: "ws://127.0.0.1:8765", ws: true } },
  },
  build: { outDir: "dist", emptyOutDir: true },
});
