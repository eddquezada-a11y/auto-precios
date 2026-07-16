import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// En dev, el frontend (5173) pega al backend directamente vía VITE_API_BASE
// (http://localhost:8000, con CORS habilitado en el backend). En producción,
// VITE_API_BASE="" y nginx proxya /api → api:8000 (mismo origen, sin CORS).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
  },
});
