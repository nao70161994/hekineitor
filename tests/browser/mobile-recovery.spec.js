import {expect, test} from '@playwright/test';

test.use({serviceWorkers: 'block', viewport: {width: 360, height: 640}});

function question(id, count) {
  return {action: 'question', question_id: id, count, total: 20, question: '確認用の質問 ' + id};
}

for (const resume of [true, false]) {
  test('lost answer then ' + (resume ? 'resume' : 'restart') + ' keeps the next question answerable', async ({page}) => {
    const sent = [];
    let starts = 0;
    await page.route('**/api/start', route => route.fulfill({json: question(++starts === 1 ? 1 : 8, 0)}));
    await page.route('**/api/resume', route => route.fulfill({json: question(7, 1)}));
    await page.route('**/api/answer', async route => {
      sent.push(route.request().postDataJSON());
      if (sent.at(-1).question_id === 2) return route.abort('failed');
      return route.fulfill({json: question(sent.at(-1).question_id + 1, 1)});
    });
    await page.goto('/');
    await page.getByRole('button', {name: '診断をはじめる'}).click();
    const answer = page.getByRole('button', {name: 'はい', exact: true});
    await answer.click();
    await expect(page.locator('#question-text')).toHaveText('確認用の質問 2');
    await answer.click();
    await expect(page.locator('#answer-reconcile')).toBeVisible();
    expect(sent[1].answer_request_id).toBe(sent[2].answer_request_id);
    await page.getByRole('button', {name: '中断', exact: true}).click();
    await page.getByRole('button', {name: resume ? '保存してタイトルへ' : '破棄してタイトルへ'}).click();
    await page.getByRole('button', {name: resume ? '続きから遊ぶ' : '診断をはじめる'}).click();
    const id = resume ? 7 : 8;
    await expect(page.locator('#question-text')).toHaveText('確認用の質問 ' + id);
    await expect(answer).toBeEnabled({timeout: 2000});
    await answer.click();
    await expect(page.locator('#question-text')).toHaveText('確認用の質問 ' + (id + 1));
    expect(sent.at(-1).answer_request_id).not.toBe(sent[1].answer_request_id);
    expect(sent.map(x => x.question_id)).toEqual([1, 2, 2, id]);
  });
}

test('expired mobile session offers the last confirmed answer without a page reload', async ({page}) => {
  let count = 0;
  await page.route('**/api/start', route => route.fulfill({json: question(1, 0)}));
  await page.route('**/api/resume', route => {
    expect(route.request().postDataJSON().pairs).toEqual([{q_id: 1, answer: 1}]);
    return route.fulfill({json: question(2, 1)});
  });
  await page.route('**/api/answer', route => {
    count++;
    return count === 2
      ? route.fulfill({status: 440, json: {error: 'session_expired'}})
      : route.fulfill({json: question(count + 1, count)});
  });
  await page.goto('/');
  await page.getByRole('button', {name: '診断をはじめる'}).click();
  const yes = page.getByRole('button', {name: 'はい', exact: true});
  await yes.click();
  await expect(page.locator('#question-text')).toHaveText('確認用の質問 2');
  await yes.click();
  await expect(page.locator('#start-screen')).toBeVisible();
  await expect(page.getByRole('button', {name: '続きから遊ぶ'})).toBeVisible({timeout: 2000});
  await expect(page.locator('#resume-count')).toHaveText('1');
  await page.getByRole('button', {name: '続きから遊ぶ'}).click();
  await expect(page.locator('#question-text')).toBeVisible();
  await yes.click();
  await expect.poll(() => count).toBe(3);
});
