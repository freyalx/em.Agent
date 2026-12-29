import { expect, test, type Page } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { join } from 'node:path';
import { highlight } from '../src/domain/highlight';
import type { Insights } from '../src/domain/insights';
import { fmt } from '../src/domain/metrics';

const goal = [
  '**重点**：AI 预审缩短了等待时间，但运营成本上升。建议先在普通订单中试点。',
  '- 平均办结时长从35.45分钟[E1]降至**6.59分钟[E3]**。\n- 复核累计等待从1767.51分钟[E1]降至126.34分钟[E3]。\n- 运营成本从503.10元[E1]升至668.10元[E3]。',
  '人工工时均为240.00分钟[E2][E4]，整班预算仍为228.10元[E1][E3]。',
  '**决策边界**：缺少现行纯人工方案对照，暂不能据此判断全面推广的净收益。',
].join('\n\n');
const cause = [
  '**关键线索**：工单24在复核环节等待，瓶颈可能来自高峰时段的集中转交。',
  '1. **记录**：复核累计等待从1767.51分钟[E1]降至126.34分钟[E3]，运营成本从503.10元[E1]升至668.10元[E3]。\n2. **制度约束**：《订单审核制度.txt》第4至5行规定，异常订单仍须主管复核。',
  '建议串联任务 12 与 task-50 的处理记录，核对分流前后的人工负担【E2，E4】。',
].join('\n\n');

test('按分句判断指标极性，保留原文与混合证据的顺序', () => {
  const line =
    '解决率从80%[E1]提升至约95%；完成率下降至70%。等待缩短约3分钟，成本增加至CNY 120。吞吐达到120 单；节省¥20。';
  const tokens = highlight(line)[0].lines[0].tokens;
  expect(tokens.map((t) => t.text).join('')).toBe(line);
  expect(tokens.filter((t) => t.kind === 'good').map((t) => t.text)).toEqual([
    '95%',
    '3分钟',
    '120 单',
    '¥20',
  ]);
  expect(tokens.filter((t) => t.kind === 'warn').map((t) => t.text)).toEqual(['70%', 'CNY 120']);
  const parts = highlight(
    '**《核验规则》第2—4页**【E1、E2】[E3]工单#24，排队积压、过载、严重排队、越权。',
  )[0].lines[0].tokens;
  expect(parts[0]).toMatchObject({ kind: 'ref', bold: true, text: '《核验规则》第2—4页' });
  expect(parts.flatMap((t) => t.ids || [])).toEqual(['E1', 'E2', 'E3']);
  expect(parts.filter((t) => t.kind === 'warn').map((t) => t.text)).toEqual([
    '排队积压',
    '过载',
    '严重排队',
    '越权',
  ]);
});

const desktop = { width: 1440, height: 900 };
test.use({ viewport: desktop, reducedMotion: 'reduce' });
async function capture(page: Page, name: string) {
  const dir = process.env.EM_WORKBENCH_11_EVIDENCE;
  if (!dir) return;
  await page.locator('.toast').waitFor({ state: 'hidden' });
  await page.evaluate(() => document.fonts.ready);
  await page.locator('.next-reading').evaluate((el) => el.scrollIntoView({ block: 'center' }));
  await page.mouse.move(0, 0);
  await page.screenshot({ path: join(dir, name + '.png'), animations: 'disabled' });
}

async function widths(page: Page) {
  for (const [width, height] of [
    [1280, 800],
    [1920, 1080],
    [1440, 900],
  ]) {
    await page.setViewportSize({ width, height });
    const overflow = await page
      .locator('html,body,.shell,.workspace,main,.guide,.next-reading,.insight,.e-summary')
      .evaluateAll((nodes) =>
        nodes
          .filter((n) => n.scrollWidth > n.clientWidth)
          .map((n) => [n.className, n.scrollWidth - n.clientWidth]),
      );
    expect(overflow, String(width)).toEqual([]);
  }
}

