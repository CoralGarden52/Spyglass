import { expect, test } from '@playwright/test';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

test.beforeEach(async ({ page, baseURL }) => {
  const response = await page.request.post('/api/v1/auth/register', {
    headers: { Origin: new URL(baseURL!).origin },
    data: {
      email: `baseline-${crypto.randomUUID()}@example.com`,
      password: 'Browser-test-passphrase-42',
      display_name: '测试研究员',
    },
  });
  expect(response.status()).toBe(201);
});

test('desktop workbench reads real API and respects the reference structure', async ({ page }) => {
  await page.setViewportSize({ width: 1672, height: 941 });
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/');
  await expect(page.getByRole('heading', { name: '你好，测试研究员' })).toBeVisible();
  await expect(page.getByRole('region', { name: '系统状态' })).toHaveCount(0);
  await expect(page.getByRole('heading', { name: '系统连接', exact: true })).toHaveCount(0);
  await expect(page.getByRole('complementary')).not.toContainText('场景技能');
  await expect(page.getByRole('button', { name: '开始分析' })).toBeDisabled();
  const input = page.getByRole('textbox', { name: '研究目标' });
  for (const template of [
    { title: '竞品发现', content: '后续深度分析的竞品池', range: '【1-5】' },
    { title: '产品对标', content: '最值得借鉴和补齐的产品方向' },
    { title: '市场洞察', content: '主要竞争焦点和机会窗口', range: '【1–3年】' },
    { title: '产品战略', content: '长期竞争壁垒的战略建议', range: '【6–12个月】' },
  ]) {
    await page.getByRole('button', { name: template.title }).click();
    await expect(input).toBeFocused();
    const prompt = await input.inputValue();
    expect(prompt).toContain(template.content);
    await expect(page.getByRole('button', { name: '开始分析', exact: true })).toBeDisabled();
    await input.fill(prompt.replace(/【目标[^】]*】/g, 'Alpha'));
    await expect(page.getByRole('button', { name: '开始分析', exact: true })).toBeEnabled();
    if (template.range) await expect(input).toHaveValue(new RegExp(template.range));
  }
  await page.getByRole('button', { name: '深度调研', exact: true }).click();
  await expect(page.getByRole('button', { name: '深度调研', exact: true })).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  await expect(page.getByRole('button', { name: '标准调研', exact: true })).toHaveAttribute(
    'aria-pressed',
    'false',
  );
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: join(tmpdir(), 'spyglass-templates-desktop.png'), fullPage: true });
  expect(errors).toEqual([]);
});

test('mobile navigation and keyboard input remain usable', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: '你好，测试研究员' })).toBeVisible();
  await page.getByRole('button', { name: '打开导航' }).click();
  await expect(page.getByRole('navigation', { name: '主导航' })).toBeVisible();
  await page.getByRole('button', { name: '关闭导航', exact: true }).click();
  await page.getByRole('link', { name: '新建调研' }).click();
  await expect(page.getByRole('textbox', { name: '研究目标' })).toBeFocused();
  await page.keyboard.type('Compare developer tools');
  await expect(page.getByRole('textbox', { name: '研究目标' })).toHaveValue(
    'Compare developer tools',
  );
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: join(tmpdir(), 'spyglass-templates-mobile.png'), fullPage: true });
});
