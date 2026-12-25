window.HekiGameFlow = (() => {
  let currentQuestionId = null;
  let answeredCount = 0;
  let resultShown = false;
  let dropoffSent = false;
  let pendingAnswerRequest = null;
  let pendingAnswerTimer = null;
  let overtimeReconcile = null;


function resetAnswerPending(failed = false) {
  clearTimeout(pendingAnswerTimer);
  pendingAnswerTimer = null;
  const selected = document.querySelector('#question-screen [data-action="send-answer"].answer-selected');
  document.querySelectorAll('#question-screen [data-action="send-answer"]').forEach(button => {
    button.classList.remove('answer-selected');
    button.setAttribute('aria-pressed', 'false');
  });
  const back = document.getElementById('btn-back');
  if (back) back.disabled = false;
  const status = document.getElementById('answer-status');
  document.getElementById('answer-reconcile')?.classList.add('hidden');
  if (status) status.textContent = failed ? '送信できませんでした。回答を選び直してください。' : '';
  if (failed) {
    setAnswerButtons(false);
    setGenieState('idle');
    selected?.focus();
  }
}

function setAnswerPending(answer) {
  resetAnswerPending();
  const selected = [...document.querySelectorAll('#question-screen [data-action="send-answer"]')]
    .find(button => Number(button.dataset.answer) === Number(answer));
  selected?.classList.add('answer-selected');
  selected?.setAttribute('aria-pressed', 'true');
  const status = document.getElementById('answer-status');
  if (status) {
    const choice = selected?.textContent.trim();
    status.textContent = choice
      ? `「${choice}」だね。手がかりに加えて、考えてみるよ…`
      : '答えを受け取ったよ。手がかりに加えて考えてみるね…';
  }
  setGenieState('thinking');
  pendingAnswerTimer = setTimeout(() => {
    if (status) status.textContent = 'まだ考えています。もう少しお待ちください…';
  }, 1000);
}

// A new or resumed server session cannot reconcile an answer from the old session.
function beginAnswerSession() {
  clearOvertimeReconcile();
  pendingAnswerRequest = null;
  currentQuestionId = null;
  answeredCount = 0;
  resultShown = false;
  dropoffSent = false;
  resetAnswerPending();
  setAnswerButtons(false);
}

function startExcluding() {
  if (_fetching) return;
  // 現在診断済みの性癖IDを除外してゲームを再スタート
  const excludeIds = window._excludedIds ? [...window._excludedIds] : [];
  if (window._guessedId != null) excludeIds.push(window._guessedId);
  (window._compoundIds || []).forEach(id => excludeIds.push(id));
  (window._confirmedIds || []).forEach(id => excludeIds.push(id));
  if (window.HekiState) window.HekiState.setExcludedIds([...new Set(excludeIds)]);
  else {
    window._excludedIds = [...new Set(excludeIds)];
    if (window.gameState) window.gameState.excludedIds = window._excludedIds;
  }
  startGame(window._excludedIds);
}

async function startGame(excludeIds) {
  if (_fetching) return;
  setFetching(true);
  const startButtons = document.querySelectorAll(
    '[data-action="start-game"], [data-action="start-excluding"], [data-action="quick-retry"]',
  );
  startButtons.forEach(button => { button.disabled = true; });
  const btn = document.querySelector('.btn-start');
  const origText = btn ? btn.textContent : '';
  if (btn) btn.textContent = '起動中...';
  const wakeTimer = setTimeout(() => {
    showToast('サーバーを起動中です。少々お待ちください…', '#555', 25000);
  }, 3000);
  const body = excludeIds && excludeIds.length ? {exclude_ids: excludeIds} : undefined;
  try {
    const data = await apiFetch('/api/start', body, 45000);
    _clearDraft();
    beginAnswerSession();
    document.getElementById('resume-banner')?.classList.add('hidden');
    if (excludeIds && excludeIds.length) {
      showToast(`${excludeIds.length}件の性癖を除外して診断します`, '#1a4a8a', 3000);
    }
    showQuestion(data);
  } catch {
    // apiFetch already surfaced the error; keep the previous draft available.
  } finally {
    clearTimeout(wakeTimer);
    if (btn) btn.textContent = origText;
    startButtons.forEach(button => { button.disabled = false; });
    setFetching(false);
  }
}

// The normal diagnosis may finish before 30 answers. Its progress scale
// stays fixed even when the API extends the initial twenty-question phase.
const QUESTION_PROGRESS_MAX = 30;

function updateQuestionProgress({complete = false} = {}) {
  const progress = document.getElementById('question-progress');
  const fill = document.getElementById('question-progress-fill');
  const current = complete ? QUESTION_PROGRESS_MAX : Math.min(QUESTION_PROGRESS_MAX, Math.max(0, answeredCount));
  const valueText = complete
    ? '診断完了'
    : answeredCount >= QUESTION_PROGRESS_MAX
      ? `${answeredCount}問回答済み（追加質問）`
      : `${answeredCount}問回答済み、最大${QUESTION_PROGRESS_MAX}問（早めに結果が出ることがあります）`;
  if (progress) {
    progress.setAttribute('aria-valuemin', '0');
    progress.setAttribute('aria-valuemax', String(QUESTION_PROGRESS_MAX));
    progress.setAttribute('aria-valuenow', String(current));
    progress.setAttribute('aria-valuetext', valueText);
  }
  if (fill) fill.style.width = `${Math.round(current / QUESTION_PROGRESS_MAX * 100)}%`;
}

function showQuestion(data, previousAnswer = null) {
  resetAnswerPending();
  currentQuestionId = data.question_id;
  answeredCount = Number(data.count || 0);
  resultShown = false;
  if (window.HekiRenderers) window.HekiRenderers.setText("question-text", data.question);
  else document.getElementById("question-text").textContent = data.question;

  const questionNumber = answeredCount + 1;
  const stageLabel = document.getElementById("question-stage-label");
  if (stageLabel) stageLabel.textContent = `質問 ${questionNumber}`;
  updateQuestionProgress();
  const context = document.getElementById('question-context');
  if (context) {
    const frame = typeof data.answer_frame === 'string' ? data.answer_frame.trim() : '';
    context.textContent = frame ? `今回の視点：${frame}` : '';
    context.classList.toggle('hidden', !frame);
  }
  const genieLine = document.getElementById('genie-line');
  if (genieLine) {
    const phase = answeredCount === 0
      ? 'ふふ、まずは直感で答えてみて。'
      : answeredCount < 5
        ? '少しずつ、君の好きなものを探っていくよ。'
        : answeredCount < 12
          ? '手がかりが集まってきたね。まだ他の切り口も見てみよう。'
          : 'いくつか候補があるよ。決め手を探ってみよう。';
    genieLine.textContent = data.hint || data.progress_message || phase;
  }
  const answerGuide = document.getElementById("answer-guide");
  answerGuide?.classList.toggle("hidden", answeredCount > 0);
  document.getElementById("btn-back").style.visibility = answeredCount > 0 && data.back_allowed !== false ? "visible" : "hidden";
  show("question-screen");
  if (previousAnswer != null) {
    const answerButton = [...document.querySelectorAll('#question-screen [data-action="send-answer"]')]
      .find(button => Number(button.dataset.answer) === Number(previousAnswer));
    const status = document.getElementById('answer-status');
    if (status) status.textContent = `「${answerButton?.textContent.trim() || '回答'}」を手がかりに加えたよ。次の質問だね。`;
    setGenieState('acknowledge');
  } else {
    setGenieState("idle");
  }
}

async function goBack() {
  if (_fetching || pendingAnswerRequest) return;
  setFetching(true);
  const backBtn = document.getElementById('btn-back');
  if (backBtn) backBtn.disabled = true;
  try {
    const data = await apiFetch('/api/back');
    if (data.status === 'no_history') return;
    if (window._popDraft) window._popDraft();
    showQuestion(data);
  } finally {
    setFetching(false);
    if (backBtn) backBtn.disabled = false;
    setAnswerButtons(false);
  }
}

function createAnswerRequestId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `answer_${Date.now().toString(36)}_${Math.random().toString(36).slice(2)}`;
}

function ambiguousAnswerFailure(error) {
  if (error?.message === 'session_expired') return false;
  return !Number.isFinite(error?.status) || error.status >= 500;
}

function lockAnswerForReconcile() {
  clearTimeout(pendingAnswerTimer);
  pendingAnswerTimer = null;
  const status = document.getElementById('answer-status');
  if (status) status.textContent = '回答済みか確認できません。「送信状況を確認」を押してください。';
  const back = document.getElementById('btn-back');
  if (back) back.disabled = true;
  document.getElementById('answer-reconcile')?.classList.remove('hidden');
  setGenieState('idle');
  setAnswerButtons(true);
}
async function submitPendingAnswer(maxAttempts) {
  if (!pendingAnswerRequest) return;
  let lastError = null;
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    const request = pendingAnswerRequest;
    try {
      const data = await apiFetch('/api/answer', {
        question_id: request.questionId,
        answer: request.answer,
        answer_request_id: request.requestId,
      });
      pendingAnswerRequest = null;
      resetAnswerPending();
      _pushDraft(request.questionId, request.answer);
      _saveDraft();
      if (data.action === 'question') {
        showQuestion(data, request.answer);
      } else {
        _pauseDraft();
        showGuess(data);
      }
      return;
    } catch (error) {
      lastError = error;
      if (!ambiguousAnswerFailure(error)) {
        pendingAnswerRequest = null;
        resetAnswerPending(true);
        return;
      }
      const status = document.getElementById('answer-status');
      if (attempt + 1 < maxAttempts) {
        if (status) status.textContent = '送信状況を確認しています。もう一度押さずにお待ちください…';
        window.trackGameplayEvent?.('answer_retried', {
          source: 'question',
          outcome: 'failure',
          question_id: request.questionId,
          answered_count: answeredCount,
        });
      }
    }
  }
  if (lastError) lockAnswerForReconcile();
}

