import { randomUUID } from 'node:crypto';
import { join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';

const original = '客服工单分流';
const renamed = '客户服务中心 · AI 工单预审试点';
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });

test.beforeEach(async ({ page }) => {
  const account = await page.request.post('/api/v1/auth/register', {
    data: { email: randomUUID() + '@example.org', password: randomUUID(), nickname: '林主管' },
  });
  expect(account.ok()).toBeTruthy();
  for (const [name, question] of [
    ['费用报销审核', '让 AI 初审报销单据后，财务人员能节省多少核对时间？'],
    ['电商仓储出库', '怎样分配普通出库单的 AI 预审比例，缩短办结时间？'],
    [original, '让 AI 预先分类普通咨询，能否缩短客户等待时间？'],
  ]) {
    const response = await page.request.post('/api/v1/projects', {
      data: { name, draft: { question } },
    });
    expect(response.ok()).toBeTruthy();
  }
  await page.goto('/workbench');
  await expect(page.locator('.project-card')).toHaveCount(3);
});

async function widths(page: Page) {
  await page.evaluate(() => document.fonts.ready);
  for (const [width, height] of [
    [1280, 800],
    [1440, 900],
    [1920, 1080],
  ]) {
    await page.setViewportSize({ width, height });
    const overflow = await page
      .locator(
        'html,body,.home,.projects,.project-card,.project-card > .row,dialog,.dialog-inner,.modal-actions,.profile,.top,.picker,.shell',
      )
      .evaluateAll((nodes) =>
        nodes
          .filter((n) => n.scrollWidth > n.clientWidth)
          .map((n) => [n.className, n.scrollWidth - n.clientWidth]),
      );
    expect(overflow, page.url() + ' ' + width).toEqual([]);
  }
}

async function capture(page: Page, name: string) {
  const dir = process.env.EM_WORKBENCH_9_EVIDENCE;
  if (dir) await page.screenshot({ path: join(dir, name + '.png'), animations: 'disabled' });
}

test('工作台与我的共享项目重命名，刷新后卡片与通栏同步', async ({ page }) => {
  const rename = button(page, '重命名项目 ' + original);
  const dialog = page.getByRole('dialog');
  const input = dialog.getByLabel('项目名称');
  const save = button(page, '保存');
  await widths(page);
  await rename.hover();
  await expect(rename).toHaveCSS('color', 'rgb(0, 85, 255)');
  await capture(page, '01_card_rename_button');
  await rename.click();
  await expect(page).toHaveURL('/workbench');
  await expect(dialog.getByRole('heading')).toHaveText('重命名项目');
  await expect(input).toBeFocused();
  await expect(input).toHaveValue(original);
  await expect(input).toHaveAttribute('maxlength', '160');
  await expect(save).toBeDisabled();
  await input.fill('    ');
  await expect(save).toBeDisabled();
  await input.fill(' ' + original + ' ');
  await expect(save).toBeDisabled();
  await input.fill(renamed);
  await button(page, '取消').click();
  await rename.click();
  await expect(input).toHaveValue(original);
  await input.fill(renamed);
  await widths(page);
  await page.mouse.move(2, 2);
  await capture(page, '02_rename_modal');
  await save.click();
  await expect(dialog).toBeHidden();
  await expect(page.locator('.toast')).toHaveText('已重命名项目');
  await page.mouse.move(0, 0);
  await expect(page.locator('.toast')).toHaveCSS('opacity', '1');
  const card = page.getByRole('link', { name: renamed, exact: true });
  await expect(card).toBeVisible();
  await capture(page, '03_after_rename_toast');
  await page.reload();
  await card.click();
  const selected = page.locator('.top .picker option:checked');
  await expect(selected).toHaveText(renamed);
  await page.locator('.top .tabs a[href="/me"]').click();
  await button(page, '重命名项目 ' + renamed).click();
  await expect(page).toHaveURL('/me');
  await expect(input).toHaveValue(renamed);
  await widths(page);
  const longName = '智能客服'.repeat(40);
  await input.fill(longName);
  await save.click();
  await expect(dialog).toBeHidden();
  await page.reload();
  const updated = page.getByRole('link', { name: longName, exact: true });
  await expect(updated).toBeVisible();
  await widths(page);
  await updated.click();
  await expect(selected).toHaveText(longName);
  await widths(page);
});

test('并发修改返回 409 后保留输入，用最新版本号重试', async ({ page }) => {
  const path = (await page.getByRole('link', { name: original }).getAttribute('href'))!;
  const endpoint = '/api/v1' + path.slice(0, path.lastIndexOf('/'));
  const { revision } = await (await page.request.get(endpoint)).json();
  await button(page, '重命名项目 ' + original).click();
  const input = page.getByLabel('项目名称');
  await input.fill('  ' + renamed + '  ');
  const other = await page.request.patch(endpoint, {
    data: { name: '客服中心试点', expected_revision: revision },
  });
  expect(other.ok()).toBeTruthy();
  const latest = await other.json();
  const conflict = page.waitForResponse((r) => r.url().endsWith(endpoint) && r.status() === 409);
  await button(page, '保存').click();
  await conflict;
  await expect(page.getByRole('alert')).toContainText('客服中心试点');
  await expect(input).toHaveValue(renamed);
  const retry = page.waitForRequest((r) => r.method() === 'PATCH' && r.url().endsWith(endpoint));
  await button(page, '保存').click();
  expect((await retry).postDataJSON()).toEqual({
    name: renamed,
    expected_revision: latest.revision,
  });
  await expect(page.getByRole('link', { name: renamed })).toBeVisible();
});

test('重命名提交期间防止误关，失败可继续编辑', async ({ page }) => {
  await button(page, '重命名项目 ' + original).click();
  const input = page.getByLabel('项目名称');
  await input.fill(renamed);
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(
    '**/api/v1/projects/*',
    async (route) => {
      await gate;
      await route.fulfill({ status: 503, json: { message: '暂时无法保存' } });
    },
    { times: 1 },
  );
  await button(page, '保存').click();
  try {
    await page.keyboard.press('Escape');
    await button(page, '关闭').click();
    await expect(button(page, '保存')).toBeDisabled();
    await expect(page.locator('.welcome [role=status]')).toHaveCount(0);
  } finally {
    release();
  }
  await expect(page.getByRole('alert')).toHaveText('暂时无法保存');
  await expect(input).toHaveValue(renamed);
  await expect(input).toBeEditable();
  await button(page, '取消').click();
  await expect(button(page, '重命名项目 ' + original)).toBeVisible();
});
