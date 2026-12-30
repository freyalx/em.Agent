import { test, expect, type Page } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { join } from 'node:path';

test.use({ viewport: { width: 1440, height: 900 }, reducedMotion: 'reduce' });
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
const tab = (page: Page, name: string) => page.getByRole('tab', { name, exact: true });
const enter = (page: Page) => page.locator('.lp-nav').getByRole('link', { name: '进入工作台' });
const evidence = process.env.EM_WORKBENCH_3_EVIDENCE;
async function capture(page: Page, name: string, fullPage = false) {
  if (!evidence) return;
  await page.mouse.move(2, 4);
  await page.screenshot({ path: join(evidence, name + '.png'), animations: 'disabled', fullPage });
}
async function frame(page: Page, first: string, last = first) {
  const height = await page.evaluate(
    ([start, end]) => {
      const a = document.querySelector(start)!.getBoundingClientRect();
      const b = document.querySelector(end)!.getBoundingClientRect();
      return Math.ceil(b.bottom - a.top + 76);
    },
    [first, last],
  );
  await page.setViewportSize({ width: 1440, height });
  await page.locator(first).evaluate((node) => node.scrollIntoView());
  await expect(page.locator('.lp-nav')).toHaveClass(/scrolled/);
}

const cinemaActs = [
  ['AI 进入企业后，工作会怎样改变？', 'act1-enterprise', 'rgb(8, 27, 54)'],
  ['全量 AI 预审，为何反而排起长队？', 'act2-warehouse', 'rgb(28, 17, 10)'],
  ['先做多方案对照，再决定如何引入 AI', 'act3-compare', 'rgb(10, 38, 44)'],
];

async function expectAct(page: Page, number: number) {
  const [title, asset] = cinemaActs[number - 1];
  const active = page.locator('#hero video.lp-cinema-media.active');
  await expect(page.locator('#hero h1')).toHaveText(title);
  await expect(active).toHaveAttribute('poster', '/hero/' + asset + '.jpg');
  const sources = active.locator('source');
  await expect(sources).toHaveCount(2);
  for (const [i, format] of ['webm', 'mp4'].entries()) {
    await expect(sources.nth(i)).toHaveAttribute('type', 'video/' + format);
    await expect(sources.nth(i)).toHaveAttribute('src', '/hero/' + asset + '.' + format);
  }
}

async function expectPlayback(page: Page, playing: number | null) {
  const videos = page.locator('#hero video.lp-cinema-media');
  await expect
    .poll(() => videos.evaluateAll((items: HTMLVideoElement[]) => items.map((v) => v.paused)))
    .toEqual(cinemaActs.map((_, i) => i + 1 !== playing));
  if (playing === null) return;
  // Decoding runs on the browser's media clock, independent of page.clock.
  const video = videos.nth(playing - 1);
  await expect
    .poll(() =>
      video.evaluate(
        (v: HTMLVideoElement) =>
          v.videoWidth === 1920 && v.videoHeight === 1080 && v.readyState >= 2 && v.currentTime > 0,
      ),
    )
    .toBe(true);
}

async function openCinema(page: Page, reducedMotion: 'reduce' | 'no-preference' = 'no-preference') {
  await page.emulateMedia({ reducedMotion });
  await page.clock.install();
  // Freeze before mounting so network and rendering time never consume part of the first act.
  await page.clock.pauseAt(new Date(Date.now() + 60_000));
  await page.goto('/');
  const hero = page.locator('#hero');
  const live = hero.locator('[aria-live]');
  const background = () => page.mouse.move(720, 450);
  await background();
  await expectAct(page, 1);
  await expect(live).toHaveAttribute('aria-live', reducedMotion === 'reduce' ? 'polite' : 'off');
  return { hero, live, background };
}

test('首屏轮播在背景悬停时每 2 秒循环一幕', async ({ page }) => {
  await openCinema(page);
  for (const number of [2, 3, 1]) {
    await page.clock.runFor(2000);
    await expectAct(page, number);
  }
});