async function sendAnswer(ans) {
  if (_fetching || pendingAnswerRequest) return;
  setFetching(true);
  setAnswerButtons(true);
  setAnswerPending(ans);
  pendingAnswerRequest = {requestId: createAnswerRequestId(), questionId: currentQuestionId, answer: ans};
  try {
    await submitPendingAnswer(2);
  } finally {
    setFetching(false);
    if (!pendingAnswerRequest) setAnswerButtons(false);
  }
}

async function retryPendingAnswer() {
  if (_fetching || !pendingAnswerRequest) return;
  setFetching(true);
  document.getElementById('answer-reconcile')?.classList.add('hidden');
  try {
    await submitPendingAnswer(1);
  } finally {
    setFetching(false);
    if (!pendingAnswerRequest) setAnswerButtons(false);
  }
}

function showGuess(data) {
  resultShown = true;
  updateQuestionProgress({complete: true});
  setGenieState('reveal');
  window._guessedId = data.fetish_id;
  window._compoundIds = (data.compound || []).map(c => c.fetish_id);
  if (window.setConfirmedIds) window.setConfirmedIds([]);
  else window._confirmedIds = [];
  if (window.HekiState) window.HekiState.setGuessData(data);
  else {
    window._guessData = data;
    if (window.gameState) window.gameState.guessData = data;
  }

  let renderedName = data.fetish_name;
  if (window.HekiRenderers?.renderGuess) {
    renderedName = window.HekiRenderers.renderGuess(data, {
      escapeHtml,
      safeExternalUrl,
      amazonAssociateId: window.APP_CONFIG?.amazonAssociateId || '',
    });
    window.setLastFetishName(renderedName);
    window.setDiagnosedName(renderedName);
  } else if (data.compound && data.compound.length > 0) {
    const names = [data.fetish_name, ...data.compound.map(c => c.fetish_name)];
    renderedName = names.join(' × ');
    document.getElementById('result-name').textContent = renderedName;
    window.setLastFetishName(renderedName);
    window.setDiagnosedName(renderedName);
  } else {
    document.getElementById('result-name').textContent = data.fetish_name;
    window.setLastFetishName(data.fetish_name);
    window.setDiagnosedName(data.fetish_name);
  }

  if (window.HekiShare?.prepareSharePayload) window.HekiShare.prepareSharePayload();
  if (!data._historyReplay) saveHistory(renderedName, data.probability, data.fetish_id, window._compoundIds, data);
  show('result-screen');
  if (!data._historyReplay) window.HekiPwa?.markGameCompleted?.();
}


