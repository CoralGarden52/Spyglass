// Opt-in browser verification of a real report in check_research's disposable database.
import { chromium, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';

const [email, reportId] = process.argv.slice(2);
if (!email || !reportId) throw new Error('Expected isolated account and live report ID');
const output = '.artifacts/writing-style';
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1586, height: 992 } });
  const errors = [];
  await page.goto('http://127.0.0.1:5177/login');
  await page.getByRole('textbox', { name: '邮箱', exact: true }).fill(email);
  await page.getByLabel('密码', { exact: true }).fill('Live-check-only-passphrase-42');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await expect(page).toHaveURL('http://127.0.0.1:5177/');
  // The unauthenticated login bootstrap returns 401 by design; observe the report phase.
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text());
  });
  await page.goto(`http://127.0.0.1:5177/reports/${reportId}`);
  const body = page.getByLabel('报告正文', { exact: true });
  await expect(body).toBeVisible();
  await expect(body).toContainText('产品能力分析');
  await expect(body).toContainText('定价策略分析');
  await expect(body).toContainText('SWOT');
  await expect(body).not.toContainText('研究限制与说明');
  await expect(page.locator('.report-caveats')).toHaveCount(0);
  const productTable = body.locator('table').first();
  await expect(productTable.getByRole('columnheader', { name: 'Trae', exact: true })).toBeVisible();
  await expect(
    productTable.getByRole('columnheader', { name: 'Cursor', exact: true }),
  ).toBeVisible();
  const citations = await body
    .locator('a[href^="#evidence-"]')
    .evaluateAll((links) =>
      links.map((link) => ({ href: link.getAttribute('href'), label: link.textContent.trim() })),
    );
  const referenceLabels = new Map();
  for (const ref of citations) {
    expect(ref.label).toMatch(/^\[\d+\]$/);
    if (referenceLabels.has(ref.href)) expect(ref.label).toBe(referenceLabels.get(ref.href));
    else referenceLabels.set(ref.href, ref.label);
  }
  expect([...referenceLabels.values()]).toEqual(
    [...referenceLabels.keys()].map((_, index) => `[${index + 1}]`),
  );
  const text = await body.innerText();
  const link = body.locator('a[href^="#evidence-"]').first();
  await link.click();
  await expect(page.getByRole('dialog', { name: '证据来源' })).toBeVisible();
  await page.screenshot({ path: `${output}/source.png` });
  await page.keyboard.press('Escape');
  await page.screenshot({ path: `${output}/desktop.png`, fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(body.locator('.tableWrapper').first()).toBeVisible();
  await expect
    .poll(() => productTable.evaluate((element) => element.getBoundingClientRect().width))
    .toBeGreaterThanOrEqual(640);
  await page.evaluate(async () => {
    await Promise.all(document.getAnimations().map((animation) => animation.finished));
  });
  await page.screenshot({ path: `${output}/mobile.png`, fullPage: true });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(errors).toEqual([]);
  await writeFile(`${output}/rendered-report.txt`, text, 'utf8');
  await writeFile(
    `${output}/browser-check.json`,
    JSON.stringify(
      {
        url: page.url(),
        title: await page.title(),
        console_errors: errors,
        desktop: '1586x992',
        mobile: '390x844',
        evidence_dialog: 'passed',
        comparison_table: 'Trae / Cursor',
        global_references: referenceLabels.size,
        body_characters: text.length,
        browser: 'Playwright; Browser plugin not available',
      },
      null,
      2,
    ),
  );
  console.log('Live report browser validation passed; evidence opened, desktop/mobile captured.');
} finally {
  await browser.close();
}