test('首屏轮播手动切幕后重新计时，键盘聚焦暂停', async ({ page }) => {
  const { hero, background } = await openCinema(page);
  await page.clock.runFor(1000);
  await button(page, '切换下一幕').click();
  await background();
  await expectAct(page, 2);
  await page.clock.runFor(1999);
  await expectAct(page, 2);
  await page.clock.runFor(1);
  await expectAct(page, 3);

  await hero.focus();
  await page.keyboard.press('Tab');
  const start = button(page, '体验示例沙盘');
  await expect(start).toBeFocused();
  await page.keyboard.press('ArrowLeft');
  await page.clock.runFor(3000);
  await expectAct(page, 2);
  await expectPlayback(page, 2);
  await start.blur();
  await page.clock.runFor(1999);
  await expectAct(page, 2);
  await page.clock.runFor(1);
  await expectAct(page, 3);
});

test('首屏轮播在控件悬停和离屏期间暂停，恢复后只播放剩余时间', async ({ page }) => {
  const { hero, live, background } = await openCinema(page);
  await page.clock.runFor(1000);
  for (const selector of ['.lp-next', '.lp-actions']) {
    await hero.locator(selector).hover();
    await page.clock.runFor(3000);
    await expectAct(page, 1);
    await expectPlayback(page, 1);
    const time = () =>
      hero.locator('video.active').evaluate((v: HTMLVideoElement) => v.currentTime);
    await expect.poll(time).not.toBe(await time());
    await background();
  }
  await page.clock.runFor(1000);
  await expectAct(page, 2);
  await expectPlayback(page, 2);
  await page.clock.runFor(1000);
  await page.locator('#scenarios').evaluate((n) => n.scrollIntoView());
  await expect(live).toHaveAttribute('aria-live', 'polite');
  await expectPlayback(page, null);
  await page.clock.runFor(3000);
  await expectAct(page, 2);
  await page.evaluate(() => window.scrollTo(0, 0));
  await expect(live).toHaveAttribute('aria-live', 'off');
  await expectPlayback(page, 2);
  await page.clock.runFor(1000);
  await expectAct(page, 3);
});

test('首屏轮播在减少动态效果时保持静态，偏好变化即时生效', async ({ page }) => {
  const { hero, live } = await openCinema(page, 'reduce');
  async function expectStatic(number: number) {
    await expect(hero.locator('video[preload=none]')).toHaveCount(3);
    await expectPlayback(page, null);
    await page.clock.runFor(3000);
    await expectAct(page, number);
    expect(await page.evaluate(() => document.getAnimations().length)).toBe(0);
  }
  await expectStatic(1);
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await expect(live).toHaveAttribute('aria-live', 'off');
  await expectPlayback(page, 1);
  await page.clock.runFor(2000);
  await expectAct(page, 2);
  await expectPlayback(page, 2);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await expect(live).toHaveAttribute('aria-live', 'polite');
  await expectStatic(2);
});

