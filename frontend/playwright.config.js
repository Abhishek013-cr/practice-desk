// End-to-end UI tests against a running stack with seeded demo data.
//   PD_BASE_URL=http://localhost:8000 PD_PASSWORD=<demo password> npx playwright test
import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  timeout: 90_000,
  // a fresh (cache-miss) answer on a deployed stack includes network round-trips to the database
  expect: { timeout: 30_000 },
  workers: 1,
  reporter: [['list']],
  use: { baseURL: process.env.PD_BASE_URL || 'http://localhost:8000', screenshot: 'only-on-failure' },
})
