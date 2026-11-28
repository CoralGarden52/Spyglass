import { expect, test } from '@playwright/test';

test('greets from the workbench, restores the reply, and researches a follow-up', async ({
  page,
  baseURL,
}) => {
  const response = await page.request.post('/api/v1/auth/register', {
    headers: { Origin: new URL(baseURL!).origin },
    data: {
      email: `greeting-${crypto.randomUUID()}@example.com`,
      password: 'Browser-test-passphrase-42',
      display_name: '问候测试',
    },
  });
  expect(response.status()).toBe(201);
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/');
  await page.getByRole('textbox', { name: '研究目标' }).fill('你好');
  await expect(page.getByRole('button', { name: '开始分析', exact: true })).toBeEnabled();
  await page.getByRole('textbox', { name: '研究目标' }).press('Enter');
  await expect(page).toHaveURL(/\/threads\/[\w-]+$/);
  const reply = page.locator('.message-assistant');
  await expect(reply).toHaveCount(1);
  await expect(reply).toContainText('我是竞品分析师 Spyglass');
  await expect(reply).toContainText('你想分析哪些产品');
  await expect(page.getByRole('button', { name: '查看报告', exact: true })).toBeDisabled();
  await expect(page.locator('.activity-tool-tag')).toHaveCount(0);
  await expect(page.locator('.stage-timeline li')).toHaveCount(1);
  await page.reload();
  await expect(reply).toHaveCount(1);
  await expect(reply).toContainText('我是竞品分析师 Spyglass');
  await expect(page.locator('.stage-timeline li')).toHaveCount(1);
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(reply).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: '.artifacts/screenshots/spyglass-greeting-mobile.png' });

  await page.setViewportSize({ width: 1586, height: 992 });
  const input = page.getByRole('textbox', { name: '追加研究需求' });
  const composer = page.locator('.session-composer');
  await expect(input).not.toHaveAttribute('placeholder');
  await expect(composer.locator('details')).toHaveCount(0);
  await expect(composer).not.toContainText('新增需求创建后继 Run');
  await expect(composer).not.toContainText('四项核心分析自动包含');
  await input.press('Enter');
  await expect(page.getByRole('dialog', { name: '确认研究范围' })).toHaveCount(0);
  await input.fill('你好，请分析 Alpha 的定价');
  await input.press('Shift+Enter');
  await input.press('a');
  await expect(input).toHaveValue('你好，请分析 Alpha 的定价\na');
  await expect(page.getByRole('dialog', { name: '确认研究范围' })).toHaveCount(0);
  await input.fill('你好，请分析 Alpha 的定价');
  await input.dispatchEvent('keydown', { key: 'Enter', isComposing: true });
  await expect(page.getByRole('dialog', { name: '确认研究范围' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '提交研究需求' })).toBeEnabled();
  await input.press('Enter');
  await page.getByRole('button', { name: '确认并开始分析', exact: true }).click();
  await expect(reply).toHaveCount(2);
  await expect(reply.last()).toContainText('研究已完成');
  await expect(page.getByRole('button', { name: '查看报告', exact: true })).toBeEnabled();
  await expect(page.locator('.activity-tool-tag')).toHaveCount(3);
  await expect(page.locator('.stage-timeline li')).toHaveCount(7);
  await page.screenshot({ path: '.artifacts/screenshots/spyglass-greeting-followup.png' });
  expect(errors).toEqual([]);
});
