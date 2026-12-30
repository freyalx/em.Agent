import { test, expect, type Page } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { join } from 'node:path';

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
const count = (page: Page, label: string) =>
  page.locator('.home h2').filter({ hasText: label }).locator('small');

test.beforeEach(async ({ page }) => {
  const account = await page.request.post('/api/v1/auth/register', {
    data: { email: randomUUID() + '@example.org', password: randomUUID(), nickname: '林主管' },
  });
  expect(account.ok()).toBeTruthy();
});

async function checkWidths(page: Page) {
  await page.evaluate(() => document.fonts.ready);
  for (const [width, height] of [
    [1280, 800],
    [1440, 900],
    [1920, 1080],
  ]) {
    await page.setViewportSize({ width, height });
    const overflow = await page
      .locator('html, body, .home, .projects, .project-card, .reports, .profile')
      .evaluateAll((nodes) => Math.max(...nodes.map((n) => n.scrollWidth - n.clientWidth)));
    expect(overflow, page.url() + ' ' + width + '×' + height).toBe(0);
  }
}

async function capture(page: Page, name: string) {
  const dir = process.env.EM_WORKBENCH_1_EVIDENCE;
  if (dir) await page.screenshot({ path: join(dir, name + '.png'), animations: 'disabled' });
}

test('工作台取消和确认删除，刷新后仍可整卡打开保留的项目', async ({ page }) => {
  const target = '费用审核试验草稿';
  for (const [name, question] of [
    ['客服工单分流', '让 AI 预先分类普通咨询，能否缩短客户等待时间？'],
    ['仓储出库审核', '在保留逐单复核的前提下，怎样分配普通出库单的 AI 预审比例？'],
    [target, '报销单据由 AI 初审后，财务人员能节省多少核对时间？'],
  ]) {
    const response = await page.request.post('/api/v1/projects', {
      data: { name, draft: { question } },
    });
    expect(response.ok()).toBeTruthy();
  }
  await page.goto('/workbench');
  const remove = button(page, '删除项目 ' + target);
  const dialog = page.getByRole('dialog');
  const total = count(page, '我的项目');
  await expect(total).toHaveText('3');
  await expect(page.locator('.projects a button')).toHaveCount(0);
  await checkWidths(page);
  await remove.hover();
  await expect(remove).toHaveCSS('color', 'rgb(180, 35, 24)');
  await capture(page, '01_home_delete_button');
  await remove.click();
  await expect(page).toHaveURL('/workbench');
  await expect(dialog).toContainText('确认删除项目「' + target + '」？');
  await expect(dialog).toContainText('AI 对话与已保存报告，且无法恢复');
  await capture(page, '02_delete_confirm_modal');
  await button(page, '取消').click();
  await expect(dialog).toHaveCount(0);
  await expect(total).toHaveText('3');
  await remove.click();
  const refresh = page.waitForResponse('**/api/v1/projects?**');
  await button(page, '确认删除').click();
  expect((await (await refresh).json()).total).toBe(2);
  await expect(dialog).toHaveCount(0);
  await expect(remove).toHaveCount(0);
  await expect(total).toHaveText('2');
  await expect(page.locator('.toast')).toHaveText('已删除项目');
  await expect(page.locator('.toast')).toHaveCSS('opacity', '1');
  await page.mouse.move(0, 0);
  await capture(page, '03_home_after_delete');
  await page.reload();
  await expect(total).toHaveText('2');
  await expect(page.locator('.projects')).not.toContainText(target);
  const card = page.locator('.projects .panel').first();
  await page.getByPlaceholder('搜索项目').focus();
  await page.keyboard.press('Tab');
  await expect(card.getByRole('button', { name: /^重命名项目 / })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(card.getByRole('button', { name: /^删除项目 / })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(card.getByRole('link')).toBeFocused();
  await expect(card).toHaveCSS('outline-style', 'solid');
  const href = await card.getByRole('link').getAttribute('href');
  await card.click();
  await expect(page).toHaveURL(href!);
  await expect(page.getByRole('heading', { name: '提出问题', exact: true })).toBeVisible();
});

test('删除期间无法关闭，项目忙时保留弹窗和错误原因', async ({ page }) => {
  const created = await page.request.post('/api/v1/projects', { data: { name: '模拟中' } });
  const { id } = await created.json();
  await page.goto('/workbench');
  await button(page, '删除项目 模拟中').click();
  const message = '该项目有正在运行的模拟或 AI 生成任务，请等待完成后再删除';
  let release!: () => void;
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route('**/api/v1/projects/' + id, async (route) => {
    await pending;
    await route.fulfill({ status: 409, json: { code: 'project_busy', message, detail: null } });
  });
  await button(page, '确认删除').click();
  await expect(button(page, '正在删除…')).toBeDisabled();
  await expect(button(page, '取消')).toBeDisabled();
  await page.keyboard.press('Escape');
  await button(page, '关闭').click();
  await expect(page.getByRole('dialog')).toBeVisible();
  release();
  await expect(page.locator('dialog [role=alert]')).toHaveText(message);
  await expect(button(page, '确认删除')).toBeEnabled();
  await button(page, '取消').click();
  await expect(count(page, '我的项目')).toHaveText('1');
});

test('我的页面删除含报告的项目后同步刷新两个列表', async ({ page }) => {
  await page.goto('/workbench');
  await button(page, '创建客服示例').click();
  await button(page, '模拟对比').click();
  await button(page, '确认条件并启动仿真').click();
  await expect(page.locator('.deck .live-values')).toHaveCount(2, { timeout: 40000 });
  await button(page, '追因复盘').click();
  await button(page, '保存报告').click();
  await button(page, '确认保存报告').click();
  await expect(page.locator('.rail a[href="/me"] small')).toHaveText('1');
  await page.goto('/me');
  await expect(count(page, '我的项目')).toHaveText('1');
  await expect(count(page, '我的报告')).toHaveText('1');
  await expect(page.locator('.reports button')).toHaveCount(1);
  await checkWidths(page);
  await button(page, '删除项目 客户服务 AI 应用工作区').click();
  const refresh = page.waitForResponse('**/api/v1/me/reports?**');
  await button(page, '确认删除').click();
  expect((await (await refresh).json()).total).toBe(0);
  await expect(page).toHaveURL('/me');
  await expect(page.locator('.toast')).toHaveText('已删除项目');
  await expect(count(page, '我的项目')).toHaveText('0');
  await expect(count(page, '我的报告')).toHaveText('0');
  await expect(page.locator('.project-card, .reports button')).toHaveCount(0);
});
