import { expect, test, type Page } from '@playwright/test';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

async function openIntake(page: Page, baseURL: string, message = '分析 Trae 产品的竞品') {
  const registered = await page.request.post('/api/v1/auth/register', {
    headers: { Origin: new URL(baseURL).origin },
    data: {
      email: `intake-${crypto.randomUUID()}@example.com`,
      password: 'Browser-test-passphrase-42',
      display_name: '研究范围验收',
    },
  });
  expect(registered.status()).toBe(201);
  await page.goto('/');
  await expect(page.getByRole('button', { name: '添加竞品', exact: true })).toHaveCount(0);
  await expect(page.getByText('公开来源检索', { exact: true })).toHaveCount(0);
  const input = page.getByRole('textbox', { name: '研究目标', exact: true });
  await input.fill(message);
  await input.press('Shift+Enter');
  await input.press('a');
  await expect(input).toHaveValue(`${message}\na`);
  await expect(page.getByRole('dialog', { name: '确认研究范围' })).toHaveCount(0);
  await input.fill(message);
  await input.dispatchEvent('keydown', { key: 'Enter', isComposing: true });
  await expect(page.getByRole('dialog', { name: '确认研究范围' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '开始分析', exact: true })).toBeEnabled();
  await input.press('Enter');
  return page.getByRole('dialog', { name: '确认研究范围' });
}

test('discovers peers, enforces six including the subject, and submits edited scope', async ({
  page,
  baseURL,
}) => {
  test.setTimeout(60_000);
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text());
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.route('**/api/v1/research/intake', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 16_000));
    await route.continue();
  });
  const dialog = await openIntake(page, baseURL!);
  await expect(dialog).toBeVisible({ timeout: 30_000 });
  await expect(page).toHaveTitle('Spyglass · 竞品分析工作台');
  await expect(dialog.getByRole('textbox', { name: '研究对象', exact: true })).toHaveValue('Trae');
  await expect(dialog.getByRole('combobox', { name: '研究方式' })).toHaveValue('product');
  await expect(dialog.getByRole('textbox', { name: '所属领域' })).toHaveValue('AI 代码编辑器');
  await expect(dialog.getByRole('combobox', { name: '研究对象与领域是否准确' })).toHaveCount(0);
  const dimensions = dialog.getByRole('group', { name: /分析维度/ });
  await expect(dimensions.getByRole('checkbox')).toHaveCount(10);
  await expect(dimensions.getByRole('checkbox', { checked: true })).toHaveCount(10);
  await expect(dialog.getByRole('textbox', { name: '额外补充' })).toHaveValue('');
  await expect(dialog.getByRole('textbox', { name: '额外补充' })).toHaveAttribute(
    'placeholder',
    '还有需要补充的信息吗？',
  );
  await expect(dialog.getByRole('checkbox', { name: 'Trae 研究对象' })).toBeDisabled();
  await expect(dialog.getByRole('checkbox', { name: 'Cursor', exact: true })).toBeChecked();
  await expect(dialog.getByRole('combobox', { name: '报告视角' })).toHaveValue('通用／综合');
  await expect(dialog.getByRole('combobox', { name: '目标市场' })).toHaveValue('不限');
  await expect(dialog.getByRole('combobox', { name: '目标用户' })).toHaveValue('不限');
  await expect(dialog.getByRole('combobox', { name: '信息时效' })).toHaveValue('不限时间');
  expect((await page.request.get('/api/v1/research')).ok()).toBe(true);
  expect((await (await page.request.get('/api/v1/research')).json()).data).toEqual([]);
  await page.screenshot({ path: join(tmpdir(), 'spyglass-research-intake-desktop.png') });
  await dialog.getByRole('textbox', { name: '补充竞品' }).fill('Test Editor Pro');
  await dialog.getByRole('button', { name: '添加', exact: true }).click();
  await expect(dialog.getByRole('alert')).toContainText('最多选择 6 个');
  await dialog.getByRole('checkbox', { name: 'Zed', exact: true }).uncheck();
  await dialog.getByRole('button', { name: '添加', exact: true }).click();
  await expect(
    dialog.getByRole('checkbox', { name: 'Test Editor Pro', exact: true }),
  ).toBeChecked();
  await dialog.getByRole('textbox', { name: '所属领域' }).fill('AI 编程工具');
  await dialog.getByRole('combobox', { name: '报告视角' }).selectOption('销售');
  await dialog.getByRole('combobox', { name: '目标市场' }).selectOption('北美');
  await dialog.getByRole('combobox', { name: '目标用户' }).selectOption('开发者');
  await dialog.getByRole('combobox', { name: '信息时效' }).selectOption('优先最新（近一月）');
  await dialog.getByRole('checkbox', { name: '市场份额', exact: true }).uncheck();
  await dialog.getByRole('textbox', { name: '额外补充' }).fill('关注团队迁移和销售话术');
  const submitted = page.waitForRequest(
    (request) =>
      request.method() === 'POST' &&
      /\/threads\/[^/]+\/runs$/.test(new URL(request.url()).pathname),
  );
  await dialog.getByRole('button', { name: '确认并开始分析', exact: true }).click();
  const body = (await submitted).postDataJSON();
  expect(body.research_brief).toMatchObject({
    scope_type: 'product',
    subject: 'Trae',
    domain: 'AI 编程工具',
    perspective: '销售',
    market: '北美',
    target_user: '开发者',
    freshness: '优先最新（近一月）',
    extra: '关注团队迁移和销售话术',
  });
  expect(body.research_brief.competitor_names).toHaveLength(6);
  expect(body.research_brief.competitor_names).toContain('Trae');
  expect(body.research_brief.competitor_names).toContain('Test Editor Pro');
  expect(body.research_brief.competitor_names).not.toContain('Zed');
  expect(body.research_brief.dimensions).toContain('技术架构');
  expect(body.research_brief.dimensions).toHaveLength(9);
  expect(body.research_brief.dimensions).not.toContain('市场份额');
  await expect(page).toHaveURL(/\/threads\/[\w-]+$/);
  await expect(page.locator('.activity-tool-tag').first()).toBeVisible();
  const threadId = new URL(page.url()).pathname.split('/').at(-1);
  const runs = await (await page.request.get(`/api/v1/threads/${threadId}/runs`)).json();
  expect(runs.data[0].research_brief).toMatchObject(body.research_brief);
  await page.reload();
  await expect(page.getByRole('textbox', { name: '追加研究需求' })).toBeVisible();
  expect(errors).toEqual([]);
});

