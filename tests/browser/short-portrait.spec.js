import {expect, test} from '@playwright/test';

test.use({serviceWorkers: 'block', reducedMotion: 'reduce'});

const answersSelector = '#question-screen [data-action="send-answer"]';
const shortQuestion = 'あなたは、物語に意外な展開があると魅力を感じますか？';
const longQuestion = 'あなたは、物語の登場人物が複雑な関係のなかで変化し、互いに理解を深めながら成長する展開に魅力を感じますか？';
const frame = '人物同士の関係が少しずつ変化していく作品を思い浮かべてください。';

async function allAlternativesVisible(page) {
  const layout = await page.locator(answersSelector).evaluateAll(buttons => {
    return {
      answers: buttons.map(b => {
        const rect = b.getBoundingClientRect();
        return {height: rect.height, width: rect.width, visible: rect.top >= 0 && rect.bottom <= innerHeight + 1};
      }),
      overflow: document.documentElement.scrollWidth - innerWidth,
    };
  });
  expect(layout.answers).toHaveLength(5);
  expect(layout.answers.every(b => b.height >= 47.9 && b.width >= 44 && b.visible)).toBe(true);
  expect(layout.overflow).toBeLessThanOrEqual(1);
}

for (const viewport of [{width: 320, height: 568}, {width: 360, height: 640}]) {
  test('short portrait keeps affirmative and negative answers visible and keyboard order unchanged at ' + viewport.width, async ({page}) => {
    await page.setViewportSize(viewport);
    const sent = [];
    await page.route('**/api/start', route => route.fulfill({json: {
      action: 'question', question_id: 1, count: 0, total: 20, question: shortQuestion,
    }}));
    await page.route('**/api/answer', route => {
      sent.push(route.request().postDataJSON().answer);
      return route.fulfill({json: sent.length === 1 ? {
        action: 'question', question_id: 2, count: 1, total: 20, question: longQuestion, answer_frame: frame,
      } : {
        action: 'question', question_id: 3, count: 2, total: 20, question: '次の確認用の質問',
      }});
    });
    await page.goto('/');
    await page.locator('#start-screen [data-action="start-game"]').click();
    await expect(page.locator('#question-text')).toHaveText(shortQuestion);
    await allAlternativesVisible(page);
    const avatar = await page.locator('#genie').boundingBox();
    expect(avatar.height).toBeGreaterThanOrEqual(100);
    await page.locator(answersSelector + '[data-answer="1"]').click();
    await expect(page.locator('#question-text')).toHaveText(longQuestion);
    await expect(page.locator('#question-context')).toContainText(frame);
    await allAlternativesVisible(page);
    await expect(page.locator('#question-text')).toBeFocused();
    for (const answer of ['1', '0.5', '0', '-0.5', '-1']) {
      await page.keyboard.press('Tab');
      await expect(page.locator(answersSelector + '[data-answer="' + answer + '"]')).toBeFocused();
    }
    await page.keyboard.press('Enter');
    await expect(page.locator('#question-text')).toHaveText('次の確認用の質問');
    expect(sent).toEqual([1, -1]);
  });
}

test('normal portrait keeps the full-size host', async ({page}) => {
  await page.setViewportSize({width: 375, height: 812});
  await page.route('**/api/start', route => route.fulfill({json: {
    action: 'question', question_id: 1, count: 0, total: 20, question: shortQuestion,
  }}));
  await page.goto('/');
  await page.locator('#start-screen [data-action="start-game"]').click();
  await expect(page.locator('#question-text')).toHaveText(shortQuestion);
  const avatar = await page.locator('#genie').boundingBox();
  expect(avatar.height).toBeGreaterThanOrEqual(180);
  await allAlternativesVisible(page);
});
