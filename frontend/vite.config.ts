import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
const ancestors = process.env.TEAMS_FRAME_ANCESTORS || 'https://teams.microsoft.com https://*.teams.microsoft.com https://*.office.com https://*.cloud.microsoft https://*.skype.com'
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, headers: { 'Content-Security-Policy': `frame-ancestors 'self' ${ancestors}` } },
})
