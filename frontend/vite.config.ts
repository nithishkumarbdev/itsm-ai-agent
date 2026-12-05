/// <reference types="vitest" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The backend address is never hard-coded: see src/api/config.ts (VITE_API_BASE_URL).
export default defineConfig({
  plugins: [react()],
  server: { port: 5173 },
  test: { environment: "jsdom", setupFiles: ["./src/test/setup.ts"], globals: true },
});
