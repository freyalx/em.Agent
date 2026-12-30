import { test, expect, type Locator, type Page } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { join } from 'node:path';
import type { Trial } from '../src/api';

const roles = ['决策负责人', '业务建模专家', '方案推演专家', '分析写作专家', '独立复核专家'];
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
async function warehouse(page: Page) {
  const account = await page.request.post('/api/v1/auth/register', {
    data: { email: randomUUID() + '@example.org', password: randomUUID(), nickname: '林主管' },
  });
  expect(account.ok()).toBeTruthy();
  await page.goto('/workbench');
  await button(page, '体验仓储案例（推荐）').click();
  await expect(page.locator('.guide')).toContainText('120 单');
}

const sizes = [
  [1280, 800],
  [1440, 900],
  [1920, 1080],
];
const iconKinds = ['lead', 'modeling', 'simulation', 'analyst', 'reviewer'];
async function checkIcons(list: Locator, size: number) {
  const icons = list.locator('li .role-icon');
  await expect(icons.locator('svg')).toHaveCount(5);
  expect(
    await icons.evaluateAll((nodes) => nodes.map((node) => node.getAttribute('data-role'))),
  ).toEqual(iconKinds);
  for (const icon of await icons.all()) {
    await expect(icon.locator('svg')).toBeVisible();
    await expect(icon).toHaveAttribute('aria-hidden', 'true');
    await expect(icon).toHaveText('');
    const geometry = await icon.evaluate((node) => {
      const box = node.getBoundingClientRect();
      const name = node.nextElementSibling!;
      const label = name.getBoundingClientRect();
      return {
        tag: name.tagName,
        size: [box.width, box.height],
        gap: label.left - box.right,
        offset: Math.abs(box.top + box.height / 2 - label.top - label.height / 2),
      };
    });
    expect(geometry.tag).toBe('B');
    expect(geometry.size).toEqual([size, size]);
    expect(geometry.gap).toBeGreaterThanOrEqual(-1);
    expect(geometry.offset).toBeLessThanOrEqual(4);
  }
}

async function roleView(page: Page, list: Locator, name: string) {
  const dir = process.env.EM_WORKBENCH_10_EVIDENCE;
  if (!dir) return;
  await list.evaluate((node) => node.scrollIntoView({ block: 'center' }));
  await expect(list.locator('.role-icon').first()).toBeInViewport({ ratio: 1 });
  await expect(list.locator('.role-icon').last()).toBeInViewport({ ratio: 1 });
  await capture(page, name, dir);
}

async function checkThemes(page: Page, list: Locator) {
  await page.setViewportSize({ width: 1440, height: 900 });
  const lead = list.locator('[data-role=lead]');
  await expect(lead).toHaveCSS('color', 'rgb(0, 85, 255)');
  await roleView(page, list, '01_review_roles_tech');
  for (const theme of ['深海夜航', '暖沙纸墨', '蓝白科技']) {
    await page.locator('.top .account').click();
    await page.locator('.drop-theme-trigger').click();
    await page.getByRole('radio', { name: new RegExp(theme) }).click();
    await page.locator('.veil').click({ position: { x: 4, y: 4 } });
    await expect(lead).toHaveCSS(
      'color',
      theme === '深海夜航' ? 'rgb(96, 165, 250)' : 'rgb(0, 85, 255)',
    );
    if (theme === '深海夜航') await roleView(page, list, '02_review_roles_midnight');
  }
}

async function checkWidths(page: Page) {
  for (const [width, height] of sizes) {
    await page.setViewportSize({ width, height });
    for (const collapsed of [false, true]) {
      const toggle = page.getByTitle(collapsed ? '展开项目栏' : '收起项目栏');
      await expect(toggle).toBeVisible();
      for (const hidden of [false, true]) {
        const overflow = await page
          .locator(
            'html,body,.shell,.shell-body,.top,.rail,.workspace,.stage,main,.guide,.brief,.plan-comparison,.views,.trusted-review,.review-line,.review-roles,.review-roles li,.role-title,.role-head,.checkpoints,.deck,.run-panel,.insights,.metric-grid,.cost-grid,.assistant,.conversation,.bubble,.swarm-card,.ledger,.swarm-card li,.proposal',
          )
          .evaluateAll((nodes) =>
            nodes
              .filter((n) => n.scrollWidth > n.clientWidth)
              .map((n) => [n.className || n.tagName, n.scrollWidth - n.clientWidth]),
          );
        expect(
          overflow,
          width + '×' + height + ' collapsed=' + collapsed + ' hidden=' + hidden,
        ).toEqual([]);
        await button(page, hidden ? '展开 AI 助手' : '收起 AI 助手').click();
      }
      await toggle.click();
    }
  }
}

