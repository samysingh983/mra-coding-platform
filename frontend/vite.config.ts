import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In Docker, nginx proxies /api to the backend. For `npm run dev`, Vite does the same.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": "http://localhost:8000" },
  },
});
