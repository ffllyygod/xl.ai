import { defineConfig } from 'vite';
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react';

export default defineConfig({
  envDir: '..',
  // Only this one Clerk key is public. The secret key never matches.
  envPrefix: ['VITE_', 'NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY'],
  plugins: [
    react(),
    tailwindcss()
  ],
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
});
