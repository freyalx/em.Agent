import { planLabel } from '../src/domain/planLabel';
import { createServer } from 'node:http';
import { randomUUID } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { expect, test, type Page } from '@playwright/test';
import { join } from 'node:path';

test('数据库恢复后留在我的页面并自动重读报告', async ({ page }) => {
  const attempts = new Map<string, number>();
  await page.route('**/api/v1/**', async (route) => {
    const path = new URL(route.request().url()).pathname.slice('/api/v1/'.length);
    if (path === 'projects' || path === 'experiments') {
      return route.fulfill({ json: { items: [], total: 0 } });
    }
    const report = {
      id: 'r1',
      title: '出库复盘 · AgentSociety 2',
      created_at: '2026-01-01T00:00:00Z',
    };
    const values: Record<string, unknown> = {
      me: { email: 'reader@example.org', nickname: '读者' },
      'me/reports': { items: [report], total: 1 },
      'reports/r1': { ...report, body: '已保存的复盘正文 · AgentSociety 2.9.3（agentsociety2）' },
    };
    if (path === 'me/model')
      return route.fulfill({
        json: { provider: 'offline', family: 'offline', display_name: '离线模式', presets: [] },
      });
    if (!(path in values)) return route.continue();
    attempts.set(path, (attempts.get(path) ?? 0) + 1);
    if (attempts.get(path) === 1) {
      return route.fulfill({
        status: 503,
        json: { code: 'database_unavailable', message: '数据库暂时不可用', detail: null },
      });
    }
    await route.fulfill({ json: values[path] });
  });
  await page.goto('/me');
  await expect(page.locator('.reports')).toContainText('自动重试');
  await expect(page.locator('.reports')).not.toContainText('在追因复盘页保存');
  await page.getByRole('button', { name: /出库复盘 · em\.Sim/ }).click();
  const expected = '已保存的复盘正文 · em.Sim（em.Sim）';
  await expect(page.locator('dialog .pre')).toHaveText(expected);
  await page.context().grantPermissions(['clipboard-read', 'clipboard-write']);
  await page.getByRole('button', { name: '复制核心摘要' }).click();
  await expect(page.locator('.report-tools')).toContainText('核心摘要已复制');
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(expected);
  await expect(page).toHaveURL(/\/me$/);
  expect([...attempts.values()]).toEqual([2, 2, 2]);
});

async function capture(page: Page, name: string) {
  if (!process.env.EM_SCREENSHOTS) return;
  await page.locator('.toast').waitFor({ state: 'hidden' });
  await page.evaluate(() => document.fonts.ready.then(() => true));
  await page.screenshot({
    path: join(process.env.EM_SCREENSHOTS, name + '.png'),
  });
}

