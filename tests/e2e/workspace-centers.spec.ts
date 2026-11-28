import { readFileSync } from 'node:fs';
import { expect, test, type Page } from '@playwright/test';

test('populated centers fit a mobile viewport and preserve API error recovery', async ({
  page,
  baseURL,
}, testInfo) => {
  test.setTimeout(60_000);
  await loginSeed(page, baseURL!);
  await page.setViewportSize({ width: 390, height: 844 });
  for (const [path, selector] of [
    ['/competitors', '.competitor-row'],
    ['/intelligence', '.intelligence-item'],
    ['/reports', '.report-center-card'],
    ['/runs', '.trace-table tbody tr'],
  ]) {
    await page.goto(path);
    await expect(page.locator(selector).first()).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true);
    await page.screenshot({
      path: testInfo.outputPath(`${path.slice(1)}-mobile.png`),
      fullPage: true,
    });
  }
  await page.getByRole('link', { name: '查看记录', exact: true }).click();
  await expect(page.locator('.trace-step').first()).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
  await page.screenshot({ path: testInfo.outputPath('trace-detail-mobile.png'), fullPage: true });
  let unavailable = true;
  await page.route('**/api/v1/competitors?*', async (route) => {
    if (unavailable)
      await route.fulfill({
        status: 503,
        contentType: 'application/json',
        body: JSON.stringify({
          error: { code: 'test_unavailable', message: '隔离测试：服务暂时不可用' },
        }),
      });
    else await route.continue();
  });
  await page.goto('/competitors');
  await expect(page.getByRole('alert')).toContainText('服务暂时不可用');
  unavailable = false;
  await page.getByRole('button', { name: '重试', exact: true }).click();
  await expect(page.locator('.competitor-row')).toHaveCount(1);
});

const seed = JSON.parse(readFileSync('.artifacts/e2e-report-seed.json', 'utf8')) as {
  email: string;
  project_id: string;
  kind: string;
};

async function loginSeed(page: Page, baseURL: string) {
  expect(seed.kind).toBe('isolated_synthetic_fixture');
  const result = await page.request.post('/api/v1/auth/login', {
    headers: { Origin: new URL(baseURL).origin },
    data: { email: seed.email, password: 'Browser-test-passphrase-42' },
  });
  expect(result.ok()).toBeTruthy();
}

