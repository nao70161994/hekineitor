import {readFileSync} from 'node:fs';
import {dirname, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {beforeEach, describe, expect, it, vi} from 'vitest';

const testDir = dirname(fileURLToPath(import.meta.url));
const rawSource = readFileSync(resolve(testDir, '../../static/game_flow.js'), 'utf8');
const source = rawSource.replaceAll('_fetching', 'window.__fetching');

function questionDom() {
  document.body.innerHTML = `
    <button class="btn-start" data-action="start-game">スタート</button>
    <button data-action="start-excluding"></button><button data-action="quick-retry"></button>
    <div id="resume-banner"></div><div id="question-text"></div>
    <div id="question-stage-label"></div><p id="answer-guide"></p>
    <div id="question-progress" role="progressbar"><span id="question-progress-fill"></span></div>
    <button id="btn-back"></button>
    <div id="question-screen"><div class="btn-group"><button class="btn" data-action="send-answer" data-answer="1" aria-pressed="false">はい</button></div>
    <div id="answer-status"></div>
    <button id="answer-reconcile" class="btn btn-idk answer-reconcile hidden"></button>
    </div>
    <div id="result-screen"></div>`;
}

describe('HekiGameFlow', () => {
  beforeEach(() => {
    questionDom();
    window.__fetching = false;
    window._guessData = null;
    window.setFetching = vi.fn(value => { window.__fetching = value; });
    window.setAnswerButtons = vi.fn(disabled => {
      document.querySelectorAll('#question-screen [data-action="send-answer"]').forEach(button => {
        button.disabled = disabled;
      });
    });
    window.apiFetch = vi.fn();
    window.showToast = vi.fn();
    window.trackGameplayEvent = vi.fn();
    window.show = vi.fn();
    window.setGenieState = vi.fn();
    window._clearDraft = vi.fn();
    window._saveDraft = vi.fn();
    window._pushDraft = vi.fn();
    window._pauseDraft = vi.fn();
    window.HekiRenderers = {
      setText: (id, value) => { document.getElementById(id).textContent = value; },
    };
    window.eval(source);
  });
  it('does not continue the active session from an old result', async () => {
    window._guessData = {_historyReplay: true};
    await window.HekiGameFlow.continueGame();
    expect(window.apiFetch).not.toHaveBeenCalled();
  });

  it('shows answer waiting state and restores controls after request failure', async () => {
    window.HekiGameFlow.showQuestion({question_id: 1, question: 'Q', count: 0, total: 20});
    window.apiFetch.mockRejectedValue(new Error('network'));

    await window.HekiGameFlow.sendAnswer(1);

    const yes = document.querySelector('[data-answer="1"]');
    expect(yes.classList.contains('answer-selected')).toBe(true);
    expect(yes.getAttribute('aria-pressed')).toBe('true');
    expect(yes.disabled).toBe(true);
    expect(window.apiFetch).toHaveBeenCalledTimes(2);
    expect(window.trackGameplayEvent).toHaveBeenCalledWith('answer_retried', {
      source: 'question',
      outcome: 'failure',
      question_id: 1,
      answered_count: 0,
    });
    const firstPayload = window.apiFetch.mock.calls[0][1];
    const secondPayload = window.apiFetch.mock.calls[1][1];
    expect(firstPayload.answer_request_id).toBeTruthy();
    expect(secondPayload.answer_request_id).toBe(firstPayload.answer_request_id);
    const reconcile = document.getElementById('answer-reconcile');
    expect(reconcile.classList.contains('hidden')).toBe(false);
    expect(reconcile.disabled).toBe(false);

    window.apiFetch.mockResolvedValueOnce({action: 'question', question_id: 2, question: 'Q2', count: 1, total: 20});
    await window.HekiGameFlow.retryPendingAnswer();

    expect(window.apiFetch.mock.calls[2][1].answer_request_id).toBe(firstPayload.answer_request_id);
    expect(document.getElementById('question-text').textContent).toBe('Q2');
    expect(yes.disabled).toBe(false);
  });


  it('unlocks a new diagnosis after an earlier answer could not be reconciled', async () => {
    window.HekiGameFlow.showQuestion({question_id: 1, question: 'Q1', count: 1});
    window.apiFetch.mockRejectedValue(new Error('network'));
    await window.HekiGameFlow.sendAnswer(1);
    expect(document.querySelector('[data-answer="1"]').disabled).toBe(true);
    window.apiFetch.mockResolvedValueOnce({question_id: 10, question: 'New Q1', count: 0});
    await window.HekiGameFlow.startGame();
    expect(document.querySelector('[data-answer="1"]').disabled).toBe(false);
    window.apiFetch.mockResolvedValueOnce({action: 'question', question_id: 11, question: 'New Q2', count: 1});
    await window.HekiGameFlow.sendAnswer(1);
    expect(document.getElementById('question-text').textContent).toBe('New Q2');
    expect(window.apiFetch.mock.calls.at(-1)[1].question_id).toBe(10);
  });

  it('does not let the Back shortcut mutate a diagnosis before its last answer is reconciled', async () => {
    window.HekiGameFlow.showQuestion({question_id: 1, question: 'Q1', count: 1});
    window.apiFetch.mockRejectedValue(new Error('network'));
    await window.HekiGameFlow.sendAnswer(1);
    expect(document.getElementById('btn-back').disabled).toBe(true);
    await window.HekiGameFlow.goBack();
    expect(window.apiFetch).toHaveBeenCalledTimes(2);
    window.apiFetch.mockResolvedValueOnce({action: 'question', question_id: 2, question: 'Q2', count: 2});
    await window.HekiGameFlow.retryPendingAnswer();
    expect(document.getElementById('btn-back').disabled).toBe(false);
  });

  it.each([
    ['a definitive HTTP failure', Object.assign(new Error('bad request'), {status: 400})],
    ['a wrapped session expiry', new Error('session_expired')],
  ])('unlocks the old question after %s', async (_label, error) => {
    window.HekiGameFlow.showQuestion({question_id: 1, question: 'Q', count: 0, total: 20});
    window.apiFetch.mockRejectedValue(error);

    await window.HekiGameFlow.sendAnswer(1);

    const yes = document.querySelector('[data-answer="1"]');
    expect(window.apiFetch).toHaveBeenCalledTimes(1);
    expect(yes.classList.contains('answer-selected')).toBe(false);
    expect(yes.disabled).toBe(false);
    expect(document.getElementById('answer-reconcile').classList.contains('hidden')).toBe(true);
    expect(document.getElementById('answer-status').textContent).toContain('選び直してください');
  });


  it('allows only one start request and keeps the prior draft when it fails', async () => {
    let rejectRequest;
    window.apiFetch.mockImplementation(() => new Promise((resolve, reject) => { rejectRequest = reject; }));

    const first = window.HekiGameFlow.startGame();
    const second = window.HekiGameFlow.startGame();
    expect(window.apiFetch).toHaveBeenCalledTimes(1);
    expect(window.__fetching).toBe(true);

    rejectRequest(new Error('network'));
    await Promise.all([first, second]);

    expect(window._clearDraft).not.toHaveBeenCalled();
    expect(window.__fetching).toBe(false);
    document.querySelectorAll('[data-action="start-game"], [data-action="start-excluding"], [data-action="quick-retry"]')
      .forEach(button => expect(button.disabled).toBe(false));
  });

  it('clears the prior draft only after a new game starts successfully', async () => {
    window.apiFetch.mockResolvedValue({question_id: 1, question: 'Q', count: 0, total: 20});

    await window.HekiGameFlow.startGame();

    expect(window._clearDraft).toHaveBeenCalledOnce();
    expect(window.__fetching).toBe(false);
    expect(window.show).toHaveBeenCalledWith('question-screen');
  });

  it("shows only the current count and limits the answer guide to the first question", () => {
    window.HekiGameFlow.showQuestion({question_id: 7, question: "安心できる場面より、緊張する場面の方が感覚が鋭くなる？", count: 0, total: 20});
    expect(document.getElementById("question-stage-label").textContent).toBe("質問 1");
    expect(document.getElementById("answer-guide").classList.contains("hidden")).toBe(false);
    window.HekiGameFlow.showQuestion({question_id: 8, question: "Q2", count: 20, total: 30});
    expect(document.getElementById("question-stage-label").textContent).toBe("質問 21");
    expect(document.getElementById("question-stage-label").textContent).not.toContain("/");
    expect(document.getElementById("answer-guide").classList.contains("hidden")).toBe(true);
    expect(document.getElementById("question-axis-tag")).toBeNull();
    expect(document.getElementById("progress-fill")).toBeNull();
  });

  it('does not rewind progress when the twenty-question phase extends to thirty', async () => {
    const progress = document.getElementById('question-progress');
    const fill = document.getElementById('question-progress-fill');
    window.HekiGameFlow.showQuestion({question_id: 19, question: 'Q20', count: 19, total: 20});
    expect(fill.style.width).toBe('63%');
    expect(progress.getAttribute('aria-valuemin')).toBe('0');
    expect(progress.getAttribute('aria-valuemax')).toBe('30');
    expect(progress.getAttribute('aria-valuenow')).toBe('19');
    expect(progress.getAttribute('aria-valuetext')).toContain('19問回答済み');

    window.apiFetch.mockResolvedValueOnce({action: 'question', question_id: 20, question: 'Q21', count: 20, total: 30});
    await window.HekiGameFlow.sendAnswer(1);
    expect(fill.style.width).toBe('67%');
    expect(progress.getAttribute('aria-valuemax')).toBe('30');
    expect(progress.getAttribute('aria-valuenow')).toBe('20');
    expect(progress.getAttribute('aria-valuetext')).toContain('20問回答済み');
    expect(document.getElementById('question-stage-label').textContent).toBe('質問 21');
  });

  it('marks an early result complete and starts a new question at zero progress', async () => {
    const progress = document.getElementById('question-progress');
    const fill = document.getElementById('question-progress-fill');
    window.HekiRenderers.renderGuess = vi.fn(() => '結果');
    window.HekiRenderers.trackFeaturedWorks = vi.fn();
    window.setLastFetishName = vi.fn();
    window.setDiagnosedName = vi.fn();
    window.saveHistory = vi.fn();
    window.escapeHtml = value => String(value);
    window.safeExternalUrl = value => String(value);
    window.HekiGameFlow.showQuestion({question_id: 11, question: 'Q12', count: 11, total: 20});
    expect(fill.style.width).toBe('37%');
    window.apiFetch.mockResolvedValueOnce({action: 'guess', fetish_id: 2, fetish_name: '結果', probability: 70, compound: []});
    await window.HekiGameFlow.sendAnswer(1);
    expect(fill.style.width).toBe('100%');
    expect(progress.getAttribute('aria-valuenow')).toBe('30');
    expect(progress.getAttribute('aria-valuetext')).toBe('診断完了');
    expect(window.show).toHaveBeenLastCalledWith('result-screen');

    window.apiFetch.mockResolvedValueOnce({action: 'question', question_id: 1, question: 'Q1', count: 0, total: 20});
    await window.HekiGameFlow.startGame();
    expect(fill.style.width).toBe('0%');
    expect(progress.getAttribute('aria-valuenow')).toBe('0');
    expect(progress.getAttribute('aria-valuetext')).toContain('0問回答済み');
  });

  it('locks the other feedback choices after an ambiguous overtime response and releases them after retry', async () => {
    document.getElementById('result-screen').innerHTML = `
      <p id="overtime-title">延長戦？</p><button id="overtime-continue">延長戦へ</button>
      <button id="teach">正解を教える</button><button id="cancel">選び直す</button>`;
    window._guessData = {can_continue: true, answered_count: 20};
    window._guessedId = 3;
    window._compoundIds = [];
    window.apiFetch.mockRejectedValueOnce(new Error('network'));
    await window.HekiGameFlow.continueGame(true);
    expect(document.getElementById('overtime-continue').disabled).toBe(false);
    expect(document.getElementById('overtime-continue').textContent).toContain('再確認');
    expect(document.getElementById('teach').disabled).toBe(true);
    expect(document.getElementById('cancel').disabled).toBe(true);
    await window.HekiGameFlow.continueGame();
    expect(window.apiFetch).toHaveBeenCalledTimes(1);
    const first = window.apiFetch.mock.calls[0][1];
    window.apiFetch.mockResolvedValueOnce({action: 'question', question_id: 20, question: 'Q21', count: 20, overtime_floor: 20, back_allowed: false, exclude_ids: [3]});
    await window.HekiGameFlow.continueGame(true);
    expect(window.apiFetch.mock.calls[1][1]).toEqual(first);
    expect(document.getElementById('teach').disabled).toBe(false);
    expect(window.show).toHaveBeenLastCalledWith('question-screen');
  });

  it('finalizes the anonymous summary on page exit after a result is shown', () => {
    const sendBeacon = vi.fn(() => true);
    Object.defineProperty(navigator, 'sendBeacon', {value: sendBeacon, configurable: true});
    window.HekiRenderers.renderGuess = vi.fn(() => '結果');
    window.HekiRenderers.trackFeaturedWorks = vi.fn();
    window.setLastFetishName = vi.fn();
    window.setDiagnosedName = vi.fn();
    window.saveHistory = vi.fn();
    window.escapeHtml = value => String(value);
    window.safeExternalUrl = value => String(value);
    window.HekiGameFlow.showQuestion({question_id: 4, question: 'Q', count: 3, total: 20});
    window.HekiGameFlow.showGuess({fetish_id: 2, fetish_name: '結果', probability: 70, compound: []});

    window.HekiGameFlow.reportDropoff();

    expect(sendBeacon).toHaveBeenCalledOnce();
    expect(sendBeacon.mock.calls[0][0]).toBe('/api/dropoff');
  });
});