test('实体沙盘三幕实景、鼠标与键盘切幕、透明导航和第二屏衔接', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  // Use a real session so the guest profile probe's expected 401 cannot mask console errors.
  const registration = await page.request.post('/api/v1/auth/register', {
    data: {
      email: randomUUID() + '@example.org',
      password: randomUUID(),
      nickname: '沈经理',
    },
  });
  expect(registration.ok()).toBeTruthy();
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text());
  });
  await page.goto('/');
  const nav = page.locator('.lp-nav');
  const hero = page.locator('#hero');
  await expect(nav).not.toHaveClass(/scrolled/);
  await expect(nav).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)');
  await expect(nav.locator('.lp-user')).toHaveCSS('color', 'rgb(255, 255, 255)');
  await expect(hero).toHaveCSS('height', '900px');
  expect((await hero.boundingBox())?.y).toBe(0);
  await hero.locator('.lp-next').hover();
  const videos = hero.locator('video.lp-cinema-media');
  await expect(videos).toHaveCount(3);
  expect(
    await videos.evaluateAll((items: HTMLVideoElement[]) =>
      items.every((v) => v.muted && v.loop && v.playsInline && v.disablePictureInPicture),
    ),
  ).toBe(true);
  expect(
    await videos.evaluateAll((items: HTMLVideoElement[]) => items.map((v) => v.preload)),
  ).toEqual(['auto', 'metadata', 'metadata']);
  const posterWidths = await videos.evaluateAll((items: HTMLVideoElement[]) =>
    Promise.all(
      items.map(async (video) => {
        const poster = new Image();
        poster.src = video.poster;
        await poster.decode();
        return poster.naturalWidth;
      }),
    ),
  );
  expect(posterWidths).toEqual([1920, 1920, 1920]);

  await expect(page.locator('#hero .lp-act-count, #hero .lp-act-bars')).toHaveCount(0);
  await expect(hero.locator('.lp-act-selector img')).toHaveCSS('width', '46px');
  async function act(index: number) {
    await expectAct(page, index);
    await expectPlayback(page, index);
    const active = hero.locator('.lp-cinema-media.active');
    await expect(active).toHaveCSS('opacity', '1');
    await expect(active).toHaveCSS('transition-duration', '0.65s');
    await expect(active).toHaveCSS('transition-property', 'opacity');
    await expect(active).toHaveCSS('transform', 'none');
    await expect(hero).toHaveCSS('background-color', cinemaActs[index - 1][2]);
    const backdrop = hero.locator('.lp-cinema-backdrop');
    expect(await backdrop.evaluate((n) => n.scrollWidth - n.clientWidth)).toBe(0);
  }
  await act(1);
  await button(page, '切换下一幕').click();
  await act(2);
  await page.keyboard.press('ArrowRight');
  await act(3);
  await button(page, '切换下一幕').click();
  await act(1);
  await page.keyboard.press('ArrowLeft');
  await expectAct(page, 3);

  await page.evaluate(() => window.scrollTo(0, 41));
  await expect(nav).toHaveClass(/scrolled/);
  await page.evaluate(() => window.scrollTo(0, 40));
  await expect(nav).not.toHaveClass(/scrolled/);
  await button(page, '向下探索互动沙盘').click();
  const sandbox = page.locator('#sandbox');
  await expect.poll(() => sandbox.evaluate((node) => node.getBoundingClientRect().top)).toBe(76);
  await expect(sandbox.locator('h2')).toHaveText('走进可交互的模拟企业');
  await expect(sandbox.locator('.lp-enterprise')).toBeInViewport();
  await expect(nav).toHaveClass(/scrolled/);
  await expect(nav).toHaveCSS('background-color', 'rgb(255, 255, 255)');
  await expect(nav).toHaveCSS('position', 'sticky');
  expect((await nav.boundingBox())?.y).toBe(0);
  expect(errors).toEqual([]);
});

test('访客官网、吸顶导航、键盘与部门联动', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.goto('/');
  await expect(page.locator('h1')).toHaveText('AI 进入企业后，工作会怎样改变？');
  await expect(page).toHaveURL('/');
  await expect(page.locator('.toast.failure')).toHaveCount(0);
  const nav = page.locator('.lp-nav');
  await expect(nav).toHaveCSS('height', '76px');
  await expect(page.locator('#sandbox .lp-enterprise [role=button]')).toHaveCount(4);
  await expect(page.getByRole('img', { name: 'AI 中枢已接入' })).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  await capture(page, '01_landing_hero_1440');
  const trigger = button(page, '沙盘场景');
  await trigger.click();
  const menu = page.getByRole('menu');
  await expect(menu).toBeVisible();
  await expect(nav).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)');
  await expect(menu).toHaveCSS('background-color', 'rgb(255, 255, 255)');
  const items = menu.getByRole('menuitem');
  await expect(items).toHaveCount(4);
  for (const item of await items.all()) await expect(item).toHaveCSS('color', 'rgb(16, 24, 40)');
  if (evidence)
    await page.screenshot({
      path: join(evidence, '02_landing_nav_dropdown.png'),
      animations: 'disabled',
    });
  await page.keyboard.press('Escape');
  await expect(menu).toBeHidden();
  await expect(trigger).toBeFocused();
  await page.keyboard.press('ArrowDown');
  await expect(page.getByRole('menuitem').first()).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(tab(page, '电商仓储 · 出库审核')).toHaveAttribute('aria-selected', 'true');
  await expect(nav).toHaveCSS('background-color', 'rgb(255, 255, 255)');
  await expect(nav).toHaveCSS('position', 'sticky');
  await nav.getByText('首页', { exact: true }).click();
  await trigger.hover();
  await expect(menu).toBeVisible();
  await page.locator('h1').click();
  await expect(menu).toBeHidden();
  await button(page, '向下探索互动沙盘').click();
  await tab(page, '纯人工基线').click();
  await expect(page.getByRole('img', { name: 'AI 中枢休眠' })).toBeVisible();
  await page.keyboard.press('ArrowRight');
  await expect(page.getByRole('img', { name: 'AI 中枢已接入' })).toBeVisible();
  await expectAct(page, 1);
  await button(page, '仓储出库部').hover();
  await expect(page.locator('.lp-info')).toContainText('单证分拣');
  await button(page, '客户服务部').click();
  await expect(tab(page, '客户服务场景')).toHaveAttribute('aria-selected', 'true');
  await button(page, '研发交付部').focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('.lp-card.highlighted')).toContainText('研发与人才');
  await tab(page, '团队视角').click();
  await button(page, '组织与人才部').press('Space');
  await expect(tab(page, '员工视角')).toHaveAttribute('aria-selected', 'true');
  expect(errors).toEqual([]);
});

