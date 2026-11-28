import { expect, test } from '@playwright/test';

test('profiles automatically show one summary paragraph without citations and survive refresh', async ({
  page,
  baseURL,
}) => {
  const registration = await page.request.post('/api/v1/auth/register', {
    headers: { Origin: new URL(baseURL!).origin },
    data: {
      email: `overview-${crypto.randomUUID()}@example.com`,
      password: 'Browser-test-passphrase-42',
      display_name: 'Overview fixture',
    },
  });
  expect(registration.status()).toBe(201);
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/competitors');
  await page.getByRole('button', { name: '新建竞品', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '新建竞品', exact: true });
  await dialog.getByLabel('产品名称', { exact: true }).fill('Alpha');
  await dialog.getByRole('button', { name: '保存档案', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(page.getByRole('region', { name: '基本资料检索' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '搜索并补全' })).toHaveCount(0);
  await expect(page.getByText('检索补全基本资料', { exact: true })).toHaveCount(0);
  await expect(page.locator('.center-facts')).toContainText('Synthetic Alpha Company', {
    timeout: 15_000,
  });
  await expect(page.locator('.center-facts')).toContainText('2020 年');
  await expect(page.locator('.profile-description')).toContainText('Synthetic product');
  const findings = page.locator('.profile-core-findings');
  await expect(findings).toContainText('Fresh synthesized decision');
  await expect(findings.getByRole('button', { name: /生成总结|重新总结/ })).toHaveCount(0);
  await expect(findings.locator('.profile-summary')).toHaveCount(1);
  await expect(findings.locator('ul, ol, li, a, button')).toHaveCount(0);
  await expect(findings).not.toContainText('[1]');
  await page.reload();
  await expect(findings).toContainText('Fresh synthesized decision');
  await expect(findings.locator('.profile-summary')).toHaveCount(1);
  await expect(findings.locator('ul, ol, li, a, button')).toHaveCount(0);
  await expect(findings.getByRole('button', { name: /生成总结|重新总结/ })).toHaveCount(0);
  await page.screenshot({
    path: '.artifacts/screenshots/competitor-overview-desktop.png',
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.evaluate(async () => {
    await Promise.all(document.getAnimations().map((animation) => animation.finished));
  });
  await expect(page.getByRole('button', { name: '搜索并补全' })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({
    path: '.artifacts/screenshots/competitor-overview-mobile.png',
    fullPage: true,
  });
  expect(errors).toEqual([]);
});