async function capture(page: Page, name: string, dir = process.env.EM_POLISH6_EVIDENCE) {
  if (!dir) return;
  await page.locator('.toast').waitFor({ state: 'hidden' });
  await page.evaluate(() => document.fonts.ready.then(() => true));
  await page.mouse.move(0, 0);
  await page.screenshot({ path: join(dir, name + '.png'), animations: 'disabled' });
}

test('离线评审引导、退回节点和自适应容量筛选', async ({ page }) => {
  await warehouse(page);
  // Supply a same-cohort historical observation. The API computes the relative error.
  const baseline = await page.getByLabel('参照方案', { exact: true }).inputValue();
  await page.route('**/projects/*/snapshots', (route) => {
    const body = route.request().postDataJSON();
    body.conditions.extra_conditions.history = {
      source: '仓储回测测试样本',
      plan_version_id: baseline,
      horizon_minutes: 480,
      counts: { 普通出库单: 96, 易碎品出库单: 24 },
      metrics: [{ metric: 'response_time_minutes', unit: 'minutes', value: 1 }],
    };
    return route.continue({ postData: JSON.stringify(body) });
  });
  await page.route('**/review?mode=full', (route) => route.fulfill({ status: 503 }), { times: 1 });
  await button(page, '确认条件并启动仿真').click();
  const bar = page.locator('.trusted-review');
  await expect(bar).toContainText('复核暂不可用', { timeout: 45000 });
  await button(page, '重新核验').click();
  await expect(bar).toContainText('已拦截自动推荐', { timeout: 45000 });
  await button(page, '核验与 C0–C6').click();
  await expect(bar.locator('.issue').first()).toContainText('缺少真实 SDK 执行回执');
  await expect(bar.locator('[data-status="需重查"]')).toHaveCount(3);
  await expect(bar.locator('.history')).toContainText('实测 1 分钟');
  await checkIcons(bar.locator('.review-roles'), 22);
  await expect(bar.locator('.history .risk')).toContainText('相对偏差');
  await checkWidths(page);
  await bar.getByRole('button', { name: '五角色评审' }).click();
  await expect(page.locator('dialog')).toContainText('需使用 HTTP 模型');
  await button(page, '配置 HTTP 模型').click();
  await expect(page.locator('dialog.model-picker')).toContainText('选择 AI 模型');
  await page.keyboard.press('Escape');
  await button(page, '方案共创').click();
  const table = page.locator('.plan-comparison');
  await expect(table.locator('.valid')).toHaveCount(3);
  await expect(table.locator('.capacity-badge')).toHaveCount(0);
  await button(page, 'AI 智能生成多套候选方案').click();
  await expect(page.locator('.proposal .capacity-badge')).toBeVisible({ timeout: 25000 });
  await button(page, '一键全部建为草稿').click();
  await expect(table.locator('.capacity-badge')).toBeVisible();
  await checkWidths(page);
  await table.getByLabel('自适应容量筛选说明').focus();
  await expect(page.getByRole('tooltip')).toContainText('逐单复核负担');
});