test('两类企业的任务路径、岗位压力和四项指标随方案联动', async ({ page }) => {
  await page.goto('/');
  await button(page, '查看推演流程').click();
  const metrics = page.locator('.lp-metrics b');
  const ai = page.locator('.lp-simulation [aria-label^="AI 处理节点"]');
  await expect(page.locator('.lp-division')).toContainText('人工阅读工单');
  await expect(ai).toContainText('未启用');
  await expect(metrics).toHaveText(['17.26 分', '93.06%', '0.51 分', '¥2400.00']);
  await frame(page, '#scenarios');
  await capture(page, '03_landing_scenarios_1440');
  await button(page, '在线试推演').first().click();
  await tab(page, 'AI 辅助').click();
  await expect(page.locator('.lp-division')).toContainText('AI 生成草稿');
  await expect(ai).toContainText('89 单');
  await expect(metrics).toHaveText(['9.16 分', '45.00%', '1.42 分', '¥2410.68']);
  await frame(page, '#schemes');
  await capture(page, '04_landing_scheme_service_ai');
  await tab(page, 'AI 主办').click();
  await expect(page.locator('.lp-division')).toContainText('人工处理异常情况');
  await expect(ai).toContainText('主办');
  await expect(metrics).toHaveText(['9.88 分', '25.83%', '2.97 分', '¥2414.52']);
  await tab(page, '电商仓储 · 出库审核').click();
  await expect(ai).toContainText('未启用');
  await tab(page, 'AI 辅助（50% 预审）').click();
  await expect(metrics.first()).toContainText('8.34');
  await tab(page, 'AI 主办（100% 全量预审）').click();
  await expect(page.getByRole('img', { name: '复核员 · 排队瓶颈' })).toContainText('峰值 9 件');
  await expect(page.locator('.lp-simulation')).toContainText('96 单集中复核');
  await expect(metrics).toHaveText(['10.19 分', '10.00%', '5.79 分', '¥1219.20']);
  await frame(page, '#schemes');
  await capture(page, '05_landing_scheme_warehouse_bottleneck');
});

test('组织视角、两组实测图表、只读报告及使用文档', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('.lp-list')).toContainText('新人成长路径');
  await tab(page, '团队视角').click();
  await expect(page.locator('.lp-list')).toContainText('复核闸口');
  await tab(page, '企业视角').click();
  await expect(page.locator('.lp-list')).toContainText('整班综合预算');
  await tab(page, '员工视角').click();
  await expect(page.locator('.lp-chart')).toContainText('35.45');
  const kpis = page.locator('.lp-kpis strong');
  await expect(kpis).toHaveText(['11.43 → 35.45', '6.59', '¥668.10']);
  await frame(page, '#impacts', '#cases');
  await capture(page, '06_landing_impacts_and_cases');
  await tab(page, '班次排队趋势').click();
  await page.locator('.lp-point').nth(7).hover();
  await expect(page.getByRole('tooltip')).toContainText('49.40 分钟');
  await tab(page, '核心指标对照').click();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.locator('.lp-nav').getByText('示例报告').click();
  const open = button(page, '预览示例决策报告'),
    dialog = page.getByRole('dialog');
  await open.click();
  await expect(dialog).toContainText('¥668.10');
  await expect(dialog).toContainText('task-50');
  await expect(dialog.getByRole('textbox')).toHaveCount(0);
  await capture(page, '07_landing_report_modal');
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await tab(page, '案例 B · 门店技术支持').click();
  await expect(page.locator('.lp-case')).toContainText('94.2%');
  await expect(kpis).toHaveText(['4.14 → 0.24', '0.00', '9.00']);
  await tab(page, '班次排队趋势').click();
  await page.locator('.lp-point').first().focus();
  await expect(page.getByRole('tooltip')).toContainText('0.00 分钟');
  await open.click();
  await expect(dialog).toContainText('13.14 分钟');
  await expect(dialog).toContainText('task-39');
  await button(page, '关闭').click();
  await frame(page, '#methodology', 'footer');
  await capture(page, '08_landing_tech_and_footer');
  await button(page, '查看使用文档').click();
  await expect(dialog).toContainText('CSV');
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.reload();
  await expect(page.locator('#hero')).toBeVisible();
  await page.evaluate(() => window.scrollTo(0, 0));
  await expect(page.locator('.lp-nav')).not.toHaveClass(/scrolled/);
  await capture(page, '09_landing_fullpage_1440', true);
});

