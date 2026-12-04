import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: 'tests/smoke',
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['github'], ['html', { open: 'never' }]] : 'list',
  use: { baseURL: process.env.BASE_URL ?? 'http://localhost:8080', trace: 'retain-on-failure', httpCredentials: process.env.BREWFORECAST_TEST_PASSWORD ? { username: process.env.BREWFORECAST_TEST_USERNAME ?? 'admin', password: process.env.BREWFORECAST_TEST_PASSWORD, send: 'always' } : undefined },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
