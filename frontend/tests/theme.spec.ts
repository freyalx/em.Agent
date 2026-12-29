import { randomUUID } from 'node:crypto';
import { join } from 'node:path';
import { expect, test, type Locator, type Page } from '@playwright/test';

const desktop = { width: 1440, height: 900 };
const storageKey = 'em.agent.workbench.theme';
const labels = { tech: '蓝白科技', midnight: '深海夜航', warm: '暖沙纸墨' };
type Theme = keyof typeof labels;
test.use({ viewport: desktop, reducedMotion: 'reduce' });

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
const radio = (page: Page, theme: Theme) =>
  page.getByRole('radio', { name: new RegExp(labels[theme]) });

async function capture(page: Page, name: string) {
  const dir = process.env.EM_WORKBENCH_4_EVIDENCE;
  if (!dir) return;
  expect(page.viewportSize()).toEqual(desktop);
  await page.locator('.toast').waitFor({ state: 'hidden' });
  await page.mouse.move(2, 4);
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: join(dir, name + '.png'), animations: 'disabled' });
}

async function account(page: Page) {
  const data = { email: randomUUID() + '@example.org', password: randomUUID(), nickname: '林主管' };
  const response = await page.request.post('/api/v1/auth/register', { data });
  expect(response.ok()).toBeTruthy();
  return data;
}

async function current(page: Page, theme: Theme) {
  await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
  expect(await page.evaluate((key) => localStorage.getItem(key), storageKey)).toBe(theme);
}

async function menu(page: Page, active: Theme) {
  await page.locator('.top .account').click();
  const trigger = page.locator('.drop-theme-trigger');
  await expect(trigger).toContainText(labels[active]);
  await expect(trigger).toHaveAttribute('aria-expanded', 'false');
  await trigger.click();
  await expect(trigger).toHaveAttribute('aria-expanded', 'true');
  const list = page.getByRole('radiogroup', { name: '工作台主题' });
  await expect(list.getByRole('radio')).toHaveCount(3);
  await expect(radio(page, active)).toBeChecked();
  await expect(radio(page, active).locator('.theme-check')).toBeVisible();
  await expect(list.locator('.theme-palette i')).toHaveCount(9);
}

async function select(page: Page, theme: Theme) {
  await radio(page, theme).click();
  await current(page, theme);
  await expect(radio(page, theme)).toBeChecked();
  await expect(page.locator('.drop-theme-trigger')).toContainText(labels[theme]);
  await expect(page.getByRole('radiogroup')).toBeVisible();
}

async function escape(page: Page) {
  await page.keyboard.press('Escape');
  await expect(page.locator('.drop')).toBeHidden();
  await expect(page.locator('.top .account')).toBeFocused();
}

async function checkWidths(page: Page) {
  for (const [width, height] of [
    [1280, 800],
    [1440, 900],
    [1920, 1080],
  ]) {
    await page.setViewportSize({ width, height });
    await expect(page.locator('.theme-submenu')).toBeInViewport({ ratio: 1 });
    await expect(page.locator('.drop')).toBeInViewport({ ratio: 1 });
    const overflow = await page
      .locator(
        'html,body,.top,.home,.shell,.workspace,.rail,.drop,.drop-theme-trigger,.theme-submenu,.theme-submenu [role=radio]',
      )
      .evaluateAll((nodes) =>
        nodes
          .filter((n) => n.scrollWidth > n.clientWidth)
          .map((n) => [n.className, n.scrollWidth - n.clientWidth]),
      );
    expect(overflow, page.url() + ' ' + width + '×' + height).toEqual([]);
  }
  await page.setViewportSize(desktop);
}

// Check actual text/surface pairs, including SVG fills. A dark token on the root
// alone cannot catch a white input or an unreadable label in a scoped component.
async function darkPair(surface: Locator, text?: string, svg = false) {
  await expect(surface).toBeVisible();
  await expect
    .poll(
      () =>
        surface.evaluate(
          (node, { text, svg }) => {
            const foreground = getComputedStyle(text ? node.querySelector(text)! : node);
            const background = getComputedStyle(node);
            function luminance(rgb: string) {
              const [r, g, b] = rgb
                .match(/[\d.]+/g)!
                .slice(0, 3)
                .map((v) => {
                  const s = Number(v) / 255;
                  return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
                });
              return 0.2126 * r + 0.7152 * g + 0.0722 * b;
            }
            const fg = luminance(svg ? foreground.fill : foreground.color);
            const fill = svg
              ? getComputedStyle(node.querySelector('.node')!).fill
              : background.backgroundColor;
            if (fill === 'rgba(0, 0, 0, 0)') return 0;
            const bg = luminance(fill);
            return (fg + 0.05) / (bg + 0.05);
          },
          { text, svg },
        ),
      { message: surface.toString() + ' 浅色文字与深色表面对比度' },
    )
    .toBeGreaterThanOrEqual(4.5);
}