async function register(page: Page) {
  await button(page, '立即注册').click();
  await page.getByPlaceholder('怎么称呼你？').fill('沈经理');
  await page.getByPlaceholder('输入邮箱地址').fill(randomUUID() + '@example.org');
  await page.getByPlaceholder('至少 8 位字符').fill(randomUUID());
  await button(page, '注册并进入').click();
}

test('登录后进入工作台，官网昵称、工作台链接与已登录示例直达', async ({ page }) => {
  await page.goto('/');
  await enter(page).click();
  await expect(page).toHaveURL('/login?redirect=%2Fworkbench');
  await register(page);
  await expect(page).toHaveURL('/workbench');
  await page.locator('.tabs').getByText('官网首页').click();
  await expect(page).toHaveURL('/');
  await expect(page.locator('.lp-user')).toHaveText('沈经理');
  await enter(page).click();
  await expect(page).toHaveURL('/workbench');
  await page.locator('.brand').click();
  await button(page, '体验示例沙盘').click();
  await expect(page).toHaveURL(/\/projects\/[^/]+\/4$/);
  await page.locator('.top .tabs').getByRole('link', { name: '工作台' }).click();
  await expect(page).toHaveURL('/workbench');
  await expect(page.locator('.project-card')).toHaveCount(1);
  await page.goto('/');
  await button(page, '启动真实项目').first().click();
  await expect(page).toHaveURL(/\/projects\/[^/]+\/1$/);
});

for (const [sample, step] of [
  ['service', 1],
  ['warehouse', 4],
] as const) {
  test('访客注册后一次性创建示例 · ' + sample, async ({ page }) => {
    await page.goto('/');
    if (sample === 'warehouse') await button(page, '体验示例沙盘').click();
    else await button(page, '启动真实项目').first().click();
    await expect(page).toHaveURL('/login?redirect=%2Fworkbench&sample=' + sample);
    await register(page);
    await expect(page).toHaveURL(new RegExp('/projects/[^/]+/' + step + '$'));
    await page.goBack();
    await expect(page).toHaveURL('/workbench');
    await page.reload();
    await expect(page.locator('.project-card')).toHaveCount(1);
  });
}

test('受保护页面回跳、登录品牌入口与非法 redirect 和 sample', async ({ page }) => {
  await page.goto('/me');
  await expect(page).toHaveURL('/login?redirect=%2Fme');
  await page.locator('.brand').click();
  await expect(page).toHaveURL('/');
  await page.goto('/me');
  await register(page);
  await expect(page).toHaveURL('/me');
  for (const url of [
    '//outside.invalid',
    'https://outside.invalid',
    '/login',
    '/\\outside.invalid',
  ]) {
    await page.goto('/login?redirect=' + encodeURIComponent(url));
    await expect(page).toHaveURL('/workbench');
  }
  await page.goto('/login?redirect=%2Fme');
  await expect(page).toHaveURL('/me');
  await page.goto('/workbench?sample=invalid');
  await expect(page.locator('.home')).toBeVisible();
  await expect(page.locator('.project-card')).toHaveCount(0);
});