test('示例项目、方案采纳、对比、复盘、报告和重登', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('response', (r) => {
    if (r.status() >= 400 && r.url().includes('/api/') && !r.url().endsWith('/me'))
      console.log(r.status(), r.url());
  });
  const button = (name: string) => page.getByRole('button', { name, exact: true }).click();
  const email = 'ui-' + Date.now() + '@example.org';
  await page.goto('/login');
  await page.getByText('立即注册').waitFor();
  await capture(page, 'login');
  await button('立即注册');
  await page.getByPlaceholder('怎么称呼你？').fill('张敏');
  await page.locator('input[type=email]').fill(email);
  await page.locator('input[type=password]').fill('test-online-2026');
  await button('注册并进入');
  await button('创建客服示例');
  await page.getByRole('heading', { name: '提出问题', exact: true }).waitFor();
  await expect(page.getByLabel('问题描述')).toHaveCount(0);
  await expect(page.getByRole('button', { name: '详细设置' })).toBeVisible();
  await button('详细设置');
  await capture(page, 'topic');
  await page.getByLabel('问题描述').fill('我们如何在保障人工复核的同时，缩短普通咨询响应时间？');
  await page.locator('.docs input[type=file]').setInputFiles({
    name: '班次.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(
      '任务类型,单量,人工分钟,AI分钟,转人工百分比,复核分钟,到达小时,人工时薪,AI单价\n工单处理,50,10,2,8,5,8,60,0.1\n高额赔付,15,11,0,0,0,8,60,0.1\n普通咨询,105,8,1,10,4,8,60,0.1',
    ),
  });
  await page.locator('.docs').getByText('班次.csv').waitFor();
  await page.getByTitle('取消参考 班次.csv').click();
  await button('下一步：业务建模');
  await page.getByText('业务流程模型', { exact: false }).first().waitFor();
  await capture(page, 'model');
  await button('下一步：方案共创');
  await page.getByText('任务分配', { exact: false }).first().waitFor();
  await capture(page, 'plans');
  await page.getByLabel('向 AI 助手提问').fill('标题改为华南试点版');
  await button('发送');
  await button('采纳');
  await expect(page.locator('.plan-cards')).toContainText('华南试点版');
  await button('定版');
  await button('确认定版');
  await page.getByText('如需修改，请另存新版本。').waitFor();
  await button('评估并对比方案');
  const loads = page.locator('.load-inputs tbody tr');
  await expect(loads.nth(2)).toContainText('仅限人工');
  await expect(loads.first().locator('input').first()).toHaveValue('105');
  await expect(page.getByTitle('取消参考 班次.csv')).toHaveCount(0);
  await expect(page.locator('.stagebar .primary')).toHaveText('启动仿真对比');
  await expect(page.locator('.plan-cards input:checked')).toHaveCount(3);
  await page.getByLabel('选用业务量表').selectOption({ label: '客服业务量（示例）.csv' });
  await button('从资料填入');
  await expect(loads.first().locator('input').first()).toHaveValue('100');
  await page.getByLabel('选用业务量表').selectOption({ label: '班次.csv' });
  await button('从资料填入');
  await expect(loads.first().locator('input').first()).toHaveValue('105');
  await button('仅保存条件');
  await expect(page.locator('.compare')).toContainText('条件已保存');
  await loads.first().locator('input').first().fill('');
  await expect(page.locator('.compare')).not.toContainText('条件已保存');
  await expect(page.locator('.stagebar .primary')).toHaveText('整理 / 补全运行条件');
  await loads.first().locator('input').first().fill('120');
  await loads.nth(2).locator('input').nth(1).fill('15');
  await page.getByText('业务量表格式与更多设置').click();
  await page.getByLabel(/随机种子/).fill('73');
  const baseline = await page.getByLabel('基线方案').inputValue();
  await button('返回简明视图');
  await expect(page.locator('.guide')).toContainText('随机种子 73');
  const prompt = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/messages'));
  await page.getByLabel('向 AI 助手提问').fill('底栏主按钮是什么？');
  await button('发送');
  const state = (await prompt).postDataJSON();
  expect(state.comparison_plan_ids).toHaveLength(3);
  expect(Object.keys(state.ui_state.plan_display_names)).toEqual(
    state.ui_state.selected_plan_titles,
  );
  expect(state.ui_state.plan_display_names[state.ui_state.baseline_title]).toBeTruthy();
  expect(state.model_id).toBeTruthy();
  expect(state.ui_state.footer_button).toEqual({ label: '启动仿真对比', disabled: false });
  expect(state.ui_state.loads[2].ai_allowed).toBe(false);
  expect(state.ui_state.seed).toBe(73);
  await button('详细设置');
  await expect(page.getByLabel('基线方案')).toHaveValue(baseline);
  await expect(page.getByLabel(/随机种子/)).toHaveValue('73');
  await expect(loads.first().locator('input').first()).toHaveValue('120');
  const snapshot = page.waitForRequest(
    (r) => r.method() === 'POST' && r.url().endsWith('/snapshots'),
  );
  await button('开始对比');
  const inputs = (await snapshot).postDataJSON().conditions.workloads;
  expect(inputs[0].count).toBe(120);
  expect(inputs[1].count).toBe(50);
  expect(inputs[2].base_human_minutes).toBe(15);
  await page.locator('.bars-chart').waitFor({ timeout: 30000 });
  await page.getByText('核对排班预算和实际工时 · 全部任务').click();
  await expect(page.locator('.shift-budget tbody tr')).toHaveCount(3);
  await expect(page.locator('.shift-budget tbody')).toContainText('40 小时');
  await page.getByText('核对排班预算和实际工时 · 全部任务').click();
  await page.getByLabel('按任务查看').selectOption({ label: '普通咨询' });
  const question = page.waitForRequest(
    (r) => r.method() === 'POST' && r.url().endsWith('/messages'),
  );
  await page.getByLabel('向 AI 助手提问').fill('当前查看的是哪种任务？');
  await button('发送');
  expect((await question).postDataJSON().comparison.business_category).toBe('普通咨询');
  await expect(page.locator('.metric').first()).toContainText('分钟');
  await button('查看计算口径');
  await expect(page.locator('dialog')).toContainText('普通咨询');
  await expect(page.locator('dialog')).toContainText(String(inputs[0].count) + ' 个样本');
  await page.keyboard.press('Escape');
  await page.getByLabel('按任务查看').selectOption('');
  await capture(page, 'compare');
  await page.locator('.stagebar .primary').click();
  await page.getByTitle('记录发现').first().waitFor();
  await capture(page, 'review');
  await expect(page.locator('.stepper .done span')).toHaveText(['✓', '✓', '✓', '✓']);
  const reports = page.locator('.rail a[href="/me"] small');
  await expect(reports).toHaveText('0');
  await button('数据明细');
  await expect(page.locator('.insights')).toContainText('人工操作构成拆解');
  await button('决策建议与复验');
  await expect(page.locator('.insights')).toContainText('面向管理层');
  await page.getByLabel('筛选环节').selectOption('task_completed');
  await expect(
    page.locator('.review table[aria-label="任务记录"] tbody tr').first().locator('td').nth(2),
  ).toHaveText('办结');
  await page.locator('.review table[aria-label="任务记录"] tbody .textbutton').first().click();
  await expect(page.locator('.review table[aria-label="任务记录"] tbody')).toContainText(
    '收到工单',
  );
  await expect(page.getByLabel('筛选环节')).toHaveValue('');
  await page.getByTitle('记录发现').first().click();
  await page.locator('dialog textarea').fill('已核对首条业务记录');
  await button('确认保存');
  await page.getByText('已核对首条业务记录', { exact: false }).first().waitFor();
  await page.locator('.stagebar .primary').click();
  await button('确认保存');
  await expect(reports).toHaveText('1');
  await expect(page.locator('.readable tbody').first().locator('tr')).toHaveCount(5);
  await expect(page.getByLabel('排班试算')).toContainText('整班预算');
  await expect(page.locator('.readable')).toContainText('已核对首条业务记录');
  await expect(page.locator('.readable thead')).toContainText('演示数据');
  const dialog = page.locator('dialog.document-view');
  expect(await dialog.evaluate((d) => d.getBoundingClientRect().width)).toBeCloseTo(960, 0);
  await expect(dialog.locator('.summary-band strong')).toHaveCount(4);
  const frozen = await dialog.locator('.pre').textContent();
  const downloading = page.waitForEvent('download');
  await button('下载 Markdown');
  const file = await downloading;
  expect(file.suggestedFilename()).toMatch(/复盘报告[.]md$/);
  expect(await readFile(await file.path(), 'utf-8')).toBe(frozen);
  await page.evaluate(() => {
    window.print = () => {
      window.dispatchEvent(new Event('beforeprint'));
    };
  });
  await button('导出 PDF');
  await expect(page.locator('body > .report-paper details[open] .pre')).toHaveText(frozen!);
  await page.evaluate(() => window.dispatchEvent(new Event('afterprint')));
  await expect(page.locator('.report-paper')).toHaveCount(0);
  await page.getByText('查看我的报告').click();
  await expect(page.locator('.reports')).toContainText('复盘报告');
  await page.locator('.reports button').first().click();
  await expect(dialog.locator('.pre')).toHaveText(frozen!);
  await page.keyboard.press('Escape');
  await capture(page, 'profile');
  await button('退出登录');
  await page.locator('input[type=email]').fill(email);
  await page.locator('input[type=password]').fill('test-online-2026');
  await button('登录');
  await page.locator('.projects .panel').first().waitFor();
  await capture(page, 'home');
  await page.locator('.projects .panel').first().click();
  await page.getByRole('heading', { name: '追因复盘', exact: true }).waitFor();
  await button('详细设置');
  await expect(reports).toHaveText('1');
  await button('配置复验');
  await button('确认启动复验');
  await expect(page.getByRole('heading', { name: '模拟对比', exact: true })).toBeVisible();
  await page.locator('.bars-chart').waitFor({ timeout: 30000 });
  await expect(page.getByLabel('切换对比').locator('option:checked')).toContainText('容量复验');
  await expect(page.locator('.stepper .done').last()).toHaveAccessibleName('追因复盘');
  const history = page.locator('.rail section[aria-label="推演与复验"] .item');
  await expect(history).toHaveCount(2);
  await expect(history.first()).toContainText('复验');
  await button('追因复盘');
  await history.last().click();
  await expect(history.last()).toHaveAttribute('aria-pressed', 'true');
  await expect(page).toHaveURL(/\/5$/);
  await expect(page.getByLabel('对比历史').locator('option:checked')).not.toContainText('容量复验');
  await button('提出问题');
  await expect(page.getByLabel('问题描述')).toHaveValue(/保障人工复核/);
  // The offline assistant also offers CSV-based inputs while setting up the comparison.
  await expect(page.locator('.proposal').filter({ hasText: '修改方案标题' })).toContainText(
    '已采纳',
  );
  await expect(page.locator('.proposal').filter({ hasText: '运行条件' })).toContainText('保存条件');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByLabel('收起 AI 助手').click();
  await page.getByRole('button', { name: '导航', exact: true }).click();
  await expect(page.locator('.rail')).toBeVisible();
  await button('关闭项目栏');
  await expect(page.locator('.rail')).toBeHidden();
  await capture(page, 'mobile');
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.getByLabel('展开 AI 助手').click();
  await expect(page.getByLabel('向 AI 助手提问')).toBeVisible();
  expect(errors).toEqual([]);
});

