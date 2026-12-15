import { defineConfig } from '@playwright/test';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const temp = mkdtempSync(join(tmpdir(), 'em-agent-ui-'));
const python = process.env.EM_E2E_PYTHON || 'python';
export default defineConfig({
  testDir: './tests',
  workers: 1,
  timeout: 120000,
  use: {
    baseURL: 'http://127.0.0.1:15173',
    viewport: { width: 1672, height: 941 },
    channel: process.env.EM_BROWSER || (process.platform === 'linux' ? 'chromium' : 'chrome'),
    launchOptions: process.env.EM_CHROMIUM ? { executablePath: process.env.EM_CHROMIUM } : {},
    screenshot: 'only-on-failure',
  },
  webServer: [
    {
      cwd: process.env.EM_E2E_ROOT || '..',
      command:
        '"' +
        python +
        '" -m alembic upgrade head && "' +
        python +
        '" -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 18096',
      url: 'http://127.0.0.1:18096/health',
      timeout: 100000,
      env: {
        EM_STORAGE: join(temp, 'files'),
        DATABASE_URL: 'sqlite:///' + join(temp, 'test.db'),
        EM_ENGINE: 'mock',
        EM_LLM_PROVIDER: 'offline',
        EM_SECURE_COOKIE: '0',
        PYTHONUTF8: '1',
      },
    },
    {
      command: 'npm run dev -- --port 15173 --strictPort',
      url: 'http://127.0.0.1:15173',
      env: { EM_API_TARGET: 'http://127.0.0.1:18096' },
    },
  ],
});