test('三档桌面与窄屏全页、各区块及切换后的沙盘零横向溢出', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('h1')).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  for (const [width, height] of [
    [1280, 800],
    [1440, 900],
    [1920, 1080],
    [600, 800],
  ]) {
    await page.setViewportSize({ width, height });
    await expect(page.locator('#hero')).toHaveCSS('height', height + 'px');
    for (const number of [2, 3, 1]) {
      await button(page, '切换下一幕').click();
      await expectAct(page, number);
      const overflow = await page
        .locator('#hero')
        .evaluate((hero) => hero.scrollWidth - hero.clientWidth);
      expect(overflow, width + '×' + height + ' · 首屏').toBe(0);
    }
    for (const scene of ['客户服务场景', '电商仓储 · 出库审核']) {
      await tab(page, scene).click();
      await page.getByRole('tablist', { name: '引入方案' }).getByRole('tab').last().click();
      const overflows = await page
        .locator(
          'html,body,.landing-page,.lp-nav,.lp-wrap,main,main section,.lp-cinema-backdrop,.lp-facts,.lp-panel,.lp-enterprise,.lp-tabs,.lp-copy,.lp-chips,.lp-impacts,.lp-insight,.lp-list,.lp-simulation,.lp-chart,.lp-kpis,.lp-pillars,.lp-steps,footer',
        )
        .evaluateAll((nodes) =>
          nodes
            .filter((n) => n.scrollWidth !== n.clientWidth)
            .map((n) => [n.id || n.className || n.tagName, n.scrollWidth - n.clientWidth]),
        );
      expect(overflows, width + '×' + height + ' · ' + scene).toEqual([]);
    }
  }
});

test('默认动效启用时管线持续流转，滚动后可切换行业案例', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.goto('/');
  const particle = page.locator('#sandbox .lp-particle').first();
  await expect(particle).toHaveCSS('animation-name', 'lp-travel');
  const position = () => particle.evaluate((n) => getComputedStyle(n).offsetDistance);
  const initial = await position();
  await expect.poll(position).not.toBe(initial);
  await button(page, '沙盘场景').click();
  await page.getByRole('menuitem', { name: '门店技术支持' }).click();
  await expect(page.locator('#cases')).toHaveClass(/lp-revealed/);
  await expect(tab(page, '案例 B · 门店技术支持')).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('menu')).toBeHidden();
});

test('亮色官网、精简场景与减少动态效果下的静态直显', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('.landing-page')).toHaveCSS('background-color', 'rgb(255, 255, 255)');
  await expect(page.locator('.lp-insight')).toHaveCSS('background-color', 'rgb(240, 246, 255)');
  await expect(page.locator('.lp-insight')).toHaveCSS(
    'background-image',
    /linear-gradient.*255, 255, 255/,
  );
  await expect(page.locator('#methodology')).toHaveCSS('background-color', 'rgb(245, 247, 250)');
  await expect(page.locator('.lp-insight h3')).toHaveCSS('color', 'rgb(17, 24, 39)');
  for (const pillar of await page.locator('.lp-pillars article').all()) {
    await expect(pillar).toHaveCSS('background-color', 'rgb(255, 255, 255)');
    await expect(pillar.locator('p')).toHaveCSS('color', 'rgb(75, 85, 99)');
  }
  await expect(page.locator('#sandbox .lp-facts b')).toHaveText(['5', '3', '100%']);
  await button(page, '切换下一幕').click();
  expect(await page.evaluate(() => document.getAnimations().length)).toBe(0);
  await expect(page.locator('.lp-card')).toHaveCount(4);
  for (const card of await page.locator('.lp-card').all()) {
    await expect(card.locator('p')).toHaveText(/^.{1,17}？$/);
    await expect(card.locator('.lp-chips span')).toHaveCount(2);
  }
  for (const section of await page.locator('main > section').all()) {
    await section.scrollIntoViewIfNeeded();
    await expect(section).toBeInViewport();
    await expect(section).toHaveCSS('opacity', '1');
  }
  await page.locator('.lp-steps button').last().click();
  await expect(page.locator('#step-detail')).toContainText('调整一个条件复验');
  expect(
    await page.locator('.landing-page').evaluate((n) => n.getAnimations({ subtree: true }).length),
  ).toBe(0);
});

