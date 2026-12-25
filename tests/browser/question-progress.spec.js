import {expect, test} from '@playwright/test';

const question = (id, count, total) => ({
  action: 'question', question_id: id, question: '静かな余韻が長く残る方が好き？', count, total,
});
const result = {
  action: 'guess', fetish_id: 3, fetish_name: '合成結果',
  fetish_desc: '回帰テスト専用の結果です', probability: 72, compound: [],
  profile: [], related: [], top_chart: [], reasons: [], works: [],
};

test.beforeEach(async ({page}) => {
  await page.route('**/api/share_link', route => route.fulfill({status: 503, json: {}}));
  await page.route('**/api/gameplay_event', route => route.fulfill({json: {status: 'ok'}}));
  await page.route('**/api/share_event', route => route.fulfill({json: {status: 'ok'}}));
});

for (const {count, extend} of [{count: 19, extend: true}, {count: 11, extend: false}]) {
  test(`fixed progress and result completion (starting at ${count + 1})`, async ({page}) => {
    await page.route('**/api/start', route => route.fulfill({json: question(count, count, 20)}));
    let first = true;
    await page.route('**/api/answer', route => {
      const next = first && extend ? question(20, 20, 30) : result;
      first = false;
      return route.fulfill({json: next});
    });
    await page.goto('/');
    await page.getByRole('button', {name: '診断をはじめる'}).click();
    const progress = page.locator('#question-progress');
    const fill = page.locator('#question-progress-fill');
    await expect(progress).toHaveAttribute('aria-valuemin', '0');
    await expect(progress).toHaveAttribute('aria-valuemax', '30');
    await expect(progress).toHaveAttribute('aria-valuenow', String(count));
    expect(await fill.evaluate(el => el.style.width)).toBe(`${Math.round(count / 30 * 100)}%`);

    await page.getByRole('button', {name: 'はい', exact: true}).click();
    if (extend) {
      await expect(page.locator('#question-stage-label')).toHaveText('質問 21');
      await expect(progress).toHaveAttribute('aria-valuemax', '30');
      await expect(progress).toHaveAttribute('aria-valuenow', '20');
      expect(await fill.evaluate(el => el.style.width)).toBe('67%');
      await page.getByRole('button', {name: 'はい', exact: true}).click();
    }
    await expect(page.locator('#result-screen')).toBeVisible();
    await expect(page.locator('#result-name')).toHaveText('合成結果');
    await expect(progress).toHaveAttribute('aria-valuetext', '診断完了');
    expect(await fill.evaluate(el => el.style.width)).toBe('100%');
  });
}
