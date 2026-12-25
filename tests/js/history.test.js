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
    });
    document.body.innerHTML = "<button id=history-btn class=hidden aria-expanded=false></button><span id=history-badge class=hidden></span><div id=history-panel class=hidden></div>";
    window.escapeHtml = value => String(value);
    window.startGame = vi.fn();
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

});
