import { expect, test, type Page } from '@playwright/test';

async function register(page: Page, baseURL: string) {
  const response = await page.request.post('/api/v1/auth/register', {
    headers: { Origin: new URL(baseURL).origin },
    data: {
      email: `actions-${crypto.randomUUID()}@example.com`,
      password: 'Browser-test-passphrase-42',
      display_name: '隔离操作验收',
    },
  });
  expect(response.status()).toBe(201);
}

test('competitor create, edit and follow survive reload and start a real update', async ({
  page,
  baseURL,
}) => {
  test.setTimeout(60_000);
  await register(page, baseURL!);
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/competitors');
  await page.getByRole('button', { name: '新建竞品', exact: true }).click();
  const create = page.getByRole('dialog', { name: '新建竞品', exact: true });
  await create.getByLabel('产品名称', { exact: true }).fill('Alpha');
  await create.getByLabel('官网', { exact: true }).fill('https://alpha.example/');
  await create.getByLabel('所属赛道', { exact: true }).fill('隔离测试');
  await create.getByLabel('产品简介', { exact: true }).fill('CONTROLLED SYNTHETIC FIXTURE');
  await create.getByRole('button', { name: '保存档案', exact: true }).click();
  await expect(create).not.toBeVisible();
  await expect(page.locator('.competitor-profile-heading h2')).toContainText('Alpha');
  await expect(page.getByRole('button', { name: '已关注', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '编辑档案', exact: true }).click();
  const edit = page.getByRole('dialog', { name: '编辑竞品档案', exact: true });
  await edit.getByLabel('公司名称', { exact: true }).fill('隔离测试公司');
  await edit.getByRole('button', { name: '保存档案', exact: true }).click();
  await expect(edit).not.toBeVisible();
  await page.reload();
  await expect(page.locator('.center-facts')).toContainText('隔离测试公司');
  await page.getByRole('button', { name: '已关注', exact: true }).click();
  await expect(page.getByRole('button', { name: '关注竞品', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '我关注的', exact: true }).click();
  await expect(page.locator('.competitor-row')).toHaveCount(0);
  await page.reload();
  await expect(page.locator('.competitor-row')).toHaveCount(0);
  await page.getByRole('button', { name: '全部竞品', exact: true }).click();
  await expect(page.locator('.competitor-row')).toHaveCount(1);
  await page.goto('/intelligence');
  await page.getByRole('button', { name: '更新情报', exact: true }).click();
  const update = page.getByRole('dialog', { name: '更新竞争情报', exact: true });
  await update.getByRole('checkbox', { name: /Alpha/ }).check();
  await update.getByRole('button', { name: '开始更新', exact: true }).click();
  await expect(page).toHaveURL(/\/threads\/[\w-]+$/);
  await expect(page.locator('.run-status')).toContainText('已完成', { timeout: 30_000 });
  await page.goto('/intelligence');
  await expect(page.locator('.intelligence-item').first()).toBeVisible();
  await page.getByRole('combobox', { name: '情报时间范围', exact: true }).selectOption('0');
  await expect(page).toHaveURL(/days=0/);
  await page.reload();
  await expect(page.getByRole('combobox', { name: '情报时间范围', exact: true })).toHaveValue('0');
  await expect(page.locator('.intelligence-item').first()).toBeVisible();
  expect(errors).toEqual([]);
});

test('archive confirmation persists and keeps project history readable', async ({
  page,
  baseURL,
}) => {
  await register(page, baseURL!);
  await page.goto('/research');
  await page.getByRole('button', { name: '创建项目', exact: true }).click();
  await page.getByRole('textbox', { name: '项目名称', exact: true }).fill('隔离归档项目');
  await page.getByRole('button', { name: '保存项目', exact: true }).click();
  await expect(page.locator('.project-card')).toHaveCount(1);
  await page.getByRole('button', { name: '归档 隔离归档项目', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '归档调研项目', exact: true });
  await dialog.getByRole('button', { name: '取消', exact: true }).click();
  await expect(page.locator('.project-card .status-badge')).toHaveText('草稿');
  await page.getByRole('button', { name: '归档 隔离归档项目', exact: true }).click();
  await dialog.getByRole('button', { name: '确认归档', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await page.getByRole('button', { name: '已归档', exact: true }).click();
  await page.reload();
  await page.getByRole('button', { name: '已归档', exact: true }).click();
  await expect(page.locator('.project-card .status-badge')).toHaveText('已归档');
  await expect(page.getByRole('button', { name: '归档 隔离归档项目', exact: true })).toHaveCount(0);
  await page
    .locator('.project-card')
    .getByRole('link', { name: '隔离归档项目', exact: true })
    .click();
  await expect(page.getByRole('heading', { name: '隔离归档项目', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '新建研究会话', exact: true })).toBeDisabled();
});
