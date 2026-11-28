import { expect, test } from '@playwright/test';

test('document links, lists, tables, shortcuts and save recovery survive reload', async ({
  page,
  baseURL,
}) => {
  test.setTimeout(90_000);
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  const registered = await page.request.post('/api/v1/auth/register', {
    headers: { Origin: new URL(baseURL!).origin },
    data: {
      email: `document-${crypto.randomUUID()}@example.com`,
      password: 'Browser-test-passphrase-42',
      display_name: '隔离文档交互验收',
    },
  });
  expect(registered.status()).toBe(201);
  await page.goto('/');
  await page
    .getByRole('textbox', { name: '研究目标', exact: true })
    .fill('Controlled fixture: compare Alpha for document operations');
  await page.getByRole('button', { name: '开始分析', exact: true }).click();
  await page.getByRole('button', { name: '确认并开始分析', exact: true }).click();
  await expect(page.locator('.run-status')).toContainText('已完成', { timeout: 30000 });
  await page.goto('/reports');
  await page
    .locator('.report-center-card')
    .getByRole('link', { name: '查看报告', exact: true })
    .click();
  await page.getByRole('button', { name: '编辑报告', exact: true }).click();
  await expect(page.getByRole('button', { name: '保存新版本', exact: true })).toBeDisabled();
  const body = page.getByRole('textbox', { name: '报告正文', exact: true });
  await body.fill('文档交互验收');
  await body.press('Control+a');
  await expect(page.locator('.document-toolbar input[type="color"]')).toHaveCount(0);
  const textColor = page.getByRole('combobox', { name: '文字颜色', exact: true });
  const highlightColor = page.getByRole('combobox', { name: '高亮颜色', exact: true });
  await expect(textColor.locator('option')).toHaveCount(7);
  await textColor.selectOption({ label: '蓝色' });
  await highlightColor.selectOption({ label: '浅黄' });
  await expect(body.locator('span[style*="color"]').first()).toHaveCSS('color', 'rgb(37, 99, 235)');
  await expect(body.locator('mark')).toHaveCSS('background-color', 'rgb(255, 241, 168)');
  await page.getByRole('button', { name: '添加链接', exact: true }).click();
  await page
    .getByRole('dialog', { name: '添加链接' })
    .getByRole('textbox')
    .fill('https://example.com/research');
  await page.getByRole('button', { name: '确认链接', exact: true }).click();
  await expect(body.locator('a')).toHaveAttribute('href', 'https://example.com/research');
  await page.getByRole('button', { name: '移除链接', exact: true }).click();
  await expect(body.locator('a')).toHaveCount(0);
  await page.getByRole('button', { name: '撤销', exact: true }).click();
  await expect(body.locator('a')).toHaveCount(1);
  await page.getByRole('button', { name: '重做', exact: true }).click();
  await expect(body.locator('a')).toHaveCount(0);
  await page.getByRole('button', { name: '撤销', exact: true }).click();
  await page.getByRole('combobox', { name: '段落样式', exact: true }).selectOption('0');
  await page.getByRole('button', { name: '居中对齐', exact: true }).click();
  await expect(body.locator('p').first()).toHaveCSS('text-align', 'center');
  await page.getByRole('combobox', { name: '段落样式', exact: true }).selectOption('2');
  await expect(body.locator('h2')).toContainText('文档交互验收');
  await page.getByRole('combobox', { name: '段落样式', exact: true }).selectOption('0');
  await body.press('Control+End');
  await body.press('Enter');
  await body.pressSequentially('需要核验的事项');
  await page.getByRole('button', { name: '待办列表', exact: true }).click();
  await expect(body.locator('li[data-type="taskItem"]')).toHaveCount(1);
  await body.getByRole('checkbox').check();
  await body.press('Control+End');
  await body.press('Enter');
  await body.press('Enter');
  await page.getByRole('button', { name: '插入表格', exact: true }).click();
  const table = body.locator('table');
  await expect(table.locator('tr')).toHaveCount(3);
  await table.locator('th').first().click();
  await page.keyboard.type('方案对比');
  await page.getByRole('button', { name: '添加行', exact: true }).click();
  await expect(table.locator('tr')).toHaveCount(4);
  await page.getByRole('button', { name: '添加列', exact: true }).click();
  await expect(table.locator('tr').first().locator('th,td')).toHaveCount(4);
  await page.getByRole('button', { name: '删除列', exact: true }).click();
  await expect(table.locator('tr').first().locator('th,td')).toHaveCount(3);
  await page.getByRole('button', { name: '删除行', exact: true }).click();
  await expect(table.locator('tr')).toHaveCount(3);
  await body.press('Control+s');
  await expect(page.getByRole('status')).toContainText('新版本已保存');
  await page.reload();
  await expect(page.locator('.report-document-canvas a')).toHaveAttribute(
    'href',
    'https://example.com/research',
  );
  await expect(page.locator('.report-document-canvas input[type="checkbox"]')).toBeChecked();
  await expect(page.locator('.report-document-canvas tr')).toHaveCount(3);
  await expect(page.locator('.report-document-canvas mark').first()).toHaveCSS(
    'background-color',
    'rgb(255, 241, 168)',
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: '编辑报告', exact: true }).click();
  await expect(page.getByRole('button', { name: '加粗', exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  const title = page.getByRole('textbox', { name: '报告标题', exact: true });
  await title.fill('保存失败仍保留的草稿');
  await page.route('**/api/v1/reports/*/document', (route) =>
    route.fulfill({
      status: 409,
      contentType: 'application/json',
      body: JSON.stringify({ error: { code: 'version_conflict', message: '报告已有新版本' } }),
    }),
  );
  await page.getByRole('button', { name: '保存新版本', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('当前修改仍保留在编辑器中');
  await expect(title).toHaveValue('保存失败仍保留的草稿');
  await page.unroute('**/api/v1/reports/*/document');
  await page.getByRole('button', { name: '保存新版本', exact: true }).click();
  await expect(page.locator('.document-title')).toHaveText('保存失败仍保留的草稿');
  expect(errors).toEqual([]);
});