test('阅读进度、场景悬停、滑动胶囊与指标刷新', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.goto('/');
  const progress = page.locator('.lp-progress');
  const ratio = () => progress.evaluate((n) => new DOMMatrix(getComputedStyle(n).transform).a);
  await expect(progress).toHaveCSS('height', '2px');
  await expect.poll(ratio).toBe(0);
  await page.locator('#scenarios').evaluate((n) => n.scrollIntoView());
  await expect.poll(ratio).toBeGreaterThan(0);
  await expect(page.locator('#scenarios')).toHaveClass(/lp-revealed/);
  const cards = page.locator('.lp-card');
  expect(
    await cards.evaluateAll((ns) => ns.map((n) => getComputedStyle(n).animationDelay)),
  ).toEqual(['0s', '0.07s', '0.14s', '0.21s']);
  const card = cards.first();
  await card.hover();
  await expect(card).toHaveCSS('transform', 'matrix(1, 0, 0, 1, 0, -4)');
  await expect(card.locator('.lp-picture svg')).toHaveCSS('transform', /matrix\(1\.045,/);
  await expect(card.locator('.lp-link svg')).toHaveCSS('transform', 'matrix(1, 0, 0, 1, 4, 0)');
  const dash = () =>
    card.locator('.lp-track').evaluate((n) => getComputedStyle(n).strokeDashoffset);
  const offset = await dash();
  await expect.poll(dash).not.toBe(offset);

  const list = page.getByRole('tablist', { name: '引入方案' });
  const indicator = list.locator('.lp-tab-indicator');
  const start = await indicator.evaluate((n) => getComputedStyle(n).transform);
  await tab(page, 'AI 主办').click();
  await expect(indicator).toHaveCSS('transition-property', /transform/);
  await expect(indicator).not.toHaveCSS('transform', start);
  const aligned = () =>
    list.evaluate((n) => {
      const active = n.querySelector('[aria-selected=true]')!.getBoundingClientRect();
      const pill = n.querySelector('.lp-tab-indicator')!.getBoundingClientRect();
      return Math.max(Math.abs(pill.left - active.left), Math.abs(pill.width - active.width));
    });
  await expect.poll(aligned).toBeLessThan(1);
  await expect(page.locator('.lp-load').first()).toHaveCSS('transition-property', 'width');
  await expect(page.locator('.lp-metrics b').first()).toHaveCSS('animation-name', /lp-refresh/);
  await page.setViewportSize({ width: 1280, height: 800 });
  await expect.poll(aligned).toBeLessThan(1);
  await tab(page, '团队视角').click();
  await expect(page.locator('.lp-insight i').first()).toHaveCSS('animation-name', 'lp-grow');
  await expect(page.locator('.lp-insight b')).toHaveText(['51.67%', '70%']);
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await expect.poll(ratio).toBe(1);
});

test('实测图表入场与五步闭环的悬停、点击和键盘操作', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.goto('/');
  await page.locator('#cases').evaluate((n) => n.scrollIntoView());
  const bar = page.locator('.lp-bar').first();
  await expect(bar).toHaveCSS('animation-name', /lp-bar-rise/);
  await tab(page, '案例 B · 门店技术支持').click();
  await expect(bar).toHaveCSS('animation-name', /lp-bar-rise/);
  await tab(page, '班次排队趋势').click();
  // The tab can be visible while the chart below it is still outside the viewport.
  await page.locator('.lp-chart > svg').scrollIntoViewIfNeeded();
  await expect(page.locator('.lp-line').first()).toHaveCSS('animation-name', /lp-line-draw/);
  const point = page.locator('.lp-point').nth(1);
  await point.hover();
  await expect(point.locator('.lp-ripple')).toHaveCSS('animation-name', /lp-chart-ripple/);
  await expect(page.getByRole('tooltip')).toContainText('2.77 分钟');
  const steps = page.locator('.lp-steps button');
  const detail = page.locator('#step-detail');
  await expect(steps).toHaveCount(5);
  await expect(steps.first()).toHaveAttribute('aria-pressed', 'true');
  await expect(detail).toContainText('明确目标');
  await steps.nth(1).hover();
  await expect(detail).toContainText('核对岗位');
  await steps.nth(2).click();
  await expect(detail).toContainText('确定 AI 分工');
  await page.keyboard.press('ArrowRight');
  await expect(steps.nth(3)).toBeFocused();
  await expect(detail).toContainText('比较耗时与成本');
  await page.keyboard.press('End');
  await expect(detail).toContainText('调整一个条件复验');
  await page.keyboard.press('Home');
  await expect(steps.first()).toBeFocused();
  await expect(detail).toContainText('明确目标');
});