async function checkEngineDisplay(page: Page) {
  const legacy = /agentsociety|2\.9\.3/i;
  await button(page, '使用帮助').click();
  await expect(page.getByRole('dialog')).toContainText('执行方式 · em.Sim');
  await expect(page.locator('body')).not.toContainText(legacy);
  await page.keyboard.press('Escape');

  const audit = page.locator('.views .audit');
  await expect(audit.locator('summary')).toHaveText('openJiuwen & em.Sim 执行记录');
  await audit.locator('summary').click();
  await expect(audit.getByText(/em\.Sim · 调度 .+? · 业务事件 \d+/).first()).toBeVisible();
  await expect(audit).toContainText(/步数 \d+/);
  const methods = page.locator('.methods');
  await methods.locator('summary').click();
  await expect(methods).toContainText('em.Sim · 运行时段');
  await expect(methods.getByText(/em\.Sim\s*调度岗位智能体。/)).toBeVisible();
  await expect(methods).not.toContainText('演示数据');
  await expect(page.locator('body')).not.toContainText(legacy);

  await button(page, '保存报告').click();
  await button(page, '确认保存报告').click();
  const report = page.locator('dialog.document-view');
  await expect(report.locator('.summary-band')).toContainText('em.Sim');
  await expect(report.locator('thead .source')).toHaveText(['em.Sim', 'em.Sim', 'em.Sim']);
  await report.getByText('完整报告原文与计算依据', { exact: true }).click();
  const original = report.locator('.pre');
  await expect(original).toBeVisible();
  await expect(original).toContainText(/执行来源 · em\.Sim · \d+ 步 · \d+ 条事件/);
  await expect(report).not.toContainText(legacy);
  const downloading = page.waitForEvent('download');
  await button(page, '下载 Markdown').click();
  const file = await downloading;
  const markdown = await readFile(await file.path(), 'utf-8');
  expect(markdown).toBe(await original.textContent());
  expect(markdown).not.toMatch(legacy);
}