test('目标与原因分析共享真实证据，跨主题和筛选安全展示', async ({ page }) => {
  const account = await page.request.post('/api/v1/auth/register', {
    data: { email: randomUUID() + '@example.org', password: randomUUID(), nickname: '林主管' },
  });
  expect(account.ok()).toBeTruthy();
  const button = (name: string) => page.getByRole('button', { name, exact: true });
  let reply = goal;
  await page.route('**/conversations/*/messages', (route) =>
    route.request().method() === 'POST'
      ? route.fulfill({ json: { reply_id: randomUUID() } })
      : route.continue(),
  );
  await page.route('**/messages/*/stream', (route) =>
    route.fulfill({
      contentType: 'text/event-stream',
      body:
        'event: snapshot\ndata: ' +
        JSON.stringify({ text: reply }) +
        '\n\nevent: done\ndata: {}\n\n',
    }),
  );
  await page.goto('/workbench');
  await button('创建客服示例').click();
  await button('模拟对比').click();
  let requests = 0;
  page.on('request', (req) => {
    if (req.url().endsWith('/insights')) requests++;
  });
  const response = page.waitForResponse((r) => r.url().endsWith('/insights'));
  await button('确认条件并启动仿真').click();
  const bank: Insights['evidence_bank'] = (await (await response).json()).evidence_bank;
  const card = page.locator('.next-reading .insight');
  const proof = card.locator('.e-summary');
  await expect(card.locator('.hl-metric').first()).toBeVisible();
  await button('请 AI 分析').click();
  await expect(card.locator('.hl-good')).toHaveText(['6.59分钟', '126.34分钟']);
  await expect(card.locator('.hl-warn')).toHaveText(['668.10元', '缺少现行纯人工方案对照']);
  await expect(card.locator('.hl-metric')).toHaveText([
    '35.45分钟',
    '1767.51分钟',
    '503.10元',
    '240.00分钟',
    '228.10元',
  ]);
  await expect(card.locator('ul li')).toHaveCount(3);
  await expect(card.locator('.hl-bold').first()).toHaveText('重点');
  await expect(card).not.toContainText(/\[E\d+\]|\*\*/);
  await expect(card.locator('button.e-pill')).toHaveText([
    'E1',
    'E3',
    'E1',
    'E3',
    'E1',
    'E3',
    'E2',
    'E4',
    'E1',
    'E3',
  ]);
  async function verify(id: string) {
    const pill = card.getByRole('button', { name: id, exact: true }).first();
    await pill.click();
    await expect(pill).toHaveAttribute('aria-expanded', 'true');
    await expect(proof).toContainText(id + ' · ');
    const value = bank[id].metrics!.response_time_minutes;
    expect(value).not.toBeNull();
    await expect(proof).toContainText('平均办结 ' + fmt({ value, unit: 'minutes' }));
    await pill.click();
    await expect(proof).toHaveCount(0);
  }
  await verify('E1');
  await widths(page);
  await capture(page, '01_goal_achievement_highlight_tech');
  reply = cause;
  await button('追因复盘').click();
  await button('AI 深度复盘解读').click();
  await expect(card.locator('.hl-ref')).toHaveText([
    '工单24',
    '《订单审核制度.txt》第4至5行',
    '任务 12',
    'task-50',
  ]);
  await expect(card.locator('.hl-warn')).toHaveText(['瓶颈', '668.10元']);
  await expect(card.locator('ol li')).toHaveCount(2);
  await verify('E3');
  await card.getByRole('button', { name: 'E3', exact: true }).first().click();
  await widths(page);
  await capture(page, '02_cause_analysis_highlight_evidence');
  for (const [theme, name] of [
    ['tech', '蓝白科技'],
    ['midnight', '深海夜航'],
    ['warm', '暖沙纸墨'],
  ]) {
    if (theme !== 'tech') {
      await page.locator('.top .account').click();
      await page.locator('.drop-theme-trigger').click();
      await page.getByRole('radio', { name: new RegExp(name) }).click();
      await page.locator('.veil').click({ position: { x: 4, y: 4 } });
    }
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    for (const [selector, token] of [
      ['.hl-good', 'success'],
      ['.hl-warn', 'warning'],
      ['.hl-metric', 'accent-text'],
      ['.hl-ref', 'ink'],
      ['.e-pill', 'blue'],
    ]) {
      const color = await page.evaluate(
        (key) =>
          getComputedStyle(document.documentElement)
            .getPropertyValue('--' + key)
            .trim(),
        token,
      );
      const rgb = color
        .slice(1)
        .match(/../g)!
        .map((hex) => parseInt(hex, 16))
        .join(', ');
      await expect(card.locator(selector).first()).toHaveCSS('color', 'rgb(' + rgb + ')');
    }
    await widths(page);
    if (theme === 'midnight') await capture(page, '03_insight_highlight_midnight');
  }
  expect(requests).toBe(1);
  reply = '<img src=x> 《' + 'a'.repeat(250) + '.txt》第3行 [E99]';
  await button('AI 深度复盘解读').click();
  await expect(card).toContainText('<img src=x>');
  await expect(card.locator('img')).toHaveCount(0);
  await expect(card.locator('span.e-pill')).toHaveText('E99');
  await expect(proof).toHaveCount(0);
  await widths(page);

  // An unavailable category must never display the previous category's evidence.
  await page.route('**/insights?business_category=*', (route) => route.fulfill({ status: 503 }));
  const category = page.getByLabel('按业务类型查看');
  await category.selectOption({ index: 1 });
  await expect(card).toHaveCount(0);
  reply = '当前分类下的工单24 [E1]';
  await button('AI 深度复盘解读').click();
  await expect(card.locator('span.e-pill')).toHaveText('E1');
  await expect(card.locator('.hl-ref')).toHaveText('工单24');
  await category.selectOption('');
  await expect(card.locator('span.e-pill')).toHaveText('E99');
  expect(requests).toBe(1);
});
