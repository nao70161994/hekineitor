import {expect, test} from '@playwright/test';

test.use({serviceWorkers: 'block'});

test('public share page keeps long labels and actions within a narrow viewport', async ({page}) => {
  await page.goto('/r?' + new URLSearchParams({f: '眼鏡', p: '83'}));
  const name = page.getByRole('heading', {level: 1, name: '眼鏡'});
  await expect(name).toBeVisible();

  // Stress the same heading/preview style with a synthetic archived label,
  // without persisting any user result.
  const longName = 'LongSyntheticResult'.repeat(9);
  await name.evaluate((node, value) => { node.textContent = value; }, longName);
  await page.locator('.share-box').evaluate((node, value) => { node.textContent = value; }, longName);
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({width, height: 812});
    const layout = await page.evaluate(() => ({
      document: document.documentElement.scrollWidth - innerWidth,
      heading: document.querySelector('.name').scrollWidth - document.querySelector('.name').clientWidth,
      preview: document.querySelector('.share-box').scrollWidth - document.querySelector('.share-box').clientWidth,
    }));
    expect(layout.document).toBeLessThanOrEqual(1);
    expect(layout.heading).toBeLessThanOrEqual(1);
    expect(layout.preview).toBeLessThanOrEqual(1);
    await expect(page.getByRole('link', {name: 'この結果をXで紹介する'})).toBeVisible();
    await expect(page.getByRole('link', {name: 'あなたも魔人に当てさせる'})).toBeVisible();
  }
});