test.describe('真实 SDK 与回环 HTTP', () => {
  test.skip(!process.env.TEST_SOCIETY_PYTHON, '需配置独立 AgentSociety 解释器 TEST_SOCIETY_PYTHON');
  test.use({ baseURL: 'http://127.0.0.1:15174', viewport: { width: 1920, height: 1080 } });

  test('整轮确认后由 openJiuwen SwarmFlow 交接五次，单因素复验复用原参照', async ({ page }) => {
    test.slow();
    const calls: string[] = [];
    const server = createServer(async (req, res) => {
      let raw = '';
      for await (const part of req) raw += part;
      const body = JSON.parse(raw);
      const [system, user] = body.messages;
      calls.push(system.content);
      const data = JSON.parse(user.content);
      if (
        req.url !== '/v1/chat/completions' ||
        body.model !== 'local-review-mock' ||
        body.stream ||
        body.response_format?.type !== 'json_object' ||
        data.前序交付?.length !== calls.length - 1 ||
        !system.content.startsWith('你是' + roles[calls.length - 1])
      ) {
        res.writeHead(400).end();
        return;
      }
      const option = calls.length === 1 ? '平均办结时长' : calls.length === 4 ? '整班预算' : '';
      const choice = Object.keys(data.选项).find((key) => data.选项[key].includes(option));
      const content = '```json\n' + JSON.stringify({ choice }) + '\n```';
      res.setHeader('Content-Type', 'application/json');
      res.end(
        JSON.stringify({
          choices: [{ message: { role: 'assistant', content } }],
          usage: { total_tokens: 128 },
        }),
      );
    });
    await new Promise<void>((resolve, reject) =>
      server.once('error', reject).listen(18098, '127.0.0.1', resolve),
    );
    try {
      const errors: string[] = [];
      const payloads: unknown[] = [];
      page.on('pageerror', (e) => errors.push(e.message));
      page.on('request', (req) => {
        if (req.method() === 'POST' && req.url().endsWith('/messages'))
          payloads.push(req.postDataJSON());
      });
      await warehouse(page);
      await button(page, '确认条件并启动仿真').click();
      const bar = page.locator('.trusted-review');
      const review = bar.getByRole('button', { name: '五角色评审' });
      await expect(bar).toContainText('全流程可信复核通过', { timeout: 150000 });
      const id = await page.getByLabel('切换对比').inputValue();
      await expect(bar.locator('.review-roles')).toHaveCount(0);
      await expect(page.locator('.reused-baseline')).toHaveCount(0);
      await checkWidths(page);
      await page.getByLabel('按业务类型查看').selectOption('普通出库单');
      await page.locator('.quick').getByRole('button', { name: '五角色评审' }).click();
      await expect(page.locator('dialog')).toContainText('仅比较整轮结果');
      expect(payloads).toHaveLength(0);
      await button(page, '清除筛选并继续').click();
      await expect(page.getByLabel('按业务类型查看')).toHaveValue('');
      await expect(button(page, '确认发起五角色评审')).toBeEnabled();
      await expect(page.locator('.reply').last()).toContainText('继续请输入');
      await page.keyboard.press('Escape');
      expect(calls).toHaveLength(0);
      await button(page, '追因复盘').click();
      await expect(bar).toContainText('全流程可信复核通过');
      await button(page, '核验与 C0–C6').click();
      await expect(bar.locator('.review-roles b')).toHaveText(roles);
      await checkIcons(bar.locator('.review-roles'), 22);
      await checkThemes(page, bar.locator('.review-roles'));
      await expect(bar.locator('.checkpoints b')).toHaveText(
        ['输入', '制度', '模型', '方案', '运行', '指标', '报告'].map(
          (label, i) => 'C' + i + ' ' + label,
        ),
      );
      await expect(bar.locator('[data-status="已复用"]')).toHaveCount(7);
      await expect(page.locator('.takeaway')).toBeVisible();
      await checkWidths(page);
      await capture(page, '01_trusted_review_bar');
      await button(page, '核验与 C0–C6').click();
      await button(page, '收起 AI 助手').click();
      await review.click();
      const dialog = page.locator('dialog');
      await expect(dialog).toContainText('3 套方案');
      await expect(dialog).toContainText('local-review-mock');
      await expect(dialog).toContainText('最多 5 次模型请求');
      for (const [width, height] of sizes) {
        await page.setViewportSize({ width, height });
        expect(await dialog.evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0);
      }
      expect(calls).toHaveLength(0);
      await capture(page, '02_swarm_review_confirm');
      await button(page, '确认发起五角色评审').click();
      const card = page.locator('.assistant .reply .swarm-card');
      await expect(card).toContainText('openJiuwen SwarmFlow · decision-review-team', {
        timeout: 45000,
      });
      await expect(card.locator('li b')).toHaveText(roles);
      await expect(card.locator('.chip')).toContainText('需确认增量预算');
      await expect(card.locator('.ledger span')).toHaveText(['5 次调用', '640 tokens', /\d+.*s/]);
      await expect(card).not.toContainText('0 元');
      expect(calls).toHaveLength(5);
      expect(payloads).toEqual(
        ['五角色评审', '确认五角色评审'].map((text, i) => ({
          client_id: expect.any(String),
          step: i + 4,
          text,
          experiment_id: id,
          auto_attach_documents: false,
        })),
      );
      await expect(card).toBeInViewport({ ratio: 1 });
      await capture(page, '03_swarm_review_handoff');
      await page.setViewportSize({ width: 1440, height: 900 });
      await checkIcons(card, 20);
      await roleView(page, card, '03_swarm_card_roles');
      await checkWidths(page);
      const sourceRun = await page.getByLabel('分析方案').inputValue();
      await button(page, '详细设置').click();
      await button(page, '配置复验').click();
      await button(page, '确认启动复验').click();
      await expect(page).toHaveURL(/\/4$/);
      await button(page, '返回简明视图').click();
      await expect(bar).toContainText('全流程可信复核通过', { timeout: 150000 });
      const retestId = await page.getByLabel('切换对比').inputValue();
      const trial: Trial = await (await page.request.get('/api/v1/experiments/' + retestId)).json();
      expect(trial.parent_experiment_id).toBe(id);
      expect(trial.runs.find((r) => r.is_baseline)?.execution?.reused_from_run_id).toBe(sourceRun);
      await expect(card).toContainText('历史评审 · 方案对比 1');
      await expect(page.locator('.deck .reused-baseline')).toHaveText('复用原参照');
      await expect(page.locator('.deck .live-values')).toHaveCount(2, { timeout: 30000 });
      await checkWidths(page);
      await capture(page, '04_reused_baseline_and_adaptive');
      await button(page, '追因复盘').click();
      await expect(page.locator('.cost-grid .reused-baseline')).toBeVisible();
      await checkWidths(page);
      await page.getByLabel('复用原参照说明').focus();
      await expect(page.getByRole('tooltip')).toContainText('避免重复仿真');
      await page.keyboard.press('Escape');
      await page.getByLabel('切换对比').selectOption(id);
      await expect(bar).toContainText('全流程可信复核通过');
      await expect(page.locator('.metric-grid .sample')).toHaveCount(9);
      await expect(page.locator('.reused-baseline')).toHaveCount(0);
      await checkEngineDisplay(page);
      await page.reload();
      await expect(card.locator('li b')).toHaveText(roles);
      await expect(card.locator('.ledger')).toContainText('640 tokens');
      expect(payloads).toHaveLength(2);
      expect(calls).toHaveLength(5);
      expect(errors).toEqual([]);
    } finally {
      server.close();
    }
  });
});
