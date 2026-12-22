import { readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { expect, test } from '@playwright/test';

test('report reading keeps navigation, evidence and mobile layout connected', async ({ page }) => {
  const seed = JSON.parse(readFileSync('.artifacts/e2e-report-seed.json', 'utf8')) as {
    kind: string;
    email: string;
    comparison_id: string;
  };
  expect(seed.kind).toBe('isolated_synthetic_fixture');
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/login');
  await page.getByRole('textbox', { name: '邮箱', exact: true }).fill(seed.email);
  await page.getByLabel('密码', { exact: true }).fill('Browser-test-passphrase-42');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await expect(page).toHaveURL('/');
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('console', (message) => {
    if (message.type() === 'error' || message.type() === 'warning') errors.push(message.text());
  });
  await page.goto(`/reports/${seed.comparison_id}`);
  const body = page.getByLabel('报告正文', { exact: true });
  const sources = page.getByRole('complementary', { name: '报告来源与域名' });
  const outline = page.getByRole('complementary', { name: '文档目录' });
  await expect(body).toBeVisible();
  await expect(sources).toBeVisible();
  await expect(outline).toBeVisible();
  await expect(page.locator('.document-report-cover')).toContainText('研究报告');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: join(tmpdir(), 'spyglass-report-desktop.png') });

  const domain = sources
    .getByRole('region', { name: '引用来源域名分布' })
    .getByRole('button')
    .first();
  await domain.click();
  await expect(domain).toHaveAttribute('aria-pressed', 'true');
  const citation = sources.locator('.report-source-card').first();
  await citation.getByRole('button').click();
  await expect(page.getByRole('dialog', { name: '证据来源' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  const reviews = page.locator('.report-review-details');
  await expect(reviews).toBeVisible();
  await expect(reviews.locator('blockquote').first()).toContainText(
    'Alpha is fast and easy but expensive.',
  );
  await reviews.getByRole('combobox', { name: '筛选评价产品' }).selectOption('Alpha');
  await reviews.getByRole('button', { name: '查看证据', exact: true }).first().click();
  await expect(page.getByRole('dialog', { name: '证据来源' })).toBeVisible();
  await page.keyboard.press('Escape');
  await reviews.scrollIntoViewIfNeeded();
  await page.screenshot({ path: join(tmpdir(), 'spyglass-user-reviews-desktop.png') });
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: '导出 PDF', exact: true }).click();
  await (await download).saveAs(join(tmpdir(), 'spyglass-user-reviews.pdf'));
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await outline.getByRole('button').last().click();
  await expect
    .poll(async () => Number(await outline.getByRole('progressbar').getAttribute('aria-valuenow')))
    .toBeGreaterThan(0);
  await page.getByRole('button', { name: '打开导航', exact: true }).click();
  await expect(page.getByRole('navigation', { name: '主导航' })).toBeVisible();
  await page.getByRole('button', { name: '关闭导航', exact: true }).click();

  await page.setViewportSize({ width: 390, height: 844 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await expect(body).toBeVisible();
  await expect(outline).toBeHidden();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: join(tmpdir(), 'spyglass-report-mobile.png') });
  await sources.scrollIntoViewIfNeeded();
  await expect(sources.getByRole('searchbox', { name: '搜索报告引用' })).toBeVisible();
  await sources.getByRole('searchbox', { name: '搜索报告引用' }).fill('no-matching-source');
  await expect(sources.getByText('没有匹配的引用')).toBeVisible();
  await reviews.scrollIntoViewIfNeeded();
  await expect(reviews.locator('blockquote').first()).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: join(tmpdir(), 'spyglass-user-reviews-mobile.png') });
  await page.emulateMedia({ media: 'print', reducedMotion: 'reduce' });
  await expect(sources).toBeHidden();
  await expect(outline).toBeHidden();
  await expect(page.locator('.report-reading-navigation')).toBeHidden();
  await expect(page.locator('.document-report-cover .document-title')).toHaveCSS(
    'color',
    'rgb(17, 17, 17)',
  );
  await expect(body).toBeVisible();
  expect(errors).toEqual([]);
});