test('蓝白科技默认生效，工作台与项目菜单切换三主题，回放和模型弹窗保持深色可读', async ({
  page,
}) => {
  await account(page);
  for (const [name, question] of [
    ['门店技术支持', '分担日常咨询后，收银故障能提前多久恢复？'],
    ['电商仓储出库审核', '如何分配普通出库单的 AI 预审比例，缩短办结时间？'],
  ]) {
    const response = await page.request.post('/api/v1/projects', {
      data: { name, draft: { question } },
    });
    expect(response.ok()).toBeTruthy();
  }
  await page.goto('/workbench');
  await current(page, 'tech');
  await expect(page.locator('.tabs .router-link-exact-active')).toHaveCSS(
    'color',
    'rgb(0, 85, 255)',
  );
  await expect(button(page, '新建项目')).toHaveCSS('background-image', /rgb\(23, 102, 255\)/);
  await button(page, '创建客服示例').click();
  await expect(page).toHaveURL(/\/projects\/[^/]+\/1$/);
  await current(page, 'tech');
  await expect(page.locator('.stepper .active')).toHaveAccessibleName('提出问题');
  await expect(page.locator('.rail')).toHaveCSS('background-color', 'rgb(246, 249, 254)');
  await expect(page.locator('.top .tabs .active')).toHaveCSS('color', 'rgb(0, 85, 255)');
  await expect(page.locator('.assistant-head > svg').first()).toHaveCSS('color', 'rgb(0, 85, 255)');
  await capture(page, '03_workspace_tech_default');
  await menu(page, 'tech');
  await checkWidths(page);
  await escape(page);

  const back = page.locator('.top .tabs').getByRole('link', { name: '工作台' });
  await back.click();
  await expect(page.locator('.project-card')).toHaveCount(3);
  await capture(page, '01_workbench_tech_default');
  await menu(page, 'tech');
  await checkWidths(page);
  await capture(page, '02_header_theme_dropdown');
  await select(page, 'midnight');
  await expect(page.locator('body')).toHaveCSS('background-color', 'rgb(8, 27, 54)');
  await darkPair(page.locator('.project-card').first(), 'h3');
  await escape(page);
  await page.reload();
  await current(page, 'midnight');
  await expect(page.locator('.welcome h1')).toHaveCSS('color', 'rgb(241, 245, 249)');
  await expect(page.locator('.project-card')).toHaveCount(3);
  await capture(page, '04_workbench_midnight');
  await page.locator('.tabs').getByText('我的', { exact: true }).click();
  await expect(page).toHaveURL('/me');
  await current(page, 'midnight');
  await darkPair(page.locator('.profile'), 'h2');
  await page.locator('.card-link').filter({ hasText: '客户服务' }).click();
  await expect(page).toHaveURL(/\/projects\/[^/]+\/1$/);
  await current(page, 'midnight');
  await expect(page.locator('.workspace')).toBeVisible();
  await expect(page.locator('.rail')).toHaveCSS('background-color', 'rgb(13, 34, 65)');
  await darkPair(page.locator('.rail'), '.group-head');
  await darkPair(page.locator('.top .picker select'));
  await darkPair(page.locator('.rail .group-head small').first());
  await darkPair(page.locator('.assistant .bubble').first());
  for (const [step, label] of [
    [2, '业务建模'],
    [3, '方案共创'],
  ] as const) {
    await button(page, label).click();
    await expect(page).toHaveURL(new RegExp('/' + step + '$'));
    await current(page, 'midnight');
    await darkPair(page.locator('.guide .brief'), 'h2');
    // The sample opens a draft. Only frozen plans appear in the asset tree.
    if (step === 3) await page.locator('.rail #assets-plans .item').first().click();
    await darkPair(page.locator('.rail .item[aria-pressed=true]'));
  }
  await button(page, '模拟对比').click();
  await expect(page).toHaveURL(/\/4$/);
  await current(page, 'midnight');
  await button(page, '确认条件并启动仿真').click();
  await expect(page.locator('.deck .live-values')).toHaveCount(2, { timeout: 40000 });
  await page.getByLabel('回放进度').fill('12');
  await expect(page.locator('.deck .run-panel').first()).toHaveAttribute('data-frame', '13');
  await page.getByLabel('回放进度').blur();
  await darkPair(page.locator('.live-values > div').first(), 'b');
  await darkPair(page.locator('.map .station').first(), '.name', true);
  await page.locator('.replay .deck').evaluate((node) => node.scrollIntoView({ block: 'center' }));
  await capture(page, '05_workspace_midnight_replay');
  await page.locator('.rail .model-card').click();
  const picker = page.locator('dialog.model-picker');
  await darkPair(picker, 'h2');
  await darkPair(picker.getByLabel('API Endpoint'));
  await capture(page, '06_model_picker_midnight');
  await picker.locator('.model-trigger').click();
  await darkPair(picker.getByRole('listbox'), 'button b');
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');

  await page.locator('.trusted-review').getByRole('button', { name: '五角色评审' }).click();
  await darkPair(page.getByRole('dialog'), 'p');
  await page.keyboard.press('Escape');
  await button(page, '决策简报').click();
  await page.getByRole('button', { name: /证据库 \(/ }).click();
  await page.locator('[data-evidence=E1]').click();
  await darkPair(page.locator('.proof'), 'td');
  await button(page, '追因复盘').click();
  await expect(page).toHaveURL(/\/5$/);
  await current(page, 'midnight');
  await button(page, '保存报告').click();
  await darkPair(page.getByLabel('复盘结论'));
  await button(page, '确认保存报告').click();
  await darkPair(page.locator('dialog.document-view'), '.readable h3');
  await darkPair(page.locator('.readable section').first(), 'h4');
  await page.keyboard.press('Escape');

  await menu(page, 'midnight');
  await select(page, 'warm');
  await expect(page.locator('.rail')).toHaveCSS('background-color', 'rgb(252, 246, 241)');
  await expect(page.locator('.top .tabs .active')).toHaveCSS('color', 'rgb(153, 84, 17)');
  await expect(page.locator('.assistant')).toHaveCSS('background-image', /rgb\(251, 239, 230\)/);
  await escape(page);
  await back.click();
  await current(page, 'warm');
  await expect(page.locator('.welcome')).toBeVisible();
  await expect(page.locator('.project-card')).toHaveCount(3);
  await capture(page, '07_workbench_warm');
  await menu(page, 'warm');
  await select(page, 'tech');
  await page.locator('.veil').click({ position: { x: 4, y: 4 } });
  await expect(page.locator('.drop')).toBeHidden();
  await expect(page.locator('.tabs .router-link-exact-active')).toHaveCSS(
    'color',
    'rgb(0, 85, 255)',
  );
});

test('登录页默认蓝白，个人页切换主题后退出与重登保留偏好，官网始终独立', async ({ page }) => {
  await page.goto('/login');
  await current(page, 'tech');
  await expect(page.locator('.access .shine')).toHaveCSS('color', 'rgb(0, 85, 255)');
  await capture(page, '08_login_tech_default');
  const user = await account(page);
  await page.goto('/me');
  await menu(page, 'tech');
  await select(page, 'midnight');
  await page.locator('.drop').getByText('退出登录').click();
  await expect(page).toHaveURL('/login');
  await current(page, 'midnight');
  await darkPair(page.locator('form.access'), 'h2');
  await page.locator('input[type=email]').fill(user.email);
  await page.locator('input[type=password]').fill(user.password);
  await button(page, '登录').click();
  await expect(page).toHaveURL('/workbench');
  await current(page, 'midnight');
  for (const theme of ['midnight', 'warm'] as const) {
    if (theme === 'warm') {
      await menu(page, 'midnight');
      await select(page, 'warm');
      await escape(page);
    }
    await page.locator('.tabs').getByText('官网首页').click();
    await expect(page).toHaveURL('/');
    await current(page, theme);
    await expect(page.locator('html')).toHaveCSS('color-scheme', 'light');
    await expect(page.locator('.landing-page')).toHaveCSS('background-color', 'rgb(255, 255, 255)');
    await expect(page.locator('#hero')).toHaveCSS('background-color', 'rgb(8, 27, 54)');
    await expect(page.locator('#sandbox')).toHaveCSS('background-color', 'rgb(242, 247, 255)');
    await expect(page.locator('.lp-nav .lp-action')).toHaveCSS(
      'background-color',
      'rgb(0, 85, 255)',
    );
    await page.locator('.lp-nav .lp-action').click();
    await expect(page).toHaveURL('/workbench');
    await current(page, theme);
  }
});

test('无效或无法读写的存储不会阻止工作台加载或会话内换肤', async ({ page }) => {
  await account(page);
  await page.goto('/workbench');
  await current(page, 'tech');
  await page.evaluate((key) => localStorage.setItem(key, 'invalid'), storageKey);
  await page.reload();
  await current(page, 'tech');
  await page.addInitScript((key) => {
    for (const method of ['getItem', 'setItem'] as const) {
      const original = Storage.prototype[method];
      Object.defineProperty(Storage.prototype, method, {
        value: function (...args: string[]) {
          if (args[0] === key) throw new DOMException('Storage blocked', 'SecurityError');
          return Reflect.apply(original, this, args);
        },
      });
    }
  }, storageKey);
  await page.reload();
  await menu(page, 'tech');
  await radio(page, 'tech').press('ArrowDown');
  await expect(radio(page, 'midnight')).toBeFocused();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'midnight');
  await expect(radio(page, 'midnight')).toBeChecked();
});
