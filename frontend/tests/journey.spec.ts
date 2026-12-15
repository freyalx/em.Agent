import { expect, test, type Page } from '@playwright/test';
import { join } from 'node:path';

async function capture(page: Page, name: string) {
  if (!process.env.EM_SCREENSHOTS) return;
  await page.locator('.toast').waitFor({ state: 'hidden' });
  await page.evaluate(() => document.fonts.ready.then(() => true));
  await page.screenshot({ path: join(process.env.EM_SCREENSHOTS, name + '.png') });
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
  await capture(page, 'topic');
  await page.getByLabel('问题描述').fill('我们如何在保障人工复核的同时，缩短普通咨询响应时间？');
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
  await button('开始对比');
  await page.locator('.bars-chart').waitFor({ timeout: 30000 });
  await capture(page, 'compare');
  await page.locator('.stagebar .primary').click();
  await page.getByTitle('记录发现').first().waitFor();
  await capture(page, 'review');
  await page.getByTitle('记录发现').first().click();
  await page.locator('dialog textarea').fill('已核对首条业务记录');
  await button('确认保存');
  await page.getByText('已核对首条业务记录', { exact: false }).first().waitFor();
  await page.locator('.stagebar .primary').click();
  await button('确认保存');
  await page.getByText('查看我的报告').click();
  await expect(page.locator('.reports')).toContainText('复盘报告');
  await capture(page, 'profile');
  await button('退出登录');
  await page.locator('input[type=email]').fill(email);
  await page.locator('input[type=password]').fill('test-online-2026');
  await button('登录');
  await page.locator('.projects .panel').first().waitFor();
  await capture(page, 'home');
  await page.locator('.projects .panel').first().click();
  await page.getByRole('heading', { name: '追因复盘', exact: true }).waitFor();
  await button('配置复验');
  await button('确认启动复验');
  await expect(page.getByRole('heading', { name: '模拟对比', exact: true })).toBeVisible();
  await page.locator('.bars-chart').waitFor({ timeout: 30000 });
  await expect(page.getByLabel('切换对比').locator('option:checked')).toContainText('容量复验');
  await button('提出问题');
  await expect(page.getByLabel('问题描述')).toHaveValue(/保障人工复核/);
  await expect(page.locator('.proposal')).toContainText('已采纳');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByLabel('收起 AI 助手').click();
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
  await page.getByLabel('问题描述').fill('如何减轻人工坐席负担？');
  await page.getByText('提升客户满意度', { exact: true }).click();
  await page.getByLabel('业务场景', { exact: true }).selectOption({ label: '客户服务' });
  await page.locator('.evaluation input[type=checkbox]').first().check();
  await page.locator('.docs input[type=file]').setInputFiles({
    name: '制度.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('普通咨询由客服人工答复。'),
  });
  await page.getByTitle('查看原文').click();
  await expect(page.locator('dialog')).toContainText('普通咨询由客服人工答复。');
  await page.getByLabel('关闭', { exact: true }).click();
  await capture(page, 'small-desktop');
  await button('下一步：业务建模');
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
