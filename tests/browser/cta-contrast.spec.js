import {expect, test} from '@playwright/test';

test.use({serviceWorkers: 'block'});

function relativeLuminance(rgb) {
  const linear = rgb.map(x => {
    const c = x / 255;
    return c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
  });
  return .2126 * linear[0] + .7152 * linear[1] + .0722 * linear[2];
}

test('primary diagnosis button has AA contrast throughout its gradient', async ({page}) => {
  await page.goto('/');
  const colors = await page.locator('#start-screen [data-action="start-game"]').evaluate(el => {
    const style = getComputedStyle(el);
    const parse = color => [...color.matchAll(/rgb\(\s*(\d+),\s*(\d+),\s*(\d+)\s*\)/g)]
      .map(match => match.slice(1, 4).map(Number));
    return {foreground: parse(style.color)[0], stops: parse(style.backgroundImage)};
  });
  expect(colors.foreground).toEqual([255, 255, 255]);
  expect(colors.stops).toHaveLength(2);
  const light = relativeLuminance(colors.foreground);
  for (let step = 0; step <= 20; step++) {
    const mix = step / 20;
    const sample = colors.stops[0].map((value, channel) => value + mix * (colors.stops[1][channel] - value));
    expect((light + .05) / (relativeLuminance(sample) + .05)).toBeGreaterThanOrEqual(4.5);
  }
});