test('空白项目、真实上传、手动建模、定版及版本隔离', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  const button = (name: string) => page.getByRole('button', { name, exact: true }).click();
  await page.goto('/login');
  await button('立即注册');
  await page.locator('input[type=email]').fill('model-' + Date.now() + '@example.org');
  await page.locator('input[type=password]').fill('isolated-2026');
  await button('注册并进入');
  await page.locator('.welcome').getByText('新建项目').click();
  await page.getByPlaceholder('例如，客户服务 AI 应用工作区').fill('客服流程核对');
  await button('创建并进入');
  const progress = page.getByRole('navigation', { name: '决策流程' });
  await expect(progress.getByRole('button')).toHaveCount(5);
  await expect(progress.locator('.done')).toHaveCount(0);
  await button('模拟对比');
  await button('返回补充方案');
  await expect(page).toHaveURL(/\/3$/);
  await button('提出问题');
  await button('详细设置');
  await page.getByLabel('问题描述').fill('如何减轻人工坐席负担？');
  await page.getByLabel('业务目标', { exact: true }).fill('减少客服重复答复次数');
  await page.getByLabel('业务场景', { exact: true }).fill('物流查询');
  await page.getByLabel('评估重点', { exact: true }).fill('人工操作量');
  await page.locator('.docs input[type=file]').setInputFiles({
    name: '制度.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('普通咨询由客服人工答复。'),
  });
  await page.getByTitle('查看原文').click();
  await expect(page.locator('dialog')).toContainText('普通咨询由客服人工答复。');
  await page.getByLabel('关闭', { exact: true }).click();
  await page.locator('.docs input[type=file]').setInputFiles({
    name: '制度.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('新版由客服确认后办结。'),
  });
  const documents = page.locator('.rail section[aria-label="企业资料"] .item');
  await expect(documents).toHaveText(['制度.txtV2']);
  await documents.click();
  await expect(page.locator('dialog .evidence-text')).toContainText('新版由客服确认后办结。');
  await page.keyboard.press('Escape');
  await capture(page, 'small-desktop');
  await button('下一步：业务建模');
  await expect(progress.locator('.done span')).toHaveText(['✓']);
  await expect(progress.locator('[aria-current=step]')).toHaveAccessibleName('业务建模');
  await page.locator('.modeling .empty button').click();
  await button('添加岗位');
  await page.getByPlaceholder('岗位名称').fill('客服');
  await page.getByPlaceholder('主要职责').fill('答复咨询');
  await page.locator('dialog textarea').nth(1).fill('接收咨询\n答复\n办结');
  await button('添加规则');
  await page.getByPlaceholder('任务类别').fill('普通咨询');
  await page.getByPlaceholder('具体规则').fill('客服负责处理');
  await page.getByPlaceholder('人工确认依据', { exact: false }).fill('客服制度第一条');
  await button('保存模型草稿');
  await button('确认模型');
  await button('确认并保存');
  await button('下一步：方案共创');
  await expect(progress.locator('.done span')).toHaveText(['✓', '✓']);
  await expect(page.locator('.rail .model')).toContainText('已确认');
  await button('新建方案');
  await page.locator('dialog input').fill('人工基线');
  await button('创建草稿');
  await expect(page.locator('.plan-config .allocation select').first()).toBeDisabled();
  await button('定版');
  await button('确认定版');
  await expect(page.getByText('如需修改，请另存新版本。')).toBeVisible();
  await button('另存为新版本');
  await page.locator('dialog input').fill('增加客服');
  await button('创建草稿');
  await page.locator('.spinner button').last().click();
  await button('保存草稿');
  await button('版本历史');
  await expect(page.locator('dialog')).toContainText('人工基线');
  await expect(page.locator('dialog')).toContainText('增加客服');
});
test('仓储项目按当前问题整理并复核，采纳后可以重开和继续编辑', async ({ page }) => {
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  const field = (name: string) => page.getByLabel(name, { exact: true });
  await page.goto('/login');
  await click('立即注册');
  await page.locator('input[type=email]').fill('storage-' + Date.now() + '@example.org');
  await page.locator('input[type=password]').fill('test-online-2026');
  await click('注册并进入');
  await page.locator('.welcome').getByText('新建项目').click();
  await page.locator('dialog input').fill('仓库出库流程');
  await click('创建并进入');
  await click('详细设置');
  for (const name of ['业务目标', '评估重点', '业务场景', '业务约束'])
    await expect(field(name)).toHaveValue('');
  // The offline extractor reads the final sentence as the decision question.
  await field('问题描述').fill('缩短出库时间，同时减少仓库人工工作量。');
  await click('根据问题整理');
  await expect(page.locator('.proposal')).toContainText('缩短出库时间');
  await expect(page.locator('.proposal')).toContainText('减少仓库人工工作量');
  await expect(field('业务目标')).toHaveValue('');
  await page.locator('.proposal .btn').last().click();
  await page.locator('dialog textarea').first().fill('缩短出库时间\n降低拣货工作量');
  await click('保存建议');
  await click('采纳');
  await expect(field('业务目标')).toHaveValue('缩短出库时间\n降低拣货工作量');
  await expect(field('评估重点')).toHaveValue('平均办结时长\n人工工作负荷');
  await field('业务场景').fill('仓库拣货');
  await field('业务约束').fill('易碎品逐件清点');
  await click('下一步：业务建模');
  await page.locator('.modeling').waitFor();
  await page.reload();
  await click('提出问题');
  await click('详细设置');
  await expect(field('业务目标')).toHaveValue(/拣货/);
  await expect(field('业务约束')).toHaveValue('易碎品逐件清点');
  await expect(field('评估重点')).toHaveValue('平均办结时长\n人工工作负荷');
});
test('简明视图以业务目标、流程和实际分工为主，保留按需编辑入口', async ({ page }) => {
  const click = (name: string) => page.getByRole('button', { name, exact: true }).first().click();
  await page.goto('/login');
  await click('立即注册');
  await page.locator('input[type=email]').fill('guide-' + Date.now() + '@example.org');
  await page.locator('input[type=password]').fill('guide-check-2026');
  await click('注册并进入');
  await click('创建客服示例');
  const guide = page.locator('.guide');
  await expect(guide).toContainText('判断依据');
  await expect(guide.locator('input[type=number],textarea')).toHaveCount(0);
  await click('进入业务建模');
  await expect(guide.getByRole('img', { name: '业务流程图' })).toBeVisible();
  await expect(guide.locator('input[type=number],textarea')).toHaveCount(0);
  await click('进入方案共创');
  await expect(guide).toContainText('高额赔付');
  await expect(guide).toContainText('普通咨询');
  await click('模拟对比');
  await expect(guide).toContainText('AI 整理运行条件');
  await expect(guide.locator('input[type=number]')).toHaveCount(0);
  await expect(page.getByLabel('向 AI 助手提问')).toBeVisible();
  await click('详细设置');
  await expect(page.locator('.compare input[type=number]').first()).toBeVisible();
  await click('返回简明视图');
  await expect(guide).toContainText('选择方案与参照');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByLabel('收起 AI 助手').click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test('方案共创保留审批边界并允许在建稿前改名', async ({ page }) => {
  const click = (name: string) => page.getByRole('button', { name, exact: true }).first().click();
  await page.goto('/login');
  await click('立即注册');
  await page.locator('input[type=email]').fill('bundle-' + Date.now() + '@example.org');
  await page.locator('input[type=password]').fill('bundle-test-2026');
  await click('注册并进入');
  await click('创建客服示例');
  await click('方案共创');
  const table = page.locator('.plan-comparison');
  await expect(table.locator('thead th')).toHaveCount(4);
  await click('AI 智能生成多套候选方案');
  const card = page.locator('.proposal').last();
  await expect(card).toContainText('合规通过', { timeout: 20000 });
  await expect(card.getByText('与已有方案配置相同，采纳时自动跳过')).toHaveCount(1);
  await expect(table.locator('thead th')).toHaveCount(4);
  await card.getByRole('button', { name: '编辑' }).click();
  await page.locator('dialog input').nth(1).fill('全量预审 · 确认前改名');
  await click('保存建议');
  await click('一键全部建为草稿');
  await expect(page.getByText('已建 2 套新草稿（跳过 1 套重复配置）')).toBeVisible();
  await expect(table.locator('thead th')).toHaveCount(6);
  await expect(table).toContainText('全量预审 · 确认前改名');
  const decision = card.locator('.decision');
  await expect(decision).toHaveAttribute('aria-expanded', 'false');
  await expect(decision).toContainText('已采纳');
  await expect(card.locator('.guide-note')).toHaveCount(0);
  await decision.click();
  await expect(card.locator('.guide-note')).toHaveCount(3);
  await expect(card).toContainText('全量预审 · 确认前改名');
  await expect(card.getByRole('button', { name: '一键全部建为草稿' })).toHaveCount(0);
  const conversation = page.locator('.conversation');
  await conversation.evaluate((e) => (e.scrollTop = e.scrollHeight));
  await expect.poll(() => conversation.evaluate((e) => e.scrollTop)).toBeGreaterThan(0);
  await conversation.evaluate((e) => (e.scrollTop = 0));
  await expect(page.locator('.back-down')).toBeVisible();
  await click('回到底部');
  await expect
    .poll(() => conversation.evaluate((e) => e.scrollHeight - e.clientHeight - e.scrollTop))
    .toBeLessThan(1);
  await expect(page.locator('.back-down')).toBeHidden();
  await decision.click();
  await expect(card.locator('.guide-note')).toHaveCount(0);
  await expect(table.getByRole('button', { name: '定版此稿' })).toHaveCount(3);
  await click('详细设置');
  await expect(table.locator('thead th')).toHaveCount(6);

  // Reproduce a historical duplicate through the normal manual version API.
  const project = new URL(page.url()).pathname.split('/')[2];
  const plans = `/api/v1/projects/${project}/plans`;
  const { items } = await (await page.request.get(plans)).json();
  const base = items.find((p: { title: string }) => p.title === '方案 A 全人工');
  const copy = await page.request.post(plans, {
    data: { previous_version_id: base.id, title: '人工参照副本' },
  });
  expect(copy.ok()).toBeTruthy();
  const { id, revision } = await copy.json();
  const frozen = await page.request.post(`/api/v1/plans/${id}/freeze`, {
    data: { expected_revision: revision },
  });
  expect(frozen.ok()).toBeTruthy();
  await page.goto(`/projects/${project}/4`);
  await page.getByText('选择方案与参照', { exact: true }).click();
  const options = page.locator('details:has([aria-label="参照方案"])');
  await expect(options.locator('input:checked')).toHaveCount(2);
  await expect(page.getByLabel('参照方案')).toHaveValue(base.id);
  const duplicate = options.locator(`input[value="${id}"]`);
  await expect(duplicate).not.toBeChecked();
  await duplicate.check();
  await expect(options.locator('input:checked')).toHaveCount(3);
});

test('项目通栏切换长名称项目，资产分组、图标轨与窄屏抽屉独立可用', async ({ page }) => {
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  const account = await page.request.post('/api/v1/auth/register', {
    data: { email: randomUUID() + '@example.org', password: randomUUID(), nickname: '林主管' },
  });
  expect(account.ok()).toBeTruthy();
  const name = '全国客户服务业务资料及多区域运营数据决策模型'.repeat(6);
  const project = await page.request.post('/api/v1/projects', { data: { name } });
  expect(project.ok()).toBeTruthy();
  const { id } = await project.json();
  await page.goto('/workbench');
  await click('创建客服示例');
  const top = page.locator('.shell > .top');
  const picker = top.getByRole('combobox', { name: '切换工作区' });
  const rail = page.locator('.shell-body > .rail');
  await expect(top.locator('.brand')).toHaveText('算境AI 入企沙盘');
  await expect(top.locator('.tabs a')).toHaveText(['官网首页', '工作台', '我的']);
  await expect(top.locator('.tabs .active')).toHaveAttribute('href', '/workbench');
  await expect(top.locator('.tabs + .picker > span')).toHaveText('/');
  await expect(top).not.toContainText('当前业务工作区');
  await expect(top.locator('.account')).toContainText('林主管');
  for (const action of ['任务进度', '使用帮助']) {
    await expect(top.getByRole('button', { name: action })).toBeVisible();
  }
  await expect(rail.locator('.rail-head h2')).toHaveText('项目资产');
  await expect(rail.locator('.brand,nav,.waves,a[href="/workbench"]')).toHaveCount(0);
  await expect(rail.locator('.group-head span')).toHaveText([
    '企业资料',
    '业务模型',
    '定版方案',
    '推演与复验',
  ]);
  await expect(rail.locator('.group-head small')).toHaveText(['2', '1', '2', '0']);
  await expect(rail.locator('.staffing')).toContainText(/\d/);
  const report = rail.locator('.assets > :last-child');
  await expect(report).toHaveAttribute('href', '/me');
  await expect(report.locator('span')).toHaveText('决策报告');
  await expect(report.locator('small')).toHaveText('0');
  for (const section of await rail.locator('section').all()) {
    const head = section.locator('.group-head');
    const items = section.locator('.group-items');
    await expect(head).toHaveAttribute('aria-expanded', 'true');
    await expect(items).toBeVisible();
    await head.click();
    await expect(head).toHaveAttribute('aria-expanded', 'false');
    await expect(items).toBeHidden();
    await expect(rail.locator('.group-items:visible')).toHaveCount(3);
    await head.press('Enter');
    await expect(head).toHaveAttribute('aria-expanded', 'true');
    await expect(items).toBeVisible();
  }
  const sample = await picker.inputValue();
  await click('企业资料');
  await click('收起项目栏');
  await expect(rail.locator('.shortcut')).toHaveCount(4);
  await expect(rail.locator('.shortcut > svg,.report-link > svg')).toHaveCount(5);
  await expect(rail.locator('.assets small')).toHaveText(['2', '1', '2', '0', '0']);
  await expect(rail.locator('.current-model .emblem')).toBeVisible();
  await expect(rail.locator('.current-model .dot')).toBeVisible();
  await click('企业资料');
  await expect(rail.locator('#assets-docs')).toBeVisible();
  await picker.selectOption(id);
  await expect(page).toHaveURL('/projects/' + id + '/1');
  await expect(picker).toHaveAttribute('title', name);
  await expect(rail.locator('.group-head small')).toHaveText(['0', '0', '0', '0']);
  await expect(page.locator('.workspace')).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  for (const [width, height] of [
    [1280, 800],
    [1440, 900],
    [1920, 1080],
  ]) {
    await page.setViewportSize({ width, height });
    for (const compact of [false, true]) {
      await expect(rail).toHaveCSS(
        'width',
        (compact ? 56 : Math.min(256, Math.max(210, width * 0.15))) + 'px',
      );
      const layout = await page.evaluate(() => {
        const box = (selector: string) => document.querySelector(selector)!.getBoundingClientRect();
        const bar = box('.top');
        const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
        const overflow = [
          ...document.querySelectorAll(
            'html,body,.shell,.top,.tabs,.picker,.picker select,.tools,.shell-body,.rail,.assets,.workspace,.stage,.stagebar,.model-card',
          ),
        ]
          .filter(
            (node) =>
              node.scrollWidth > node.clientWidth ||
              (!node.matches('.assets') && node.scrollHeight > node.clientHeight),
          )
          .map((node) => node.className || node.tagName);
        return {
          overflow,
          width: bar.width,
          heightError: Math.abs(bar.height - 3.6 * rem),
          gaps: ['.shell-body', '.rail', '.workspace'].map((selector) => [
            box(selector).top - bar.bottom,
            innerHeight - box(selector).bottom,
          ]),
        };
      });
      expect(layout.overflow, width + ' compact=' + compact).toEqual([]);
      expect(layout.width).toBe(width);
      expect(layout.heightError).toBeLessThan(0.1);
      expect(layout.gaps).toEqual([
        [0, 0],
        [0, 0],
        [0, 0],
      ]);
      await expect(page.locator('.stagebar')).toBeInViewport({ ratio: 1 });
      await expect(rail.locator('.model-card')).toBeInViewport({ ratio: 1 });
      await click(compact ? '展开项目栏' : '收起项目栏');
    }
  }
  await picker.selectOption(sample);
  await expect(rail.locator('.model')).toContainText('已确认');
  await click('收起项目栏');
  await page.setViewportSize({ width: 390, height: 844 });
  const menu = top.getByRole('button', { name: '导航' });
  await menu.click();
  await expect(menu).toHaveAttribute('aria-expanded', 'true');
  await expect(rail.locator('.group-head')).toHaveCount(4);
  await expect(rail.getByRole('button', { name: '关闭项目栏' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(rail).toBeHidden();
  await page.setViewportSize({ width: 1280, height: 800 });
  await expect(rail).toHaveCSS('width', '56px');
  await click('业务模型');
  await expect(page).toHaveURL('/projects/' + sample + '/2');
  await report.click();
  await expect(page).toHaveURL('/me');
});

test('项目资产与五步进度、运行事件回放播控、Mock 审计与 E1 / E2 证据展开', async ({ page }) => {
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  await page.goto('/login');
  await click('立即注册');
  await page.locator('input[type=email]').fill('replay-' + Date.now() + '@example.org');
  await page.locator('input[type=password]').fill('replay-check-2026');
  await click('注册并进入');
  await click('创建客服示例');
  await click('模拟对比');
  const rail = page.locator('.rail');
  const progress = page.locator('.stepper');
  for (const name of ['提出问题', '业务建模', '方案共创', '模拟对比', '追因复盘']) {
    await expect(rail.getByRole('button', { name, exact: true })).toHaveCount(0);
    await expect(progress.getByRole('button', { name, exact: true })).toBeVisible();
  }
  await expect(rail.locator('.model-card')).toContainText('AI 模型');
  await expect(rail.locator('.current-model')).toContainText('离线模式');
  await expect(rail).not.toContainText(/编排|引擎|AgentSociety/);
  await expect(rail.locator('.model')).toContainText('已确认');
  await expect(rail).toContainText('客服业务量');
  await expect(rail.locator('section[aria-label="定版方案"] .item')).toHaveCount(2);
  await expect(rail.locator('section[aria-label="定版方案"]')).toContainText('0% AI');
  await expect(progress.locator('.done span')).toHaveText(['✓', '✓', '✓']);
  await expect(progress.locator('.done span').first()).toHaveCSS('color', 'rgb(8, 113, 80)');
  await click('确认条件并启动仿真');
  const grid = page.locator('.replay .deck');
  await grid.waitFor({ timeout: 40000 });
  await expect(grid.locator('.run-panel')).toHaveCount(2);
  await expect(grid.locator('.live-values')).toHaveCount(2, { timeout: 40000 });
  await expect(page.getByLabel('回放进度')).not.toHaveValue('0');
  await click('暂停');
  await click('回到起点');
  await expect(rail.locator('.item[aria-pressed=true] .completed')).toHaveCount(1);
  await expect(rail).toContainText('主对比');
  for (const width of [1280, 1440, 1920]) {
    await page.setViewportSize({ width, height: 760 });
    for (const compact of [false, true]) {
      await expect(rail).toHaveCSS(
        'width',
        (compact ? 56 : Math.min(256, Math.max(210, width * 0.15))) + 'px',
      );
      await expect(rail.locator('.model-card')).toBeInViewport({ ratio: 1 });
      const overflow = await page.evaluate(() =>
        ['html', '.rail', '.assets', '.workspace', 'main', '.stepper', '.replay', '.deck'].map(
          (selector) => {
            const el = document.querySelector(selector)!;
            return el.scrollWidth - el.clientWidth;
          },
        ),
      );
      expect(Math.max(...overflow)).toBe(0);
      await page.getByTitle(compact ? '展开项目栏' : '收起项目栏').click();
    }
  }
  await page.locator('.audit > summary').click();
  await expect(page.locator('.audit')).toContainText('mock · 调度 mock');
  await expect(page.locator('.audit')).not.toContainText('2.9.3');
  await page.locator('.audit > summary').click();
  await click('过程动态回放');
  const slider = page.getByLabel('回放进度');
  await expect(slider).toHaveValue('0');
  await click('下一时段');
  await expect(slider).toHaveValue('1');
  await click('上一时段');
  await page.getByLabel('播放速度').selectOption('4');
  await click('播放');
  await expect(slider).not.toHaveValue('0');
  await click('暂停');
  await expect(grid.locator('.run-panel').first()).toHaveAttribute(
    'data-frame',
    (await grid.locator('.run-panel').last().getAttribute('data-frame')) as string,
  );
  await grid.getByRole('button', { name: '放大详看' }).last().click();
  await expect(page.locator('.trends [data-metric]')).toHaveCount(6);
  await expect(page.locator('.feed')).toContainText('实时事件流');
  await page.locator('.choices button').last().click();
  await expect(page.locator('.replay .map')).toContainText('AI 预审服务');
  await slider.fill('23');
  await expect(page.locator('[data-metric=completed_tasks] strong')).toHaveText('160');
  await click('回到起点');
  await expect(slider).toHaveValue('0');
  for (const width of [1440, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    expect(
      await page.locator('.replay').evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
    ).toBe(true);
  }
  await click('多方案同屏对比');
  await expect(grid).toBeVisible();
  await click('决策简报');
  await page.getByRole('button', { name: /证据库 \(/ }).click();
  for (const [id, source] of [
    ['E1', 'comparison'],
    ['E2', 'events.jsonl'],
  ]) {
    await page.locator('[data-evidence=' + id + ']').click();
    await expect(page.locator('.proof')).toContainText(source);
    await expect(page.getByLabel('证据明细')).toBeVisible();
    await page.locator('.proof summary').click();
    await expect(page.locator('.proof pre')).toContainText('run_id');
  }
  await rail.locator('.model').click();
  await expect(page).toHaveURL(/\/2$/);
  const plan = rail.locator('section[aria-label="定版方案"] .item').last();
  await plan.click();
  await expect(page).toHaveURL(/\/3$/);
  await expect(plan).toHaveAttribute('aria-pressed', 'true');
  await rail.locator('section[aria-label="推演与复验"] .item').click();
  await expect(page).toHaveURL(/\/4$/);
  await expect(grid).toBeVisible();
  await click('追因复盘');
  await click('保存报告');
  const saved = page.waitForResponse(
    (r) => r.request().method() === 'POST' && r.url().endsWith('/reports'),
  );
  await click('确认保存报告');
  const report = await (await saved).json();
  await expect(rail.locator('a[href="/me"] small')).toHaveText('1');
  await page.keyboard.press('Escape');
  await click('模拟对比');
  await expect(progress.locator('[aria-current=step]')).toHaveAccessibleName('模拟对比');
  await expect(progress.getByRole('button', { name: '追因复盘' }).locator('span')).toHaveText('✓');
  const assistant = page.locator('.assistant');
  await expect(assistant.locator('.conversation > details')).toHaveCount(0);
  await expect(assistant.locator('.context-strip')).toContainText('模拟对比');
  await click('收起快捷提问');
  await expect(assistant.locator('.quick')).toBeHidden();
  await click('展开快捷提问');
  for (const name of ['.quick', '.references']) {
    const row = assistant.locator(name);
    await expect(row).toBeVisible();
    expect(
      await row.evaluate(
        (el) => el.scrollHeight === el.clientHeight && getComputedStyle(el).overflowY === 'hidden',
      ),
    ).toBe(true);
  }
  const request = page.waitForRequest(
    (r) => r.method() === 'POST' && r.url().endsWith('/messages'),
  );
  const quick = assistant.locator('.quick button').first();
  const question = await quick.innerText();
  await quick.click();
  const payload = (await request).postDataJSON();
  expect(payload.text).toBe(question);
  expect(payload.ui_state.plan_display_names[payload.ui_state.baseline_title]).toContain('0% AI');
  const reply = assistant.locator('.message.reply').last();
  const pill = reply.getByRole('button', { name: 'E1', exact: true });
  await expect(pill).toBeVisible({ timeout: 20000 });
  await expect(reply.locator('.assistant-text')).not.toContainText('[E1]');
  await expect(reply.locator('.assistant-text li strong').first()).toBeVisible();
  await pill.click();
  await expect(reply.locator('.e-summary')).toContainText('comparison');
  await expect(reply.locator('.e-summary')).toContainText('平均办结');
  await reply.locator('.tools [aria-expanded]').click();
  await expect(reply.locator('.sources button').first()).toBeVisible();
  const entry = page.getByLabel('向 AI 助手提问');
  await entry.fill('把刚才的报告链接');
  await entry.press('Shift+Enter');
  await page.keyboard.insertText('和内容摘要给我');
  await expect(entry).toHaveValue(/链接\n/);
  await entry.press('Enter');
  await expect(reply.locator('code')).toHaveText('/api/v1/reports/' + report.id, {
    timeout: 20000,
  });
  await reply.getByRole('button', { name: '打开报告' }).click();
  await expect(page.locator('dialog.document-view .readable .pre')).toHaveText(report.body);
  await page.keyboard.press('Escape');
  await page.route('**/api/v1/me/reports?**', (route) =>
    route.fulfill({ status: 503, json: { message: '临时不可用' } }),
  );
  const countFailure = page.waitForResponse(
    (r) => r.url().includes('/api/v1/me/reports?') && r.status() === 503,
  );
  await page.reload();
  await countFailure;
  await expect(grid).toBeVisible();
  await expect(rail.locator('a[href="/me"] small')).toHaveText('0');
  await expect(progress.locator('.done span')).toHaveText(['✓', '✓', '✓']);
});

test('业务标签依据目标比例，保留自定义名称和岗位复验信息', () => {
  const allocation = (target_share: number) => ({ task_type: '普通单', target_share });
  const defaults = '协作试点 · 调整';
  expect(planLabel(defaults, undefined, [allocation(0)]).title).toBe('人工参照（0% AI）');
  expect(planLabel(defaults, undefined, [allocation(0.5)]).title).toBe('AI 预审 50%');
  expect(planLabel('华东仓试行', undefined, [allocation(0.5)])).toMatchObject({
    title: '华东仓试行',
    badge: 'AI 50%',
  });
  expect(planLabel(defaults, undefined, [allocation(1)], '业务主管 2 人').title).toBe(
    'AI 预审 100% · 业务主管 2 人',
  );
  expect(planLabel(defaults, undefined, [allocation(0.75), allocation(0.25)]).title).toBe(
    'AI 预审 75% / 25%',
  );
  expect(planLabel('历史方案').badge).toBe('');
});

async function expectModelEntries(page: Page, name: string, effort = '') {
  for (const selector of ['.model-card', '.model-pill']) {
    const entry = page.locator(selector);
    await expect(entry.locator('.truncate')).toHaveText(name);
    const badge = entry.locator('.effort-badge');
    if (effort) {
      await expect(badge).toBeVisible();
      await expect(badge).toHaveText(effort);
      expect(await entry.getAttribute('title')).toContain(name + ' · 推理：' + effort);
    } else {
      await expect(badge).toHaveCount(0);
      await expect(entry).not.toHaveAttribute('title', /推理/);
    }
  }
}

async function expectModelStatus(page: Page, name: string, effort = '') {
  const status = page.locator('.model-picker .status');
  await expect(status.locator('b')).toHaveText(name);
  if (effort) {
    await expect(status.locator('.effort-badge')).toHaveText('推理：' + effort);
    expect(await status.getAttribute('title')).toContain(name + ' · 推理：' + effort);
  } else {
    await expect(status.locator('.effort-badge')).toHaveCount(0);
    await expect(status).not.toHaveAttribute('title', /推理/);
  }
}

async function checkModelWidths(page: Page, allowEllipsis = false) {
  for (const [width, height] of [
    [1280, 800],
    [1440, 900],
    [1920, 1080],
  ]) {
    await page.setViewportSize({ width, height });
    await page.evaluate(() => document.fonts.ready);
    const containers =
      'html,.rail,.model-card,.current-model,.assistant-head,.model-pill,.effort-badge';
    const labels = '.current-model .truncate,.model-pill .truncate';
    const overflow = await page
      .locator(allowEllipsis ? containers : containers + ',' + labels)
      .evaluateAll((nodes) =>
        nodes.filter((n) => n.scrollWidth > n.clientWidth).map((n) => n.className),
      );
    expect(overflow, width + '×' + height).toEqual([]);
  }
}

test('六家模型的强度默认值、刻度位置、拖动与键盘操作', async ({ page }) => {
  const account = await page.request.post('/api/v1/auth/register', {
    data: { email: randomUUID() + '@example.org', password: randomUUID() },
  });
  expect(account.ok()).toBeTruthy();
  await page.goto('/workbench');
  await page.getByRole('button', { name: '创建客服示例' }).click();
  await page.locator('.model-pill').click();
  const dialog = page.locator('dialog.model-picker');
  const slider = dialog.getByRole('slider', { name: '推理强度' });
  const ticks = dialog.locator('.ticks button');
  for (const [family, labels, initial] of [
    ['GPT', ['轻度', '中', '高', '极高', 'Max', 'Ultra'], 1],
    ['Gemini', ['Low', 'Medium', 'High', 'Extra High'], 1],
    ['Claude', ['Low', 'Medium', 'High', 'Extra High', 'Max'], 1],
    ['DeepSeek', ['关闭', '低', '高', 'Max'], 2],
    ['Qwen', ['关闭', '低', '中', '高', '极高'], 3],
    ['自定义 API', ['默认', '低', '中', '高', '极高'], 0],
  ] as const) {
    await dialog.locator('.provider').filter({ hasText: family }).click();
    await expect(ticks).toHaveText([...labels]);
    await expect(slider).toHaveAttribute('max', String(labels.length - 1));
    await expect(slider).toHaveValue(String(initial));
    await expect(slider).toHaveAttribute('aria-valuetext', labels[initial]);
    await expect(dialog.locator('.scale i')).toHaveCount(labels.length);
    for (const [width, height] of [
      [1280, 800],
      [1440, 900],
      [1920, 1080],
    ]) {
      await page.setViewportSize({ width, height });
      await page.evaluate(() => document.fonts.ready);
      const issues = await dialog.evaluate((root) => {
        const center = (node: Element) => {
          const box = node.getBoundingClientRect();
          return box.left + box.width / 2;
        };
        const dots = root.querySelectorAll('.scale i');
        const buttons = [...root.querySelectorAll('.ticks button')];
        const overflow = [
          root,
          ...root.querySelectorAll('.config,.effort,.ticks,.track,.ticks button'),
        ].filter((n) => n.scrollWidth > n.clientWidth);
        const misplaced = buttons.filter(
          (button, i) =>
            Math.abs(center(button) - center(dots[i])) > 1 ||
            getComputedStyle(button).whiteSpace !== 'nowrap',
        );
        return [...overflow, ...misplaced].map((n) => n.className || n.textContent);
      });
      expect(issues, family + ' ' + width).toEqual([]);
    }
    const box = (await slider.boundingBox())!;
    const y = box.y + box.height / 2;
    await page.mouse.move(box.x + 13, y);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width - 13, y, { steps: 6 });
    await page.mouse.up();
    await expect(slider).toHaveValue(String(labels.length - 1));
    await expect(dialog.locator('.effort .effort-badge')).toHaveText(labels[labels.length - 1]);
    await slider.press('Home');
    await expect(slider).toHaveAttribute('aria-valuetext', labels[0]);
    await slider.press('ArrowRight');
    await expect(slider).toHaveAttribute('aria-valuetext', labels[1]);
    await expect(ticks.nth(1)).toHaveAttribute('aria-pressed', 'true');
  }
});

test('模型卡片、折叠入口与助手胶囊共享当前账号的选择', async ({ page }) => {
  const key = randomUUID();
  const probes: unknown[] = [];
  const server = createServer(async (req, res) => {
    let raw = '';
    for await (const part of req) raw += part;
    const body = JSON.parse(raw);
    if (
      req.url !== '/v1/chat/completions' ||
      req.headers.authorization !== 'Bearer ' + key ||
      body.model !== 'deepseek-v4-pro' ||
      body.stream !== false
    ) {
      res.writeHead(401).end();
      return;
    }
    probes.push([body.reasoning_effort, body.thinking]);
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify({ choices: [{ message: { content: 'OK' } }] }));
  });
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  try {
    const addr = server.address();
    if (!addr || typeof addr === 'string') throw new Error('未能启动回环服务');
    const account = await page.request.post('/api/v1/auth/register', {
      data: { email: randomUUID() + '@example.org', password: randomUUID(), nickname: '林主管' },
    });
    expect(account.ok()).toBeTruthy();
    await page.setViewportSize({ width: 1920, height: 1080 });
    await page.goto('/workbench');
    async function evidence(name: string, dir = process.env.EM_WORKBENCH_2_EVIDENCE) {
      if (!dir) return;
      await page.locator('.toast').waitFor({ state: 'hidden' });
      await page.mouse.move(0, 0);
      await page.evaluate(() => document.fonts.ready);
      await page.screenshot({ path: join(dir, name + '.png'), animations: 'disabled' });
    }
    const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
    await click('创建客服示例');
    const card = page.locator('.model-card'),
      pill = page.locator('.model-pill'),
      dialog = page.locator('dialog.model-picker');
    await expect(card).toContainText('AI 模型');
    await expectModelEntries(page, '离线模式');
    await card.click();
    await expect(dialog).toContainText('选择 AI 模型');
    await expectModelStatus(page, '离线模式');
    for (const label of ['Qwen', 'DeepSeek', 'GPT', 'Gemini', 'Claude', '自定义 API']) {
      await expect(dialog.locator('.provider').filter({ hasText: label })).toBeVisible();
    }
    await expect(dialog.locator('.provider').filter({ hasText: 'Claude' })).toContainText(
      'claude-opus-5-6 · claude-sonnet-5-6',
    );
    await dialog.locator('.provider').filter({ hasText: '自定义 API' }).click();
    const cleanupDir = process.env.EM_WORKBENCH_2B_EVIDENCE;
    const modelId = dialog.getByLabel('模型 ID');
    const reset = dialog.getByRole('button', { name: '恢复默认' });
    await expect(modelId).toBeVisible();
    await expect(modelId).toHaveValue('');
    await modelId.fill('qwen3.7-max-2026-05-20');
    await expect(modelId).toHaveValue('qwen3.7-max-2026-05-20');
    await expect(reset).toHaveCount(0);
    await modelId.blur();
    if (cleanupDir) await evidence('03_custom_api_input', cleanupDir);
    const trigger = dialog.locator('[aria-haspopup=listbox]');
    const list = dialog.getByRole('listbox', { name: '选择模型' });
    const slider = dialog.getByRole('slider', { name: '推理强度' });
    await expect(trigger).toHaveCount(0);
    await expect(slider).toHaveValue('0');
    const catalogs = {
      GPT: [
        'GPT-6.3 Astra',
        'GPT-6.2 Astra',
        'GPT-6.2 Sol',
        'GPT-6.1 Terra',
        'GPT-6.1 Sol',
        'GPT-6 Astra',
        'GPT-6 Sol',
        'GPT-6 Luna',
        'GPT-5.6 Luna',
      ],
      Gemini: ['Gemini Neon', 'Gemini Carbon', 'Gemini Helium', 'Gemini Hydrogen'],
      Qwen: ['Qwen4 Max', 'Qwen4 35B-A3B', 'Qwen3.8 Max', 'Qwen3.8 Flash', 'Qwen3.7 Max'],
      DeepSeek: [
        'DeepSeek-V4 Pro',
        'DeepSeek-V4.1 Flash',
        'DeepSeek-V4 Flash',
        'DeepSeek-V3.2',
        'DeepSeek-V3.1',
      ],
      Claude: ['Claude Opus 5.6', 'Claude Sonnet 5.6'],
    };
    for (const [provider, labels] of Object.entries(catalogs)) {
      await dialog.locator('.provider').filter({ hasText: provider }).click();
      await expect(modelId).toHaveCount(0);
      await expect(trigger.locator('b')).toHaveText(labels[0]);
      if (provider === 'GPT' && cleanupDir) await evidence('01_gpt_clean', cleanupDir);
      await trigger.click();
      await expect(list.getByRole('option').locator('b')).toHaveText(labels);
      await expect(list.getByRole('option', { selected: true })).toContainText(labels[0]);
      if (provider === 'GPT') await evidence('01_gpt_dropdown_open');
      if (provider === 'Qwen') await evidence('03_qwen_deepseek_dropdown');
      await page.keyboard.press('Escape');
      await expect(list).toHaveCount(0);
      await expect(trigger).toBeFocused();
      await trigger.click();
      const option = list.getByRole('option').nth(1);
      const id = await option.locator('code').innerText();
      await option.click();
      await expect(trigger).toContainText(labels[1]);
      await expect(trigger.locator('code')).toHaveText(id);
      if (provider === 'Gemini') {
        await trigger.click();
        await page.keyboard.press('ArrowDown');
        await page.keyboard.press('Enter');
        await expect(trigger.locator('b')).toHaveText('Gemini Helium');
        await expect(trigger.locator('code')).toHaveText('gemini-helium');
        const box = (await slider.boundingBox())!;
        const y = box.y + box.height / 2;
        await page.mouse.move(box.x + 13, y);
        await page.mouse.down();
        await page.mouse.move(box.x + box.width * 0.75, y, { steps: 10 });
        await page.mouse.up();
        await expect(slider).toHaveAttribute('aria-valuetext', 'High');
        await expect(dialog).toContainText('适合复杂建模与方案推演');
        await expect(dialog.locator('.status')).toContainText('离线模式');
        await expect(reset).toHaveCount(0);
        if (cleanupDir) await evidence('02_gemini_clean', cleanupDir);
        await evidence('02_gemini_slider_high');
        await slider.press('ArrowRight');
        await expect(slider).toHaveAttribute('aria-valuetext', 'Extra High');
        await expect(dialog).toContainText('长链路深度推理，耗时较长');
        await slider.click({ position: { x: (box.width * 2) / 3, y: 13 } });
        await expect(slider).toHaveValue('2');
      }
    }
    await dialog.locator('.provider').filter({ hasText: 'DeepSeek' }).click();
    await trigger.click();
    await dialog.locator('.status').click();
    await expect(list).toHaveCount(0);
    await expect(trigger.locator('code')).toHaveText('deepseek-v4-pro');
    await click('高');
    await dialog.getByLabel('API Endpoint').fill('http://127.0.0.1:' + addr.port + '/v1');
    await dialog.getByLabel('API Key', { exact: true }).fill(key);
    await click('测试连接');
    await expect(dialog.getByRole('status')).toContainText(/连接成功 · \d+ ms/);
    expect(probes).toEqual([['high', { type: 'enabled' }]]);
    await expect(pill).toContainText('离线模式');
    await click('启用此模型');
    await expectModelEntries(page, 'DeepSeek-V4 Pro', '高');
    await page.reload();
    await expectModelEntries(page, 'DeepSeek-V4 Pro', '高');
    await checkModelWidths(page);
    await evidence('04_sidebar_pill_with_effort');
    await pill.click();
    await expect(reset).toBeVisible();
    await expectModelStatus(page, 'DeepSeek-V4 Pro', '高');
    await expect(slider).toHaveValue('2');
    await dialog.locator('.provider').filter({ hasText: 'Qwen' }).click();
    await expect(slider).toHaveValue('3');
    await dialog.locator('.provider').filter({ hasText: 'DeepSeek' }).click();
    await expect(slider).toHaveValue('2');
    const input = dialog.getByLabel('API Key', { exact: true });
    await expect(input).toHaveValue('');
    await expect(input).toHaveAttribute('placeholder', /留空沿用/);
    expect(
      await page.evaluate(
        (secret) =>
          [
            document.body.innerHTML,
            JSON.stringify(localStorage),
            JSON.stringify(sessionStorage),
          ].some((v) => v.includes(secret)),
        key,
      ),
    ).toBe(false);
    await dialog.locator('.ticks').getByText('关闭', { exact: true }).click();
    await click('测试连接');
    await expect(dialog.getByRole('status')).toContainText('连接成功');
    expect(probes).toEqual([
      ['high', { type: 'enabled' }],
      ['none', { type: 'disabled' }],
    ]);
    await expectModelStatus(page, 'DeepSeek-V4 Pro', '高');
    await click('启用此模型');
    await expectModelEntries(page, 'DeepSeek-V4 Pro', '关闭');
    await checkModelWidths(page);
    await pill.click();
    await dialog.locator('.provider').filter({ hasText: 'GPT' }).click();
    await dialog.locator('.provider').filter({ hasText: 'DeepSeek' }).click();
    await expect(slider).toHaveValue('0');
    await trigger.click();
    await list.getByRole('option').filter({ hasText: 'DeepSeek-V4.1 Flash' }).click();
    await click('Max');
    await click('启用此模型');
    await expectModelEntries(page, 'DeepSeek-V4.1 Flash', 'Max');
    await checkModelWidths(page, true);
    for (const [width, height] of [
      [1280, 800],
      [1440, 900],
      [1920, 1080],
    ]) {
      await page.setViewportSize({ width, height });
      for (const collapsed of [false, true]) {
        await card.click();
        await expect(dialog).toBeVisible();
        await expectModelStatus(page, 'DeepSeek-V4.1 Flash', 'Max');
        await dialog.locator('.provider').filter({ hasText: 'GPT' }).click();
        await trigger.click();
        await expect(list).toBeInViewport({ ratio: 1 });
        const overflows = await page
          .locator(
            'html,.rail,.model-card,.current-model,.assistant-head,.model-pill,.model-picker,.status,.providers,.config,.model-options,.model-trigger,.effort,.credentials',
          )
          .evaluateAll((nodes) =>
            nodes.filter((n) => n.scrollWidth > n.clientWidth).map((n) => n.className),
          );
        expect(overflows, width + '×' + height + ' collapsed=' + collapsed).toEqual([]);
        await page.keyboard.press('Escape');
        await expect(dialog).toBeVisible();
        await page.keyboard.press('Escape');
        await page.getByTitle(collapsed ? '展开项目栏' : '收起项目栏').click();
      }
    }
    await pill.click();
    await dialog.locator('.provider').filter({ hasText: 'Gemini' }).click();
    await click('Extra High');
    await dialog.getByLabel('API Endpoint').fill('http://127.0.0.1:' + addr.port + '/v1');
    await input.fill(key);
    await click('启用此模型');
    await expectModelEntries(page, 'Gemini Neon', 'Extra High');
    await checkModelWidths(page);
    await pill.click();
    await expectModelStatus(page, 'Gemini Neon', 'Extra High');
    await reset.click();
    await expectModelEntries(page, '离线模式');
    await pill.click();
    await expect(dialog).toBeVisible();
    await expectModelStatus(page, '离线模式');
    await expect(reset).toHaveCount(0);
  } finally {
    server.close();
  }
});

test('本机 Codex 模式可选择模型和推理强度，测试与启用请求一致', async ({ page }) => {
  const account = await page.request.post('/api/v1/auth/register', {
    data: { email: randomUUID() + '@example.org', password: randomUUID() },
  });
  expect(account.ok()).toBeTruthy();
  const base = await (await page.request.get('/api/v1/me/model')).json();
  const local = {
    ...base,
    provider: 'codex_cli',
    source: 'codex_cli',
    family: 'gpt',
    codex_available: true,
    codex_model: 'GPT · Codex 默认',
    model: 'GPT · Codex 默认',
    display_name: 'GPT · Codex 默认',
    reasoning_effort: 'auto',
  };
  const requests: unknown[] = [];
  await page.route('**/api/v1/me/model**', (route) => {
    const request = route.request();
    if (request.method() === 'GET') return route.fulfill({ json: local });
    const body = request.postDataJSON();
    requests.push(body);
    return route.fulfill({
      json:
        request.method() === 'POST'
          ? { ok: true, message: '连接成功', latency_ms: 5 }
          : { ...local, ...body, display_name: body.model, has_override: true },
    });
  });
  await page.goto('/workbench');
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  await click('创建客服示例');
  await expectModelEntries(page, 'GPT-6.3 Astra', '中');
  await checkModelWidths(page);
  await page.locator('.model-card').click();
  const dialog = page.locator('dialog.model-picker');
  await expectModelStatus(page, 'GPT-6.3 Astra', '中');
  const slider = dialog.getByRole('slider', { name: '推理强度' });
  await expect(slider).toHaveValue('1');
  await expect(dialog.locator('.status')).toContainText('本机 Codex 额度');
  await expect(page.locator('body')).not.toContainText('GPT · Codex 默认');
  await click('使用自定义 OpenAI API Key');
  await expect(dialog.getByLabel('模型 ID')).toHaveCount(0);
  await expect(dialog.getByLabel('API Key', { exact: true })).toBeVisible();
  await expect(dialog.locator('.model-trigger code')).toHaveText('gpt-6.3-astra');
  await click('使用本机 Codex 额度');
  await expect(dialog.locator('input[type=password],#model-id')).toHaveCount(0);
  await click('Max');
  await expectModelStatus(page, 'GPT-6.3 Astra', '中');
  await click('启用此模型');
  await expectModelEntries(page, 'GPT-6.3 Astra', 'Max');
  await checkModelWidths(page);
  await page.locator('.model-pill').click();
  await expectModelStatus(page, 'GPT-6.3 Astra', 'Max');
  await expect(slider).toHaveValue('4');
  await click('Ultra');
  await click('启用此模型');
  await expectModelEntries(page, 'GPT-6.3 Astra', 'Ultra');
  await page.locator('.model-pill').click();
  await dialog.locator('[aria-haspopup=listbox]').click();
  await expect(dialog.getByRole('option')).toHaveCount(9);
  await dialog.getByRole('option').last().click();
  await click('极高');
  await expectModelStatus(page, 'GPT-6.3 Astra', 'Ultra');
  await click('测试连接');
  await expect(dialog.getByRole('status')).toContainText('连接成功');
  await click('启用此模型');
  await expectModelEntries(page, 'GPT-5.6 Luna', '极高');
  await checkModelWidths(page);
  await page.locator('.model-pill').click();
  await expectModelStatus(page, 'GPT-5.6 Luna', '极高');
  const expected = { mode: 'codex_cli', model: 'gpt-5.6-luna', reasoning_effort: 'xhigh' };
  expect(requests).toEqual([
    { mode: 'codex_cli', model: 'gpt-6.3-astra', reasoning_effort: 'max' },
    { mode: 'codex_cli', model: 'gpt-6.3-astra', reasoning_effort: 'ultra' },
    expected,
    expected,
  ]);
});

test('仓储快捷入口、逐字证据、方案占比与六层简报在三档宽度可用', async ({ page }) => {
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  async function widths() {
    for (const width of [1280, 1440, 1920]) {
      await page.setViewportSize({ width, height: 900 });
      await expect
        .poll(() =>
          page.evaluate(() =>
            Array.from(
              document.querySelectorAll(
                'html,main,.home,.workspace,.guide,.brief,.plan-comparison,.views,.deck,.insights,.metric-grid,.cost-grid',
              ),
            )
              .filter((e) => e.scrollWidth > e.clientWidth)
              .map((e) => e.className),
          ),
        )
        .toEqual([]);
    }
  }
  await page.goto('/login');
  await click('立即注册');
  await page.locator('input[type=email]').fill(randomUUID() + '@example.org');
  await page.locator('input[type=password]').fill(randomUUID());
  await click('注册并进入');
  await expect(page.getByText('快速体验')).toBeVisible();
  await widths();
  await click('体验仓储案例（推荐）');
  await expect(page.locator('.guide')).toContainText('120 单');
  await click('提出问题');
  await expect(page.locator('.topic-points')).toHaveCount(3);
  await widths();
  const tip = page.getByLabel('整理资料说明');
  await tip.focus();
  await expect(page.getByRole('tooltip')).toContainText('最多 12 份');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('tooltip')).toHaveCount(0);
  await click('业务建模');
  await expect(page.locator('.rule-card')).toHaveCount(2);
  await widths();
  await click('原文依据 · 第4行');
  await expect(page.locator('dialog .highlight')).toContainText(
    '易碎品出库单一律由复核员人工核对，禁止使用 AI。',
  );
  await page.keyboard.press('Escape');
  await click('方案共创');
  await expect(page.locator('.valid')).toHaveCount(3);
  await expect(page.locator('.share')).toHaveCount(6);
  await widths();
  await expect(page.getByLabel('选择分工方案')).not.toBeVisible();
  await page.locator('.plan-focus summary').click();
  await expect(page.getByLabel('选择分工方案')).toBeVisible();
  await click('模拟对比');
  await click('确认条件并启动仿真');
  await expect(page.locator('.deck .live-values')).toHaveCount(3, { timeout: 40000 });
  await widths();
  await click('追因复盘');
  await expect(page.locator('.takeaway')).toBeVisible();
  await expect(page.locator('.insights nav button')).toHaveCount(6);
  await expect(page.locator('.insights table')).toHaveCount(0);
  await expect(page.locator('.metric-grid .sample')).toHaveCount(9);
  await widths();
  await click('数据明细');
  await expect(page.locator('.insights table')).toHaveCount(2);
  await widths();
});