test('算境品牌贯穿官网、登录、工作台与项目通栏', async ({ page }) => {
  const title = '算境 · AI 入企沙盘';
  const dir = process.env.EM_SUANJING_EVIDENCE;
  async function brand(selector: string) {
    const link = page.locator(selector);
    await expect(link).toBeVisible();
    await expect(link).toContainText('算境');
    await expect(link.locator('small')).toBeVisible();
    await expect(link.locator('small')).toHaveText('AI 入企沙盘');
    const mark = link.locator('img');
    // Vite can inline the same public SVG in Vue templates.
    await expect(mark).toHaveAttribute('src', /^(?:\/mark\.svg$|data:image\/svg\+xml,.*sj-ring)/);
    await expect(mark).toBeVisible();
    await expect
      .poll(() => mark.evaluate((img: HTMLImageElement) => img.naturalWidth))
      .toBeGreaterThan(0);
  }
  async function checkWidths(containers: string, shot?: string) {
    await page.evaluate(() => document.fonts.ready);
    for (const [width, height] of [
      [1280, 800],
      [1440, 900],
      [1920, 1080],
    ]) {
      await page.setViewportSize({ width, height });
      const overflow = await page
        .locator('html,body,' + containers)
        .evaluateAll((nodes) =>
          nodes
            .filter((n) => n.scrollWidth > n.clientWidth)
            .map((n) => [n.className, n.scrollWidth - n.clientWidth]),
        );
      expect(overflow, containers + ' ' + width).toEqual([]);
    }
    if (dir && shot) {
      await page.mouse.move(2, 4);
      await page.screenshot({ path: join(dir, shot + '.png'), animations: 'disabled' });
    }
  }
  await page.goto('/');
  await expect(page).toHaveTitle(title);
  await expect(page.locator('link[rel="icon"][type="image/svg+xml"]')).toHaveAttribute(
    'href',
    '/mark.svg',
  );
  const iconWidth = await page.evaluate(async () => {
    const icon = new Image();
    icon.src = '/mark.svg';
    await icon.decode();
    return icon.naturalWidth;
  });
  expect(iconWidth).toBeGreaterThan(0);
  await brand('.lp-nav .lp-logo');
  await brand('footer .lp-logo');
  await expect(page.locator('.lp-eyebrow')).toHaveText(
    '多智能体企业仿真决策平台 · openJiuwen × em.Sim',
  );
  const pillars = page.locator('.lp-pillars article');
  await expect(pillars.locator('h3')).toHaveText([
    '多智能体专家团',
    '组织级仿真引擎',
    '全流程可信验证与增量演进',
  ]);
  await expect(pillars.locator('b')).toHaveText([
    'openJiuwen Swarm',
    'em.Sim',
    '证据溯源与单因素复验',
  ]);
  const subtitle = page.locator('footer .lp-logo small');
  await expect(subtitle).toHaveCSS('padding-top', '0px');
  await expect(subtitle).toHaveCSS('border-top-width', '0px');
  const copyright = page.locator('footer .lp-wrap > small');
  await expect(copyright).toHaveCSS('border-top-width', '1px');
  await expect(copyright).toHaveCSS('padding-top', '22px');
  await expect(copyright).toHaveText(title + ' · em.Agent · 基于 openJiuwen 与 em.Sim 构建');
  await expect(page.locator('body')).not.toContainText(/agentsociety|2\.9\.3/i);
  await checkWidths('.landing-page,.lp-nav,footer', '01_landing_brand');
  await page.setViewportSize({ width: 600, height: 800 });
  await expect(page.locator('.lp-nav .lp-logo small')).toBeHidden();
  await expect(page.locator('.lp-nav .lp-logo')).not.toHaveCSS('font-size', '0px');
  await page.locator('.lp-nav').getByText('登录', { exact: true }).click();
  await brand('.login .brand');
  await checkWidths('.login,.signin', '02_login_brand');
  await register(page);
  await expect(page).toHaveURL('/workbench');
  await brand('.top .brand');
  await checkWidths('.home,.top', '03_workbench_brand');
  await page.setViewportSize({ width: 700, height: 800 });
  await expect(page.locator('.top .brand-sub')).toBeHidden();
  await page.setViewportSize({ width: 1920, height: 1080 });
  await button(page, '创建客服示例').click();
  await expect(page.locator('.shell-body')).toBeVisible();
  await brand('.top .brand');
  await expect(page.locator('.top .brand')).toHaveAttribute('href', '/');
  await expect(page.locator('.rail .brand,.rail .waves')).toHaveCount(0);
  await checkWidths('.shell,.shell-body,.top,.rail,.rail-head', '04_project_brand');
  await page.getByTitle('收起项目栏').click();
  await brand('.top .brand');
  await checkWidths('.shell,.shell-body,.top,.rail,.rail-head');
  await page.locator('.top .tabs').getByText('官网首页').click();
  await expect(page).toHaveURL('/');
});
