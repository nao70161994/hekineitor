import {readFileSync} from 'node:fs';
import {dirname, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {beforeEach, describe, expect, it, vi} from 'vitest';

const testDir = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(resolve(testDir, '../../static/history.js'), 'utf8');

describe('HekiHistory', () => {
  let storage;
  beforeEach(() => {
    storage = new Map();
    vi.stubGlobal('localStorage', {
      getItem: key => storage.get(key) ?? null,
      setItem: (key, value) => storage.set(key, String(value)),
      removeItem: vi.fn(key => storage.delete(key)),
    });
    document.body.innerHTML = "<section id=start-screen><button data-action=start-game>開始</button></section><button id=history-btn class=hidden aria-expanded=false></button><span id=history-badge class=hidden></span><div id=history-panel class=hidden></div>";
    window.escapeHtml = value => String(value);
    window.startGame = vi.fn();
    window.showToast = vi.fn();
    window.confirm = vi.fn();
    window.showGuess = vi.fn();
    window._trackShareEvent = vi.fn();
    window.trackGameplayEvent = vi.fn();
    window.HekiPwa = {markGameCompleted: vi.fn()};
    window._excludedIds = [];
    window.gameState = {fetching: false};
    window.HekiState = {setExcludedIds: vi.fn(ids => { window._excludedIds = ids; })};
    window.eval(source);
    window.HekiHistory.updateHistoryBadge();
    expect(document.getElementById("history-btn").classList.contains("hidden")).toBe(true);
  });
  it('reopens a stored result without adding a duplicate history item', () => {
    const result = {fetish_id: 3, fetish_name: '主結果', fetish_desc: '説明', probability: 70, compound: [], works: []};
    window.HekiHistory.saveHistory('主結果', 70, 3, [], result);
    window.HekiHistory.viewHistory(0);
    expect(window.showGuess).toHaveBeenCalledWith(expect.objectContaining({fetish_id: 3, _historyReplay: true}));
    expect(window.trackGameplayEvent).toHaveBeenCalledWith('history_reopened', expect.any(Object));
  });

  it('labels saved candidate scores as scores out of 100', () => {
    window.HekiHistory.saveHistory('主結果', 70, 3);
    window.HekiHistory.toggleHistory();
    expect(document.querySelector('#history-panel .h-meta').textContent).toContain('スコア 70 / 100');
  });

  it('stores and excludes result ID zero instead of treating it as missing', () => {
    window.HekiHistory.saveHistory('NTR', 80, 0);
    const saved = JSON.parse(storage.get('heki_history'));
    expect(saved[0].fetish_id).toBe(0);

    window.HekiHistory.retryExcluding(0);
    expect(window.startGame).toHaveBeenCalledWith([0]);
  });

  it('stores a compound display name and excludes every result in the combination', () => {
    window.HekiHistory.saveHistory('主結果 × 複合結果', 70, 3, [4, 5]);
    const saved = JSON.parse(storage.get('heki_history'));
    expect(saved[0]).toMatchObject({name: '主結果 × 複合結果', fetish_id: 3, compound_ids: [4, 5]});

    window.HekiHistory.retryExcluding(0);
    expect(window.startGame).toHaveBeenCalledWith([3, 4, 5]);
  });
  it('refreshes the open list after a new saved diagnosis to keep labels and row actions aligned', () => {
    window.HekiHistory.saveHistory('最初の結果', 70, 3);
    window.HekiHistory.toggleHistory();
    expect(document.querySelector('.history-item strong').textContent).toBe('最初の結果');
    window.HekiHistory.saveHistory('新しい結果', 81, 4);
    expect(document.querySelector('.history-item strong').textContent).toBe('新しい結果');
    window.HekiHistory.viewHistory(0);
    expect(window.showGuess).toHaveBeenCalledWith(expect.objectContaining({fetish_id: 4, fetish_name: '新しい結果'}));
  });

  it('opens the row displayed even when another tab prepends a result', () => {
    window.HekiHistory.saveHistory('表示済み', 70, 3);
    window.HekiHistory.toggleHistory();
    const saved = JSON.parse(storage.get('heki_history'));
    storage.set('heki_history', JSON.stringify([{name: '別の結果', prob: 88, fetish_id: 9}, ...saved]));
    window.HekiHistory.viewHistory(0);
    expect(window.showGuess).toHaveBeenCalledWith(expect.objectContaining({fetish_id: 3, fetish_name: '表示済み'}));
  });
  it('excludes the displayed result and leaves the history toggle collapsed after retry', () => {
    window.HekiHistory.saveHistory('表示済み', 70, 3, [4]);
    window.HekiHistory.toggleHistory();
    const saved = JSON.parse(storage.get('heki_history'));
    storage.set('heki_history', JSON.stringify([{name: '別の結果', prob: 88, fetish_id: 9}, ...saved]));
    window.HekiHistory.retryExcluding(0);
    expect(window.startGame).toHaveBeenCalledWith([3, 4]);
    expect(document.getElementById('history-btn').getAttribute('aria-expanded')).toBe('false');
    expect(document.getElementById('history-panel').classList.contains('hidden')).toBe(true);
  });

  it('provides a confirmed history-only deletion from the title and removes the displayed contents', () => {
    window.HekiHistory.saveHistory('テスト結果', 70, 3);
    storage.set('heki_draft', 'keep draft');
    window.HekiHistory.toggleHistory();
    expect(document.querySelector('[data-action="clear-history"]').textContent).toBe('診断履歴を削除');
    window.confirm.mockReturnValue(false);
    window.HekiHistory.clearHistory();
    expect(storage.has('heki_history')).toBe(true);
    window.confirm.mockReturnValue(true);
    window.HekiHistory.clearHistory();
    expect(storage.has('heki_history')).toBe(false);
    expect(storage.get('heki_draft')).toBe('keep draft');
    expect(document.getElementById('history-panel').textContent).toBe('');
    expect(document.getElementById('history-btn').classList.contains('hidden')).toBe(true);
    expect(document.activeElement).toBe(document.querySelector('[data-action="start-game"]'));
    expect(window.trackGameplayEvent).not.toHaveBeenCalled();
  });

  it('keeps the history visible and reports failure when local storage refuses deletion', () => {
    window.HekiHistory.saveHistory('確認用', 70, 3);
    window.HekiHistory.toggleHistory();
    window.confirm.mockReturnValue(true);
    localStorage.removeItem.mockImplementation(() => { throw new Error('denied'); });
    window.HekiHistory.clearHistory();
    expect(storage.has('heki_history')).toBe(true);
    expect(document.querySelector('.history-item').textContent).toContain('確認用');
    expect(document.getElementById('history-panel').classList.contains('hidden')).toBe(false);
    expect(window.showToast).toHaveBeenCalledWith(expect.stringContaining('削除できませんでした'), expect.any(String));
  });

  it('removes the stale history panel when another tab deletes the history', () => {
    window.HekiHistory.saveHistory('確認用', 70, 3);
    window.HekiHistory.toggleHistory();
    storage.delete('heki_history');
    window.HekiHistory.onStorage({key: 'heki_history'});
    expect(document.getElementById('history-panel').textContent).toBe('');
    expect(document.getElementById('history-btn').classList.contains('hidden')).toBe(true);
    window.HekiHistory.viewHistory(0);
    expect(window.showGuess).not.toHaveBeenCalled();
  });

});
