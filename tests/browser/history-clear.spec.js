import {expect, test} from '@playwright/test';

test('keyboard activation confirms local history deletion without removing the draft', async ({page}) => {
  await page.addInitScript(() => {
    const ts = Date.now();
    localStorage.setItem('heki_history', JSON.stringify([{fetish_id: 1, name: '確認用の結果', prob: 70, date: '2026/12/25'}]));
    localStorage.setItem('heki_draft', JSON.stringify({pairs: [{q_id: 1, answer: 1}], exclude_ids: [], ts, expires_at: ts + 3600000}));
  });
  await page.goto('/');
  await page.locator('#history-btn').click();
  const remove = page.getByRole('button', {name: '診断履歴を削除'});
  await expect(remove).toBeVisible();
  await remove.focus();
  page.once('dialog', dialog => dialog.dismiss());
  await page.keyboard.press('Enter');
  await expect(remove).toBeVisible();
  expect(await page.evaluate(() => localStorage.getItem('heki_history'))).toContain('確認用の結果');
  page.once('dialog', dialog => dialog.accept());
  await page.keyboard.press('Enter');
  await expect(page.locator('#history-btn')).toBeHidden();
  await expect(page.locator('#history-panel')).toBeEmpty();
  await expect(page.getByRole('button', {name: '続きから遊ぶ'})).toBeVisible();
  await expect(page.getByRole('button', {name: '最初から始める'})).toBeFocused();
  const storage = await page.evaluate(() => ({history: localStorage.getItem('heki_history'), draft: JSON.parse(localStorage.getItem('heki_draft'))}));
  expect(storage.history).toBeNull();
  expect(storage.draft.pairs).toEqual([{q_id: 1, answer: 1}]);
});
