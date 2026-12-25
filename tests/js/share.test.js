import {readFileSync} from 'node:fs';
import {dirname, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {beforeEach, describe, expect, it, vi} from 'vitest';

const testDir = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(resolve(testDir, '../../static/share.js'), 'utf8');

describe('HekiShare', () => {
  let writeText;
  beforeEach(() => {
    writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'share', {value: undefined, configurable: true});
    Object.defineProperty(navigator, 'clipboard', {value: {writeText}, configurable: true});
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ok: false}));
    document.body.innerHTML = "<div id=modal-share-fallback class=hidden><textarea id=share-fallback-text></textarea></div>";
    window.open = vi.fn();
    window.showToast = vi.fn();
    window.trackGameplayEvent = vi.fn();
    window._guessData = {probability: 82, fetish_desc: '説明'};
    window.eval(source);
    window.HekiShare.setDiagnosedName('NTR');
  });
  it('offers explicit fallback choices when native sharing fails', async () => {
    Object.defineProperty(navigator, 'share', {
      value: vi.fn().mockRejectedValue(new Error('share failed')),
      configurable: true,
    });
    window.HekiShare.shareResult();
    await Promise.resolve();
    await Promise.resolve();
    expect(document.getElementById("modal-share-fallback").classList.contains("hidden")).toBe(false);
    expect(writeText).not.toHaveBeenCalled();
    window.HekiShare.copyFallbackText();
    await Promise.resolve();
    expect(writeText).toHaveBeenCalledOnce();
  });

  it('opens fallback choices without opening X when native sharing is unavailable', async () => {
    window.HekiShare.shareResult();
    await Promise.resolve();
    expect(document.getElementById("modal-share-fallback").classList.contains("hidden")).toBe(false);
    expect(writeText).not.toHaveBeenCalled();
    expect(window.open).not.toHaveBeenCalled();
  });

  it('opens X only through the dedicated X action', () => {
    window.HekiShare.openXShare();
    expect(window.open).toHaveBeenCalledOnce();
    expect(window.open.mock.calls[0][0]).toContain('twitter.com/intent/tweet');
  });

  it('does not count a normal noopener null handle as a failed X share or reopen the dialog', () => {
    window.open.mockReturnValue(null);
    window.openModal = vi.fn();
    window.HekiShare.openXShare();
    expect(window.openModal).not.toHaveBeenCalled();
    const event = fetch.mock.calls
      .filter(([url]) => url === '/api/share_event')
      .map(([, options]) => JSON.parse(options.body))
      .find(row => row.event_name === 'x_share_click');
    expect(event.success).toBeNull();
    delete window.openModal;
  });

  it('preserves a numeric zero score in the fallback payload', () => {
    window._guessData = {probability: 0, fetish_desc: ''};
    const payload = window.HekiShare.sharePayloadImmediate();
    expect(new URL(payload.url).searchParams.get('p')).toBe('0');
    expect(payload.text).toContain('0 / 100');
  });

  it('labels the shared value as a candidate score rather than a percentage', () => {
    const text = window.HekiShare.buildShareText('結果', 82);
    expect(text).toContain('候補スコア 82 / 100');
    expect(text).toContain('正解の確率ではありません');
    expect(text).not.toContain('82%');
  });

  it('records a versioned gameplay work click without player identity', () => {
    document.body.innerHTML = '<a href="https://example.com" data-work-title="作品" data-work-id="work_1" data-edition-id="ed_1">作品</a>';
    document.querySelector('a').dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true}));

    expect(window.trackGameplayEvent).toHaveBeenCalledWith('work_click', {
      source: 'works',
      outcome: 'success',
      work_id: 'work_1',
      edition_id: 'ed_1',
    });
  });
});
