import { readFileSync } from 'node:fs';
import { expect, test } from '@playwright/test';

test('real persisted report, source readback, repair versions and refresh', async ({ page }) => {
  const seed = JSON.parse(readFileSync('.artifacts/e2e-report-seed.json', 'utf8')) as {
    kind: string;
    email: string;
    project_id: string;
  };
  expect(seed.kind).toBe('isolated_synthetic_fixture');
  await page.setViewportSize({ width: 1586, height: 992 });
  await page.goto('/login');
  await page.getByRole('textbox', { name: '邮箱', exact: true }).fill(seed.email);
  await page.getByLabel('密码', { exact: true }).fill('Browser-test-passphrase-42');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await expect(page).toHaveURL('/');
  await page.goto(`/research/${seed.project_id}`);
  await page
    .getByRole('button', { name: /Controlled fixture report/ })
    .last()
    .click();
  await expect(
    page.getByRole('heading', { name: 'Controlled fixture report', exact: true }),
  ).toBeVisible();
  await expect(page.locator('.persisted-section')).toHaveCount(5);
  for (const skill of [
    'product_capability',
    'pricing_analysis',
    'user_sentiment',
    'market_landscape',
    'swot_analysis',
  ])
    await expect(page.locator(`#report-section-${skill}`)).toBeAttached();
  await expect(page.locator('.report-caveats')).toHaveCount(0);
  await expect(page.getByText('研究限制与说明', { exact: true })).toHaveCount(0);
  await page
    .context()
    .route('https://alpha.example/**', (route) =>
      route.fulfill({ contentType: 'text/html', body: '<h1>Synthetic source</h1>' }),
    );
  const openedSource = page.waitForEvent('popup');
  await page
    .locator('.report-claim')
    .first()
    .getByRole('link', { name: /^\[\d+\]$/ })
    .first()
    .click();
  const sourcePage = await openedSource;
  await expect(sourcePage).toHaveURL(/^https:\/\/alpha.example\//);
  await sourcePage.close();
  await page.getByText('质检与返工记录（2 次）', { exact: true }).click();
  await expect(page.getByText('第 1 次审查 · 定向返工', { exact: true })).toBeVisible();
  await expect(page.getByText('第 2 次审查 · 通过', { exact: true })).toBeVisible();
  await page.getByText(/DeepSeek 检索来源（/).click();
  await expect(page.locator('.source-card').first()).toBeVisible();
  await expect(page.locator('.source-card').first()).toContainText('Synthetic short UI snippet');
  await expect(page.locator('.source-card').first().getByRole('link')).toHaveAttribute(
    'target',
    '_blank',
  );
  await page.getByRole('textbox', { name: '搜索来源' }).fill('no-matching-controlled-source');
  await expect(page.getByText('没有匹配的来源')).toBeVisible();
  await page.getByRole('button', { name: '重置筛选' }).click();
  await page
    .locator('.source-card')
    .first()
    .getByRole('button', { name: /查看证据/ })
    .click();
  await expect(page.getByRole('dialog', { name: '证据来源' })).toBeVisible();
  await expect(page.getByRole('dialog')).toContainText('CONTROLLED SYNTHETIC FIXTURE');
  await expect(page.getByRole('dialog')).toContainText('公开检索摘要');
  await expect(page.getByRole('dialog')).toContainText('86.0 / 100');
  await expect(page.getByRole('dialog')).toContainText('发布时间');
  await page.screenshot({ path: '.artifacts/screenshots/deepseek-source-metadata.png' });
  await page.keyboard.press('Escape');
  await page.screenshot({ path: '.artifacts/screenshots/slice-3-report.png', fullPage: true });
  await page.reload();
  await page
    .getByRole('button', { name: /Controlled fixture report/ })
    .last()
    .click();
  await expect(page.locator('.persisted-section')).toHaveCount(5);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
});

test('compares two products and keeps global citation labels after refresh', async ({ page }) => {
  const errors: string[] = [];
  const seed = JSON.parse(readFileSync('.artifacts/e2e-report-seed.json', 'utf8'));
  await page.goto('/login');
  await page.getByRole('textbox', { name: '邮箱', exact: true }).fill(seed.email);
  await page.getByLabel('密码', { exact: true }).fill('Browser-test-passphrase-42');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await expect(page).toHaveURL('/');
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text());
  });
  await page.goto(`/reports?selected=${seed.comparison_id}`);
  await expect(page.locator('.selected-report-summary > p')).toContainText(
    'Competitive landscape summary',
  );
  const overviewLink = page
    .locator('.selected-report-outline')
    .getByRole('link', { name: /全篇结论/ });
  await expect(overviewLink).toHaveAttribute(
    'href',
    `/reports/${seed.comparison_id}#report-section-overview`,
  );
  await overviewLink.click();
  await expect(page).toHaveURL(`/reports/${seed.comparison_id}#report-section-overview`);
  const body = page.getByLabel('报告正文', { exact: true });
  const table = body.locator('table').first();
  await expect(table.getByRole('columnheader', { name: 'Alpha', exact: true })).toBeVisible();
  await expect(table.getByRole('columnheader', { name: 'Beta', exact: true })).toBeVisible();
  const narrative = body.locator('p').filter({
    hasText: /^Evidence-based narrative for product_capability:/,
  });
  await expect(narrative).toBeVisible();
  await expect(narrative.getByRole('link')).toHaveCount(1);
  const leading = body.locator(':scope > p').first();
  await expect(leading).toContainText('Competitive landscape summary');
  await expect(leading.getByRole('link')).toHaveCount(0);
  await expect(body.getByRole('heading', { name: '全篇结论', exact: true })).toHaveCount(1);
  await expect(body.getByRole('heading', { name: '关键发现', exact: true })).toHaveCount(1);
  await expect(body.getByRole('heading', { name: '优先建议', exact: true })).toHaveCount(1);
  await expect(body.locator(':scope > ul').first().locator(':scope > li')).toHaveCount(3);
  await expect(body.locator(':scope > ol').first().locator(':scope > li')).toHaveCount(3);
  const overviewHeadings = await body.locator('h2,h3').allTextContents();
  expect(overviewHeadings.slice(0, 4)).toEqual([
    '全篇结论',
    '关键发现',
    '优先建议',
    '产品能力分析',
  ]);
  await expect(body).toContainText('Weekly active seats');
  await expect(body).not.toContainText('本节未检索到相关资料。');
  for (const dimension of ['优势']) {
    const row = body.getByRole('row').filter({
      has: page.getByRole('cell', { name: dimension, exact: true }),
    });
    await expect(row).toHaveCount(1);
    await expect(row.getByRole('cell').nth(1)).toContainText('Alpha supports advanced features');
    await expect(row.getByRole('cell').nth(2)).toContainText('Beta supports advanced features');
  }
  const cost = body
    .getByRole('row')
    .filter({ has: page.getByRole('cell', { name: '可比使用成本', exact: true }) });
  await expect(cost).toHaveCount(1);
  for (const label of ['免费边界', '付费门槛', '典型使用成本', '关键限制'])
    await expect(cost.getByRole('cell').nth(1)).toContainText(label);
  await expect(body).not.toContainText('Pro · USD');
  const details = page.locator('.document-paper > .report-pricing-details');
  await expect(details.locator('table')).toHaveCount(2);
  for (const pricingTable of await details.locator('table').all())
    await expect(pricingTable).toBeHidden();
  await details.locator('summary').click();
  await expect(details.locator('tbody tr')).toHaveCount(4);
  await expect(details).toContainText('Alpha');
  await expect(details).toContainText('Beta');
  await details.locator('summary').click();
  const references = await body
    .getByRole('link', { name: /^\s*\[\d+\]\s*$/ })
    .evaluateAll((links) =>
      links.map((link) => ({ href: link.getAttribute('href'), text: link.textContent!.trim() })),
    );
  expect(references.length).toBeGreaterThan(2);
  const labels = new Map<string | null, string>();
  for (const ref of references) {
    expect(ref.text).toMatch(/^\[\d+\]$/);
    if (labels.has(ref.href)) expect(ref.text).toBe(labels.get(ref.href));
    else labels.set(ref.href, ref.text);
  }
  expect([...labels.values()]).toEqual([...labels.keys()].map((_, index) => `[${index + 1}]`));
  const citation = body.getByRole('link', { name: '[1]', exact: true }).first();
  await expect(citation).toHaveAttribute('href', /^https:\/\/alpha.example\//);
  await page
    .context()
    .route('https://alpha.example/**', (route) =>
      route.fulfill({ contentType: 'text/html', body: '<h1>Synthetic source</h1>' }),
    );
  const opened = page.waitForEvent('popup');
  await citation.click();
  const source = await opened;
  await expect(source).toHaveURL(/^https:\/\/alpha.example\//);
  await source.close();
  await page.reload();
  await expect(body.locator('table').first()).toContainText('Beta');
  await expect(narrative).toBeVisible();
  await page.getByRole('button', { name: '编辑报告', exact: true }).click();
  const editor = page.getByRole('textbox', { name: '报告正文', exact: true });
  await expect(editor).toContainText('Evidence-based narrative for product_capability:');
  await editor.press('Control+End');
  await editor.press('Enter');
  await editor.pressSequentially('Additional decision context.');
  await page.getByRole('button', { name: '保存新版本', exact: true }).click();
  await expect(page.getByRole('button', { name: '编辑报告', exact: true })).toBeVisible();
  await page.reload();
  await expect(narrative).toBeVisible();
  await expect(body).toContainText('Additional decision context.');
  await expect(leading).toContainText('Competitive landscape summary');
  await expect(body).toContainText('Weekly active seats');
  await expect(details).toContainText('完整套餐明细');
  await page.screenshot({
    path: '.artifacts/screenshots/competitor-comparison-desktop.png',
    fullPage: true,
    animations: 'disabled',
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(body.locator('.tableWrapper').first()).toBeVisible();
  await expect
    .poll(() => table.evaluate((element) => element.getBoundingClientRect().width))
    .toBeGreaterThanOrEqual(640);
  expect(
    await body
      .locator('.tableWrapper')
      .first()
      .evaluate((element) => {
        element.scrollLeft = element.scrollWidth;
        return element.scrollLeft > 0 && element.scrollWidth > element.clientWidth;
      }),
  ).toBe(true);
  await page.evaluate(async () => {
    await Promise.all(document.getAnimations().map((animation) => animation.finished));
  });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({
    path: '.artifacts/screenshots/competitor-comparison-mobile.png',
    fullPage: true,
    animations: 'disabled',
  });
  expect(errors).toEqual([]);
});