function reportDropoff() {
  if (dropoffSent || currentQuestionId == null) return;
  const questionScreen = document.getElementById('question-screen');
  if (!resultShown && (!questionScreen || questionScreen.classList.contains('hidden'))) return;
  dropoffSent = true;
  const payload = JSON.stringify({answered_count: answeredCount, question_id: currentQuestionId});
  if (navigator.sendBeacon) {
    navigator.sendBeacon('/api/dropoff', new Blob([payload], {type: 'application/json'}));
    return;
  }
  fetch('/api/dropoff', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: payload,
    keepalive: true,
  }).catch(() => {});
}

window.addEventListener('pagehide', reportDropoff);


async function quickRetry() {
  if (_fetching) return;
  const excludeIds = [
    ...(window._excludedIds || []),
    window._guessedId,
    ...(window._compoundIds || []),
    ...(window._confirmedIds || []),
  ].filter(id => id != null);
  if (window.HekiState) window.HekiState.setExcludedIds([...new Set(excludeIds)]);
  else {
    window._excludedIds = [...new Set(excludeIds)];
    if (window.gameState) window.gameState.excludedIds = window._excludedIds;
  }
  await startGame(window._excludedIds);
}


function lockOvertimeReconcile() {
  const retry = document.getElementById('overtime-continue');
  const title = document.getElementById('overtime-title');
  if (!retry) return;
  if (!overtimeReconcile) {
    overtimeReconcile = {
      buttons: [...document.querySelectorAll('#result-screen button')].map(button => [button, button.disabled]),
      retry,
      title,
      retryText: retry.textContent,
      titleText: title?.textContent,
    };
  }
  overtimeReconcile.buttons.forEach(([button]) => { button.disabled = button !== retry; });
  retry.textContent = '延長戦の送信状況を再確認';
  if (title) title.textContent = '延長戦の送信状況を確認できなかったよ。同じ操作を再試行してね。';
  retry.focus();
}

