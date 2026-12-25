import {expect, test} from '@playwright/test';

const question = (id, count, extra = {}) => ({
  action: 'question', question_id: id, question: '静かな余韻が長く残る方が好き？',
  count, total: count >= 20 ? 30 : 20, ...extra,
});

const guess = (count, canContinue) => ({
  action: 'guess', fetish_id: 3, fetish_name: '合成結果', fetish_desc: '試験専用の結果',
  answered_count: count, can_continue: canContinue, probability: 30, compound: [],
  profile: [], related: [], top_chart: [], reasons: [], works: [],
  provisional: true, provisional_reason: 'low_confidence',
});

async function mockResult(page, count, canContinue) {
  await page.route('**/api/share_link', route => route.fulfill({status: 503, json: {}}));
  await page.route('**/api/gameplay_event', route => route.fulfill({json: {status: 'ok'}}));
  await page.route('**/api/share_event', route => route.fulfill({json: {status: 'ok'}}));
  await page.route('**/api/start', route => route.fulfill({json: question(count - 1, count - 1)}));
  await page.route('**/api/answer', route => route.fulfill({json: guess(count, canContinue)}));
  await page.goto('/');
  await page.getByRole('button', {name: '診断をはじめる'}).click();
  await page.getByRole('button', {name: 'はい', exact: true}).click();
  await expect(page.locator('#result-screen')).toBeVisible();
}

test('wrong result offers an optional overtime and sends only explicit rejection', async ({page}) => {
  let confirmCalls = 0;
  let continueCalls = 0;
  let requestBody = null;
  await page.route('**/api/confirm', route => {
    confirmCalls += 1;
    return route.fulfill({json: {status: 'learned'}});
  });
  await page.route('**/api/continue', async route => {
    continueCalls += 1;
    requestBody = route.request().postDataJSON();
    await route.fulfill({json: question(20, 20, {
      exclude_ids: [3], continued: true, overtime_floor: 20, back_allowed: false,
      wrong_feedback_recorded: true,
    })});
  });
  await mockResult(page, 20, true);
  await page.getByRole('button', {name: '違う', exact: true}).click();
  await expect(page.locator('#overtime-offer')).toBeVisible();
  expect(confirmCalls).toBe(0);
  expect(continueCalls).toBe(0);
  await page.locator('#overtime-continue').click();
  await expect(page.locator('#question-screen')).toBeVisible();
  await expect(page.locator('#question-stage-label')).toHaveText('質問 21');
  await expect(page.locator('#btn-back')).not.toBeVisible();
  expect(confirmCalls).toBe(0);
  expect(continueCalls).toBe(1);
  expect(requestBody).toEqual({reject_current: true, fetish_id: 3, compound_ids: [], answered_count: 20});
  const draft = await page.evaluate(() => JSON.parse(localStorage.getItem('heki_draft')));
  expect(draft.exclude_ids).toEqual([3]);
  expect(draft.continued).toBe(true);
  expect(draft.overtime_floor).toBe(20);
});

test('thirty-question result never offers overtime', async ({page}) => {
  let confirmed = null;
  await page.route('**/api/confirm', route => {
    confirmed = route.request().postDataJSON();
    return route.fulfill({json: {status: 'learned'}});
  });
  await page.route('**/api/finalize_added', route => route.fulfill({json: {status: 'done'}}));
  await mockResult(page, 30, false);
  await page.getByRole('button', {name: '違う', exact: true}).click();
  await expect(page.locator('#overtime-offer')).toBeHidden();
  await expect.poll(() => confirmed?.correct).toBe(false);
});
