import {expect, test} from '@playwright/test';

test.use({serviceWorkers: 'block'});

for (const viewport of [{width: 390, height: 844}, {width: 320, height: 568}]) {
  test('long diagnosis history entries keep their full-width names and tap targets at ' + viewport.width, async ({page}) => {
    await page.setViewportSize(viewport);
    await page.addInitScript(() => {
      localStorage.setItem('heki_history', JSON.stringify([{
        name: '確認用の複合診断結果 × 複合要素の結果',
        fetish_id: 123, compound_ids: [124], prob: 72, date: '2026/12/25',
      }]));
    });
    await page.goto('/');
    await page.locator('#history-btn').click();
    const row = page.locator('#history-panel .history-item').first();
    const layout = await row.evaluate(el => {
      const box = el.getBoundingClientRect();
      const name = el.querySelector('strong').getBoundingClientRect();
      const metadata = el.querySelector('.h-meta').getBoundingClientRect();
      const buttons = [...el.querySelectorAll('button')].map(btn => {
        const r = btn.getBoundingClientRect();
        return {left: r.left, right: r.right, top: r.top, bottom: r.bottom, h: r.height, w: r.width};
      });
      const overflow = document.documentElement.scrollWidth - innerWidth;
      return {width: box.width, nameW: name.width, nameH: name.height, metadataW: metadata.width, buttons, overflow};
    });
    expect(layout.nameW).toBeGreaterThanOrEqual(layout.width - 1);
    expect(layout.metadataW).toBeGreaterThanOrEqual(layout.width - 1);
    expect(layout.nameH).toBeLessThan(90);
    expect(layout.buttons.every(b => b.h >= 44 && b.w >= 44)).toBe(true);
    expect(layout.buttons[1].left - layout.buttons[0].right).toBeGreaterThanOrEqual(6);
    expect(Math.abs(layout.buttons[1].top - layout.buttons[0].top)).toBeLessThanOrEqual(1);
    expect(layout.overflow).toBeLessThanOrEqual(1);
    await row.getByRole('button', {name: '結果を見る'}).click();
    await expect(page.locator('#result-name')).toHaveText('確認用の複合診断結果 × 複合要素の結果');
  });
}