function clearOvertimeReconcile() {
  if (!overtimeReconcile) return;
  const {buttons, retry, title, retryText, titleText} = overtimeReconcile;
  buttons.forEach(([button, disabled]) => { button.disabled = disabled; });
  retry.textContent = retryText;
  if (title) title.textContent = titleText;
  overtimeReconcile = null;
}

async function continueGame(rejectCurrent = false) {
  if (_fetching || window._guessData?._historyReplay || window._guessData?.can_continue === false) return;
  if (overtimeReconcile && !rejectCurrent) return;
  setFetching(true);
  try {
    if (rejectCurrent) {
      // Keep the answers available if the server commits the rejection but
      // the next-question response is lost (or the page is reloaded).
      window.HekiDraft?.markContinuationPending?.();
      _saveDraft();
    }
    const body = rejectCurrent ? {
      reject_current: true,
      fetish_id: window._guessedId,
      compound_ids: window._compoundIds || [],
      answered_count: window._guessData?.answered_count,
    } : undefined;
    const data = await apiFetch('/api/continue', body);
    if (data.action === 'question') {
      clearOvertimeReconcile();
      if (Array.isArray(data.exclude_ids)) {
        if (window.HekiState) window.HekiState.setExcludedIds(data.exclude_ids);
        else {
          window._excludedIds = data.exclude_ids;
          if (window.gameState) window.gameState.excludedIds = data.exclude_ids;
        }
      }
      window.HekiDraft?.markContinued?.(data.overtime_floor);
      _saveDraft();
      showQuestion(data);
    } else {
      if (rejectCurrent) {
        clearOvertimeReconcile();
        window.HekiDraft?.clearContinuationPending?.();
        _pauseDraft();
      }
      showToast('これ以上質問できません', '#7f8c8d');
    }
  } catch (error) {
    if (rejectCurrent) {
      if (error?.message === 'session_expired') {
        // apiFetch moved to the home screen; keep the saved answers.
        clearOvertimeReconcile();
      } else if (ambiguousAnswerFailure(error)) {
        lockOvertimeReconcile();
      } else {
        clearOvertimeReconcile();
        window.HekiDraft?.clearContinuationPending?.();
        _pauseDraft();
      }
    }
    // apiFetch surfaced the error. An ambiguous failure keeps the draft.
  } finally {
    setFetching(false);
  }
}


  return {
    beginAnswerSession,
    startExcluding,
    retryPendingAnswer,
    startGame,
    showQuestion,
    goBack,
    sendAnswer,
    showGuess,
    quickRetry,
    continueGame,
    reportDropoff,
    resetAnswerPending,
  };
})();

window.startExcluding = () => window.HekiGameFlow.startExcluding();
window.startGame = excludeIds => window.HekiGameFlow.startGame(excludeIds);
window.retryPendingAnswer = () => window.HekiGameFlow.retryPendingAnswer();
window.showQuestion = data => window.HekiGameFlow.showQuestion(data);
window.goBack = () => window.HekiGameFlow.goBack();
window.sendAnswer = ans => window.HekiGameFlow.sendAnswer(ans);
window.quickRetry = () => window.HekiGameFlow.quickRetry();
window.showGuess = data => window.HekiGameFlow.showGuess(data);
window.continueGame = rejected => window.HekiGameFlow.continueGame(rejected);
