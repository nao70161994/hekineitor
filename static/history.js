window.HekiHistory = (() => {
  const HISTORY_KEY = 'heki_history';
  let displayedHistory = null;

  function load() {
    try {
      return JSON.parse(localStorage.getItem(HISTORY_KEY) || '[]');
    } catch {
      return [];
    }
  }

  function save(items) {
    try {
      localStorage.setItem(HISTORY_KEY, JSON.stringify(items));
    } catch {
      // History is optional; never block result rendering on storage failures.
    }
  }

  function resultSnapshot(data) {
    if (!data || typeof data !== 'object') return null;
    try {
      const snapshot = JSON.parse(JSON.stringify(data));
      delete snapshot._historyReplay;
      return snapshot;
    } catch {
      return null;
    }
  }

  function saveHistory(name, probability, fetishId, compoundIds = [], resultData = window._guessData) {
    const history = load();
    history.unshift({
      name,
      prob: probability,
      date: new Date().toLocaleDateString('ja-JP'),
      fetish_id: fetishId ?? null,
      compound_ids: Array.isArray(compoundIds) ? compoundIds.filter(id => id != null) : [],
      result: resultSnapshot(resultData),
    });
    if (history.length > 20) history.pop();
    save(history);
    updateHistoryBadge();
  }

  function updateHistoryBadge() {
    const history = load();
    const badge = document.getElementById("history-badge");
    const button = document.getElementById("history-btn");
    if (!badge || !button) return;
    const hasHistory = history.length > 0;
    button.classList.toggle("hidden", !hasHistory);
    badge.classList.toggle("hidden", !hasHistory);
    badge.textContent = hasHistory ? history.length : "";
    if (hasHistory) window.HekiPwa?.markGameCompleted?.();
    const panel = document.getElementById('history-panel');
    if (!hasHistory) {
      closeHistory();
      panel?.replaceChildren();
    } else if (panel && !panel.classList.contains('hidden')) renderHistory(history);
  }

  function closeHistory() {
    displayedHistory = null;
    document.getElementById('history-panel')?.classList.add('hidden');
    document.getElementById('history-btn')?.setAttribute('aria-expanded', 'false');
  }

  function toggleHistory() {
    const panel = document.getElementById('history-panel');
    if (!panel) return;
    if (!panel.classList.contains('hidden')) {
      closeHistory();
      return;
    }
    renderHistory(load());
  }

  function renderHistory(history) {
    const panel = document.getElementById('history-panel');
    if (!panel) return;
    // Row actions refer to the rendered snapshot, not indices in storage that may
    // have shifted if another tab has saved a result.
    displayedHistory = history;
    if (!history.length) {
      panel.innerHTML = '<p style="color:#666;font-size:0.8rem;text-align:center;">まだ診断履歴がありません</p>';
    } else {
      panel.innerHTML = history.map((entry, index) => `
        <div class="history-item">
          <strong>${escapeHtml(entry.name)}</strong>
          <span class="h-meta">スコア ${escapeHtml(entry.prob)} / 100 · ${escapeHtml(entry.date)}</span>
          <button class="h-view" data-action="view-history" data-index="${index}">結果を見る</button>
          <button class="h-retry" data-action="retry-excluding" data-index="${index}" title="この診断を除外して再診断">当て直す</button>
        </div>`).join('') + '<button type="button" class="btn btn-quiet history-delete" data-action="clear-history">診断履歴を削除</button>';
    }
    panel.classList.remove('hidden');
    document.getElementById('history-btn')?.setAttribute('aria-expanded', 'true');
  }

  function onStorage(event) {
    if (event.key === HISTORY_KEY || event.key === null) updateHistoryBadge();
  }

  function clearHistory() {
    if (window.gameState?.fetching) return;
    if (!window.confirm('このブラウザの診断履歴をすべて削除します。途中の回答や送信済みのサーバーデータは削除されません。よろしいですか？')) return;
    try {
      localStorage.removeItem(HISTORY_KEY);
      if (localStorage.getItem(HISTORY_KEY) !== null) throw new Error('history not removed');
    } catch {
      window.showToast?.('診断履歴を削除できませんでした。ブラウザの設定から削除してください。', '#c0392b');
      return;
    }
    updateHistoryBadge();
    document.querySelector('#start-screen [data-action="start-game"]')?.focus({preventScroll: true});
    window.showToast?.('診断履歴を削除しました。', '#555');
  }

  function retryExcluding(historyIndex) {
    if (window.gameState?.fetching) return;
    const entry = (displayedHistory || load())[historyIndex];
    if (!entry || entry.fetish_id == null) {
      startGame();
      return;
    }
    const compoundIds = Array.isArray(entry.compound_ids) ? entry.compound_ids : [];
    const excludeIds = [...(window._excludedIds || []), entry.fetish_id, ...compoundIds];
    if (window.HekiState) window.HekiState.setExcludedIds([...new Set(excludeIds)]);
    else {
      window._excludedIds = [...new Set(excludeIds)];
      if (window.gameState) window.gameState.excludedIds = window._excludedIds;
    }
    startGame(window._excludedIds);
    closeHistory();
  }


  function viewHistory(historyIndex) {
    if (window.gameState?.fetching) return;
    const entry = (displayedHistory || load())[historyIndex];
    if (!entry) return;
    const result = entry.result || {
      fetish_id: entry.fetish_id,
      fetish_name: entry.name,
      fetish_desc: '過去の診断結果です。',
      probability: entry.prob,
      compound: [],
      top_chart: [],
      profile: [],
      related: [],
      reasons: [],
      works: [],
      cross_works: [],
    };
    result._historyReplay = true;
    closeHistory();
    showGuess(result);
    if (window.trackGameplayEvent) {
      window.trackGameplayEvent('history_reopened', {source: 'history', outcome: 'success', result_id: entry.fetish_id});
    }
    if (window._trackShareEvent) {
      window._trackShareEvent('history_revisit', {resultName: entry.name, channel: 'history', success: true});
    }
  }

  return {saveHistory, updateHistoryBadge, toggleHistory, retryExcluding, viewHistory, clearHistory, onStorage};
})();

window.saveHistory = (name, prob, fetishId, compoundIds, resultData) => window.HekiHistory.saveHistory(name, prob, fetishId, compoundIds, resultData);
window._updateHistoryBadge = () => window.HekiHistory.updateHistoryBadge();
window.toggleHistory = () => window.HekiHistory.toggleHistory();
window.retryExcluding = historyIndex => window.HekiHistory.retryExcluding(historyIndex);
window.viewHistory = historyIndex => window.HekiHistory.viewHistory(historyIndex);
