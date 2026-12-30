import { defineConfig } from '@playwright/test';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const python = process.env.EM_E2E_PYTHON || 'python';
function workspace(port: number, apiPort: number, settings: Record<string, string>) {
  const temp = mkdtempSync(join(tmpdir(), 'em-agent-ui-'));
  const target = 'http://127.0.0.1:' + apiPort;
  return [
    {
      cwd: process.env.EM_E2E_ROOT || '..',
      command:
        '"' +
        python +
        '" -m alembic upgrade head && "' +
        python +
        '" -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port ' +
        apiPort,
      url: target + '/health',
      timeout: 100000,
      env: {
        EM_STORAGE: join(temp, 'files'),
        DATABASE_URL: 'sqlite:///' + join(temp, 'test.db'),
        ...settings,
        EM_SECURE_COOKIE: '0',
        PYTHONUTF8: '1',
      },
    },
    {
      command: 'npm run dev -- --port ' + port + ' --strictPort',
      url: 'http://127.0.0.1:' + port,
      env: { EM_API_TARGET: target },
    },
  ] as const;
}

const sdk = process.env.TEST_SOCIETY_PYTHON;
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
    ...workspace(15173, 18096, { EM_ENGINE: 'mock', EM_LLM_PROVIDER: 'offline' }),
    ...(sdk
      ? workspace(15174, 18097, {
          EM_ENGINE: 'agentsociety',
          EM_SOCIETY_PYTHON: sdk,
          EM_LLM_PROVIDER: 'http',
          EM_LLM_URL: 'http://127.0.0.1:18098/v1/chat/completions',
          EM_LLM_MODEL: 'local-review-mock',
          EM_LLM_KEY: '',
          EM_ORCHESTRATOR: 'openjiuwen',
          NO_PROXY: '127.0.0.1,localhost',
        })
      : []),
  ],
});