test('mobile confirmation is editable, does not overflow, and can return without starting a run', async ({
  page,
  baseURL,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const dialog = await openIntake(page, baseURL!);
  await expect(dialog).toBeVisible();
  await dialog.getByRole('textbox', { name: '研究对象', exact: true }).fill('Trae Studio');
  await expect(dialog.getByRole('checkbox', { name: 'Trae Studio 研究对象' })).toBeChecked();
  await expect(dialog.getByRole('checkbox', { name: 'Trae 研究对象', exact: true })).toHaveCount(0);
  expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
  await page.screenshot({ path: join(tmpdir(), 'spyglass-research-intake-mobile.png') });
  await dialog.getByRole('button', { name: '返回修改需求', exact: true }).last().click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole('textbox', { name: '研究目标', exact: true })).toHaveValue(
    '分析 Trae 产品的竞品',
  );
  expect((await (await page.request.get('/api/v1/research')).json()).data).toEqual([]);
});

for (const viewport of [
  { name: 'desktop', width: 1440, height: 1000 },
  { name: 'mobile', width: 390, height: 844 },
]) {
  test(`domain research has freely selectable products on ${viewport.name}`, async ({
    page,
    baseURL,
  }) => {
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('console', (message) => {
      if (message.type() === 'error') errors.push(message.text());
    });
    await page.setViewportSize(viewport);
    if (viewport.name === 'mobile') await page.emulateMedia({ reducedMotion: 'reduce' });
    const dialog = await openIntake(page, baseURL!, '给出手机硬件领域的产品分析');
    await expect(dialog).toBeVisible();
    await expect(page).toHaveTitle('Spyglass · 竞品分析工作台');
    await expect(dialog.getByRole('combobox', { name: '研究方式' })).toHaveValue('domain');
    await expect(dialog.getByRole('textbox', { name: '研究主题', exact: true })).toHaveValue(
      '手机硬件领域的产品分析',
    );
    await expect(dialog.locator('.intake-subject')).toHaveCount(0);
    const products = dialog.getByRole('group', { name: /重点研究的产品/ });
    await expect(products.getByRole('checkbox')).toHaveCount(6);
    for (const checkbox of await products.getByRole('checkbox').all()) {
      await expect(checkbox).toBeEnabled();
      await expect(checkbox).toBeChecked();
    }
    await products.getByRole('checkbox', { name: '苹果 iPhone', exact: true }).uncheck();
    await dialog.getByRole('textbox', { name: '补充竞品' }).fill('荣耀手机');
    await dialog.getByRole('button', { name: '添加', exact: true }).click();
    await expect(products.getByRole('checkbox', { name: '荣耀手机', exact: true })).toBeChecked();
    await dialog.getByRole('textbox', { name: '研究主题', exact: true }).fill('手机产品竞争格局');
    await expect(products.getByRole('checkbox', { name: '手机产品竞争格局' })).toHaveCount(0);
    for (const checkbox of await products.getByRole('checkbox').all()) {
      await checkbox.uncheck();
    }
    await expect(
      dialog.getByRole('button', { name: '确认并开始分析', exact: true }),
    ).toBeDisabled();
    await products.getByRole('checkbox', { name: '三星 Galaxy', exact: true }).check();
    await products.getByRole('checkbox', { name: '荣耀手机', exact: true }).check();
    await dialog.getByRole('combobox', { name: '研究方式' }).selectOption('product');
    await expect(dialog.getByRole('textbox', { name: '研究对象', exact: true })).toHaveValue('');
    await expect(dialog.locator('.intake-subject')).toHaveCount(0);
    await expect(
      dialog.getByRole('button', { name: '确认并开始分析', exact: true }),
    ).toBeDisabled();
    await dialog.getByRole('textbox', { name: '研究对象', exact: true }).fill('三星 Galaxy');
    await expect(dialog.getByRole('checkbox', { name: '三星 Galaxy 研究对象' })).toBeDisabled();
    await dialog.getByRole('combobox', { name: '研究方式' }).selectOption('domain');
    await expect(dialog.locator('.intake-subject')).toHaveCount(0);
    await expect(products.getByRole('checkbox')).toHaveCount(7);
    await expect(
      products.getByRole('checkbox', { name: '三星 Galaxy', exact: true }),
    ).toBeEnabled();
    await dialog.getByRole('textbox', { name: '研究主题', exact: true }).fill('手机产品竞争格局');
    expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
      true,
    );
    await page.screenshot({ path: join(tmpdir(), `spyglass-domain-intake-${viewport.name}.png`) });
    const submitted = page.waitForRequest(
      (request) =>
        request.method() === 'POST' &&
        /\/threads\/[^/]+\/runs$/.test(new URL(request.url()).pathname),
    );
    await dialog.getByRole('button', { name: '确认并开始分析', exact: true }).click();
    const body = (await submitted).postDataJSON();
    expect(body.research_brief).toMatchObject({
      scope_type: 'domain',
      subject: '手机产品竞争格局',
      competitor_names: ['三星 Galaxy', '荣耀手机'],
    });
    await expect(page).toHaveURL(/\/threads\/[\w-]+$/);
    const threadId = new URL(page.url()).pathname.split('/').at(-1);
    const runs = await (await page.request.get(`/api/v1/threads/${threadId}/runs`)).json();
    expect(runs.data[0].research_brief).toMatchObject(body.research_brief);
    expect(errors).toEqual([]);
  });
}
