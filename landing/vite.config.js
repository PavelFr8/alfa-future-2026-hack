import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { resolve } from 'node:path';

export default defineConfig({
  plugins: [react()],
  base: './',
  build: { rollupOptions: { input: { main: resolve('index.html'), analysis: resolve('analysis.html') } } },
  test: { environment: 'jsdom', include: ['tests/**/*.test.jsx'], restoreMocks: true }
});
