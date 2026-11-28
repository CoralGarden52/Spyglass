import { expect, test } from '@playwright/test';

test('refresh shows navigation immediately while keeping private content behind authentication', async ({
  page,
  baseURL,
}) => {
  const registration = await page.request.post('/api/v1/auth/register', {
    headers: { Origin: new URL(baseURL!).origin },
    data: {
      email: `refresh-${crypto.randomUUID()}@example.com`,
      password: 'Browser-test-passphrase-42',
      display_name: '刷新测试员',
    },
  });
  expect(registration.status()).toBe(201);
  await page.goto('/research');
  await expect(page.getByRole('heading', { name: '尚未创建调研项目' })).toBeVisible();

  let releaseIdentity!: () => void;
  const identityGate = new Promise<void>((resolve) => (releaseIdentity = resolve));
  let releaseProjects!: () => void;
  const projectsGate = new Promise<void>((resolve) => (releaseProjects = resolve));
  let requestedProjects = false;
  await page.route('**/api/v1/users/me', async (route) => {
    await identityGate;
    await route.continue();
  });
  await page.route('**/api/v1/research?*', async (route) => {
    requestedProjects = true;
    await projectsGate;
    await route.continue();
  });
  try {
    await page.reload();
    await expect(page.getByRole('navigation', { name: '主导航' })).toBeVisible();
    await expect(page.locator('.topbar')).toContainText('我的调研');
    await expect(page.locator('.content-placeholder')).toBeVisible();
    await expect(page.getByText('刷新测试员', { exact: true })).toHaveCount(0);
    expect(requestedProjects).toBe(false);
    await expect(page.locator('body')).not.toContainText(/正在(?:加载|读取|恢复)/);

    releaseIdentity();
    await expect(page.getByRole('heading', { name: '我的调研', exact: true })).toBeVisible();
    await expect.poll(() => requestedProjects).toBe(true);
    await expect(page.locator('.content-placeholder')).toBeVisible();
    await expect(page.locator('body')).not.toContainText(/正在(?:加载|读取|恢复)/);
    releaseProjects();
    await expect(page.getByRole('heading', { name: '尚未创建调研项目' })).toBeVisible();
    await expect(page.locator('.content-placeholder')).toHaveCount(0);
  } finally {
    releaseIdentity();
    releaseProjects();
  }

  await page.context().clearCookies();
  await page.reload();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByText('刷新测试员', { exact: true })).toHaveCount(0);
});