test('all sidebar destinations use real API records and link to their details', async ({
  page,
  baseURL,
}, testInfo) => {
  test.setTimeout(60_000);
  await loginSeed(page, baseURL!);
  await page.setViewportSize({ width: 1672, height: 941 });
  const errors: string[] = [];
  const failed: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('response', (response) => {
    if (response.url().includes('/api/v1/') && response.status() >= 400)
      failed.push(`${response.status()} ${response.url()}`);
  });
  await page.goto('/');
  const navigation = page.getByRole('navigation', { name: '主导航' });
  await expect(navigation.getByRole('link')).toHaveCount(7);
  await expect(navigation.getByRole('button', { disabled: true })).toHaveCount(0);
  await navigation.getByRole('link', { name: '我的调研', exact: true }).click();
  await expect(page.getByRole('heading', { name: '我的调研', exact: true })).toBeVisible();
  await expect(page.locator('.project-card')).toHaveCount(1);
  await page.screenshot({ path: testInfo.outputPath('research-desktop.png'), fullPage: true });
  await navigation.getByRole('link', { name: '竞品档案', exact: true }).click();
  await expect(page.locator('.competitor-profile-heading h2')).toContainText('Alpha');
  await expect(page.locator('.competitor-row')).toHaveCount(1);
  await page.locator('.competitor-row').click();
  await expect(page).toHaveURL(/\/competitors\/[\w-]+$/);
  await page.reload();
  await expect(page.locator('.competitor-profile-heading h2')).toContainText('Alpha');
  await page.screenshot({ path: testInfo.outputPath('competitors-desktop.png'), fullPage: true });

  await navigation.getByRole('link', { name: '竞争情报', exact: true }).click();
  await expect(page.locator('.intelligence-item').first()).toContainText(
    'CONTROLLED SYNTHETIC FIXTURE',
  );
  await page.getByRole('button', { name: '定价策略', exact: true }).click();
  await expect(page).toHaveURL(/category=pricing/);
  await expect(page.locator('.intelligence-item')).toHaveCount(1);
  await page.getByRole('button', { name: '查看证据', exact: true }).click();
  await expect(page.getByRole('dialog', { name: '证据来源' })).toBeVisible();
  await page.keyboard.press('Escape');
  await page.screenshot({ path: testInfo.outputPath('intelligence-desktop.png'), fullPage: true });

  await navigation.getByRole('link', { name: '报告中心', exact: true }).click();
  await expect(page.locator('.report-center-card')).toHaveCount(1);
  await page.screenshot({ path: testInfo.outputPath('reports-desktop.png'), fullPage: true });
  await page.locator('.selected-report-outline a').first().click();
  await expect(page.locator('.report-document-canvas > h2').first()).toBeInViewport();
  await page.goto('/reports');
  await page
    .locator('.report-center-card')
    .getByRole('link', { name: '查看报告', exact: true })
    .click();
  await expect(page.locator('.report-document-canvas > h2[id]')).toHaveCount(4);
  await expect(page.getByRole('button', { name: '打印 / 保存 PDF', exact: true })).toBeEnabled();
  const versions = await page.getByRole('combobox', { name: '报告版本' }).locator('option').count();
  expect(versions).toBeGreaterThanOrEqual(2);
  await page.getByRole('combobox', { name: '报告版本' }).selectOption({ index: versions - 1 });
  await expect(page.getByRole('button', { name: '编辑报告', exact: true })).toBeDisabled();
  await page.screenshot({ path: testInfo.outputPath('report-desktop.png'), fullPage: true });
  await page.getByRole('link', { name: '运行追踪', exact: true }).last().click();
  await expect(page.getByRole('heading', { name: '运行详情', exact: true })).toBeVisible();
  await expect(page.locator('.trace-step').first()).toBeVisible();
  await expect(page.locator('.run-event').first()).toBeVisible();
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: '导出记录', exact: true }).click();
  expect((await download).suggestedFilename()).toMatch(/^spyglass-run-.*\.json$/);
  await page.screenshot({ path: testInfo.outputPath('trace-desktop.png'), fullPage: true });
  await page.reload();
  await expect(page.locator('.trace-step').first()).toBeVisible();

  await navigation.getByRole('link', { name: '运行追踪', exact: true }).click();
  await expect(page.locator('.trace-table tbody tr')).toHaveCount(1);
  await page.screenshot({ path: testInfo.outputPath('runs-desktop.png'), fullPage: true });
  await page.getByRole('combobox', { name: '运行状态' }).selectOption('failed');
  await expect(page.getByRole('heading', { name: '暂无匹配运行' })).toBeVisible();
  await page.getByRole('combobox', { name: '运行状态' }).selectOption('completed');
  await expect(page.locator('.trace-table tbody tr')).toHaveCount(1);
  await navigation.getByRole('link', { name: '技能中心', exact: true }).click();
  await expect(page.locator('.skill-card')).toHaveCount(13);
  await page.getByRole('link', { name: '账户设置', exact: true }).click();
  await expect(page.getByRole('heading', { name: '个人账户' })).toBeVisible();
  expect(errors).toEqual([]);
  expect(failed).toEqual([]);
});

