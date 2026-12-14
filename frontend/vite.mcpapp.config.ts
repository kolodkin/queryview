import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// run_sql's MCP Apps view (src/mcpApp.tsx): one classic script the backend
// inlines into the ui:// HTML resource, so the view loads nothing else.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  define: { 'process.env.NODE_ENV': '"production"' },
  build: {
    outDir: 'dist',
    emptyOutDir: false,
    copyPublicDir: false,
    lib: {
      entry: 'src/mcpApp.tsx',
      formats: ['iife'],
      name: 'QvMcpApp',
      fileName: () => 'mcp_app.js',
    },
  },
})
