import { expect, test, type Page } from '@playwright/test';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

async function register(page: Page, baseURL: string) {
  const response = await page.request.post('/api/v1/auth/register', {
    headers: { Origin: new URL(baseURL).origin },
    data: {
      email: `resume-${crypto.randomUUID()}@example.com`,
      password: 'Browser-test-passphrase-42',
      display_name: '隔离续跑验收',
    },
  });
  expect(response.status()).toBe(201);
}

for (const surface of ['session', 'detail'] as const) {
  test(`${surface}: persisted checkpoint resumes the same Run without recollecting evidence`, async ({
    page,
    baseURL,
  }) => {
    test.setTimeout(60_000);
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('console', (message) => {
      if (message.type() === 'error') errors.push(message.text());
    });
    await page.setViewportSize({ width: 1586, height: 992 });
    await register(page, baseURL!);
    await page.goto('/');
    await page
      .getByRole('textbox', { name: '研究目标', exact: true })
      .fill(`Controlled fixture resume ${crypto.randomUUID()}: compare Alpha`);
    await page.getByRole('button', { name: '开始分析', exact: true }).click();
    const created = page.waitForResponse(
      (response) =>
        response.request().method() === 'POST' && /\/threads\/[^/]+\/runs$/.test(response.url()),
    );
    await page.getByRole('button', { name: '确认并开始分析', exact: true }).click();
    const run = (await (await created).json()).data;
    await expect(page.locator('.run-status')).toContainText('需复核', { timeout: 30_000 });
    const readEvents = async () => {
      const response = await page.request.get(`/api/v1/runs/${run.id}/events/history`);
      expect(response.status()).toBe(200);
      return (await response.json()).data as {
        type: string;
        payload: { node?: string; status?: string };
      }[];
    };
    const before = await readEvents();
    if (surface === 'detail') await page.goto(`/runs/${run.id}`);
    else await page.reload();
    const button = page.getByRole('button', { name: '断点续跑', exact: true });
    await expect(button).toBeVisible();
    await page.screenshot({
      path: join(tmpdir(), `spyglass-resume-${surface}-before.png`),
      animations: 'disabled',
    });
    const resumed = page.waitForResponse(
      (response) =>
        response.request().method() === 'POST' && response.url().endsWith(`/runs/${run.id}/resume`),
    );
    await button.click();
    const response = await resumed;
    expect(response.status()).toBe(200);
    expect((await response.json()).data.id).toBe(run.id);
    const status = page.locator(
      surface === 'session' ? '.run-status' : '.trace-overview .center-status',
    );
    await expect(status).toContainText('已完成', { timeout: 30_000 });
    await expect(button).toHaveCount(0);
    const after = await readEvents();
    expect(after.filter((event) => event.type === 'run.resumed')).toHaveLength(1);
    for (const node of [
      'planner',
      'collector',
      'normalizer',
      'product',
      'pricing',
      'sentiment',
      'synthesis',
    ]) {
      const starts = (events: typeof before) =>
        events.filter((event) => event.type === 'agent.started' && event.payload.node === node)
          .length;
      expect(starts(after), node).toBe(starts(before));
    }
    await page.reload();
    await expect(status).toContainText('已完成');
    await expect(page).toHaveTitle(/Spyglass/i);
    if (surface === 'session') {
      await expect(page.locator('.message-assistant')).toHaveCount(1);
      await expect(page.locator('.session-report .persisted-section')).toHaveCount(4);
    } else await expect(page.locator('.trace-overview')).toContainText(run.id);
    await page.screenshot({
      path: join(tmpdir(), `spyglass-resume-${surface}-after.png`),
      animations: 'disabled',
    });
    await page.setViewportSize({ width: 390, height: 844 });
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true);
    await page.screenshot({
      path: join(tmpdir(), `spyglass-resume-${surface}-mobile.png`),
      animations: 'disabled',
    });
    expect(errors).toEqual([]);
  });
}