test('report editing creates a persistent version through the public API', async ({
  page,
  baseURL,
}) => {
  test.setTimeout(60_000);
  const registered = await page.request.post('/api/v1/auth/register', {
    headers: { Origin: new URL(baseURL!).origin },
    data: {
      email: `editor-${crypto.randomUUID()}@example.com`,
      password: 'Browser-test-passphrase-42',
      display_name: '隔离报告编辑验收',
    },
  });
  expect(registered.status()).toBe(201);
  await page.goto('/');
  await page
    .getByRole('textbox', { name: '研究目标', exact: true })
    .fill('Controlled fixture: compare Alpha for report editing');
  await page.getByRole('button', { name: '开始分析', exact: true }).click();
  await page.getByRole('button', { name: '确认并开始分析', exact: true }).click();
  await expect(page.locator('.run-status')).toContainText('已完成', { timeout: 30000 });
  await page.goto('/reports');
  await page
    .locator('.report-center-card')
    .getByRole('link', { name: '查看报告', exact: true })
    .click();
  await page.getByRole('button', { name: '编辑报告', exact: true }).click();
  await page.getByRole('textbox', { name: '报告标题', exact: true }).fill('我的新版调研报告');
  const body = page.getByRole('textbox', { name: '报告正文', exact: true });
  await body.fill('这是手工修订的结论，等待进一步核验。');
  await body.press('Control+a');
  await page.getByRole('button', { name: '加粗', exact: true }).click();
  await page.getByRole('button', { name: '斜体', exact: true }).click();
  await page.getByRole('button', { name: '高亮', exact: true }).click();
  await page.getByRole('combobox', { name: '字体', exact: true }).selectOption('Microsoft YaHei');
  await page.getByRole('combobox', { name: '字号', exact: true }).selectOption('18px');
  await page.getByLabel('文字颜色', { exact: true }).fill('#b42539');
  await expect(body.locator('strong')).toContainText('这是手工修订的结论');
  await page.getByRole('button', { name: '保存新版本', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('新版本已保存');
  await expect(page.locator('.document-paper')).toContainText('我的新版调研报告');
  await expect(page.locator('.document-paper')).toContainText('这是手工修订的结论');
  await page.reload();
  await expect(page.locator('.document-paper')).toContainText('我的新版调研报告');
  const formatted = page.locator('.report-document-canvas');
  await expect(formatted.locator('strong')).toContainText('这是手工修订的结论');
  await expect(formatted.locator('em')).toBeVisible();
  await expect(formatted.locator('mark')).toBeVisible();
  await expect(formatted.locator('span[style]')).toHaveCSS('color', 'rgb(180, 37, 57)');
  await expect(formatted.locator('span[style]')).toHaveCSS('font-size', '18px');
  await page.getByRole('button', { name: '编辑报告', exact: true }).click();
  await page.getByRole('textbox', { name: '报告标题', exact: true }).fill('未保存的标题');
  await page.getByRole('link', { name: '返回报告中心', exact: true }).click();
  await expect(page.getByRole('dialog', { name: '未保存的修改' })).toBeVisible();
  await page.getByRole('button', { name: '继续编辑', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '报告标题', exact: true })).toHaveValue(
    '未保存的标题',
  );
  await page.getByRole('button', { name: '取消', exact: true }).click();
  await page.getByRole('button', { name: '放弃修改', exact: true }).click();
  await expect(page.locator('.document-paper')).toContainText('我的新版调研报告');
  const pdf = page.waitForEvent('download');
  await page.getByRole('button', { name: '导出 PDF', exact: true }).click();
  const downloaded = await pdf;
  expect(downloaded.suggestedFilename()).toMatch(/^spyglass-report-.*-v\d+\.pdf$/);
  const stream = await downloaded.createReadStream();
  const parts: Buffer[] = [];
  for await (const part of stream!) parts.push(Buffer.from(part));
  const bytes = Buffer.concat(parts);
  expect(bytes.subarray(0, 5).toString()).toBe('%PDF-');
  expect(bytes.length).toBeGreaterThan(1000);
  await page.getByRole('combobox', { name: '报告版本' }).selectOption('1');
  await expect(page.locator('.document-paper')).not.toContainText('这是手工修订的结论');
  await expect(page.getByRole('button', { name: '编辑报告', exact: true })).toBeDisabled();
  await page.goto(`${page.url()}&edit=1`);
  await expect(page.getByRole('button', { name: '编辑报告', exact: true })).toBeDisabled();
  await expect(page.getByRole('button', { name: '导出 PDF', exact: true })).toBeEnabled();
});

test('all centers support mobile navigation and real empty accounts', async ({
  page,
  baseURL,
}, testInfo) => {
  test.setTimeout(60_000);
  const response = await page.request.post('/api/v1/auth/register', {
    headers: { Origin: new URL(baseURL!).origin },
    data: {
      email: `empty-centers-${crypto.randomUUID()}@example.com`,
      password: 'Browser-test-passphrase-42',
      display_name: '隔离空状态验收',
    },
  });
  expect(response.status()).toBe(201);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  for (const [name, heading] of [
    ['竞品档案', '建立你的竞品档案'],
    ['竞争情报', '暂无匹配情报'],
    ['报告中心', '暂无匹配报告'],
    ['运行追踪', '暂无匹配运行'],
  ]) {
    await page.getByRole('button', { name: '打开导航', exact: true }).click();
    await page
      .getByRole('navigation', { name: '主导航' })
      .getByRole('link', { name, exact: true })
      .click();
    await expect(page.getByRole('heading', { name: heading, exact: true })).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true);
  }
  await page.screenshot({ path: testInfo.outputPath('empty-mobile.png'), fullPage: true });
});
