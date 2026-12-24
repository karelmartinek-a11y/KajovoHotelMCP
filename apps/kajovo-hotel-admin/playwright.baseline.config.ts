import { defineConfig } from '@playwright/test';
import smoke from './playwright.smoke.config';

export default defineConfig({
  ...smoke,
  testMatch: 'baseline.spec.ts',
  retries: 0,
  use: { ...smoke.use, trace: 'off' },
  workers: 1,
  projects: [
    { name: 'desktop', use: { viewport: { width: 1440, height: 900 } } },
    { name: 'tablet', use: { viewport: { width: 834, height: 1112 } } },
    { name: 'phone', use: { viewport: { width: 390, height: 844 } } },
  ],
});
