window.HekiRenderers = (() => {
  const impressionSets = new WeakMap();
  const impressionObservers = new WeakMap();
  function setText(id, value) {
    const el = document.getElementById(id);
    if (el) el.textContent = value == null ? '' : String(value);
  }

  function renderWorkTag(work, extraClass = '', helpers = {}) {
    const escapeHtml = helpers.escapeHtml || (value => String(value));
    const safeExternalUrl = helpers.safeExternalUrl || (value => value || null);
    const associateId = helpers.amazonAssociateId || '';
    const title = (typeof work === 'object' && work !== null) ? work.title : work;
    let url = (typeof work === 'object' && work !== null && work.url) ? work.url : null;
    if (!url && associateId) {
      const searchTitle = String(title || '').replace(/[（(][^）)]*[）)]/g, '').trim();
      url = `https://www.amazon.co.jp/s?k=${encodeURIComponent(searchTitle)}&tag=${encodeURIComponent(associateId)}`;
    }
    const className = ['works-tag', extraClass, url ? 'link' : ''].filter(Boolean).join(' ');
    const safeUrl = safeExternalUrl(url);
    if (safeUrl) {
      const resultName = helpers.resultName || '';
      const workId = (typeof work === 'object' && work !== null && work.work_id) ? work.work_id : '';
      const editionId = (typeof work === 'object' && work !== null && work.edition_id) ? work.edition_id : '';
      const page = extraClass === 'cross' ? 'result_cross_works' : 'result_works';
      return `<a href="${escapeHtml(safeUrl)}" target="_blank" rel="noopener sponsored" class="${escapeHtml(className)}" data-work-title="${escapeHtml(title)}" data-work-id="${escapeHtml(workId)}" data-edition-id="${escapeHtml(editionId)}" data-result-name="${escapeHtml(resultName)}" data-work-channel="work" data-work-page="${escapeHtml(page)}">${escapeHtml(title)}</a>`;
    }
    return `<span class="${escapeHtml(className)}">${escapeHtml(title)}</span>`;
  }


  function showScreen(id, onShown) {
    ['start-screen','question-screen','result-screen','teach-screen','done-screen']
      .forEach(screenId => {
        const el = document.getElementById(screenId);
        if (!el) return;
        el.classList.add('hidden');
        el.setAttribute('aria-hidden', 'true');
        el.classList.remove('screen-in');
      });
    const target = document.getElementById(id);
    if (!target) return;
    document.body.dataset.screen = id;
    target.classList.remove('hidden');
    target.setAttribute('aria-hidden', 'false');
    void target.offsetWidth;
    target.classList.add('screen-in');
    if (typeof onShown === 'function') onShown(id);
    const focusTargetId = {
      'start-screen': 'start-title',
      'question-screen': 'question-text',
      'result-screen': 'result-name',
      'teach-screen': 'teach-label',
      'done-screen': 'done-msg',
    }[id];
    const focusTarget = focusTargetId ? document.getElementById(focusTargetId) : null;
    if (focusTarget) {
      // Move focus before the browser repairs focus for the now-hidden control.
      // Deferring this by one frame can briefly focus and expose the skip link.
      // Keep the genie visible when a question or result screen replaces the old one.
      if (id === 'question-screen' || id === 'result-screen') {
        if (window.scrollY > 0) window.scrollTo(0, 0);
      } else {
        focusTarget.scrollIntoView({block: 'start', behavior: 'auto'});
      }
      focusTarget.focus({preventScroll: true});
    }
  }

  function showToast(message, color, durationMs = 3000) {
    const toast = document.getElementById('toast');
    if (!toast) return;
    toast.textContent = message;
    toast.style.background = color || '#e67e22';
    toast.classList.remove('hidden');
    clearTimeout(toast._hideTimer);
    toast._hideTimer = setTimeout(() => toast.classList.add('hidden'), durationMs);
  }

  function renderGuess(data, helpers = {}) {
    const escapeHtml = helpers.escapeHtml || (value => String(value ?? ''));
    const safeExternalUrl = helpers.safeExternalUrl || (value => value || null);
    const amazonAssociateId = helpers.amazonAssociateId || '';

    const displayName = data.compound && data.compound.length > 0
      ? [data.fetish_name, ...data.compound.map(item => item.fetish_name)].join(' × ')
      : data.fetish_name;
    setText('result-name', displayName);
    const compoundDetails = (data.compound || [])
      .map(item => `${item.fetish_name}: ${item.fetish_desc || ""}`)
      .filter(Boolean)
      .join("\n");
    const resultDesc = document.getElementById('result-desc');
    if (resultDesc) {
      resultDesc.textContent = '';
      if ((data.compound || []).length) {
        for (const item of [data, ...data.compound]) {
          // Name-only results are already displayed by the heading.
          if (!item.fetish_desc) continue;
          const row = document.createElement('div');
          row.className = 'result-component';
          const name = document.createElement('strong');
          name.textContent = item.fetish_name || '';
          row.append(name);
          if (item.fetish_desc) {
            const description = document.createElement('span');
            description.textContent = item.fetish_desc;
            row.append(description);
          }
          resultDesc.append(row);
        }
      } else {
        resultDesc.textContent = data.fetish_desc || '';
      }
    }
    const clue = document.getElementById('result-first-clue');
    if (clue) {
      const answerLabels = {'1': 'はい', '0.5': 'どちらかといえばはい', '-0.5': 'どちらかといえばいいえ', '-1': 'いいえ'};
      const reason = !data.provisional && (data.reasons || []).find(item => item.text && answerLabels[item.ans]);
      clue.textContent = reason ? `魔人の手がかり：「${reason.text}」に「${answerLabels[reason.ans]}」` : '';
      clue.classList.toggle('hidden', !reason);
    }
    setText(
      "result-detail-desc",
      [data.compound_explanation, compoundDetails].filter(Boolean).join("\n"),
    );
    renderResultDrama(data, displayName, escapeHtml);

    const detailSlot = document.getElementById("fetish-detail-link-slot");
    if (detailSlot) detailSlot.innerHTML = "";
    if (detailSlot && data.fetish_id != null) {
      const detailLink = document.createElement("a");
      detailLink.id = "fetish-detail-link";
      detailLink.className = "fetish-detail-link";
      detailLink.href = `/fetish/${data.fetish_id}`;
      detailLink.target = "_blank";
      detailLink.rel = "noopener";
      detailLink.textContent = "この性癖の詳細ページ";
      detailSlot.append(detailLink);
    }

    const card = document.getElementById('result-screen')?.closest('.card');
    if (card) {
      const score = data.probability;
      card.classList.remove('score-high', 'score-medium', 'score-low');
      card.classList.add(score >= 75 ? 'score-high' : score >= 50 ? 'score-medium' : 'score-low');
    }

    animateCandidateScore(data.probability);
    renderTopChart(data.top_chart, escapeHtml);
    resetFeedbackControls(Boolean(data._historyReplay), data.can_continue !== false);
    renderConfirmItems(data, escapeHtml);
    renderProfile(data.profile, escapeHtml);
    renderRelated(data.related, escapeHtml);
    renderContrastiveReasons(data.contrastive_reasons, data.runner_up, escapeHtml);
    renderReasons(data.reasons, escapeHtml);
    renderCompoundReasons(data, escapeHtml);
    renderWorks(data, {escapeHtml, safeExternalUrl, amazonAssociateId, resultName: displayName});

    const retryBtn = document.getElementById('btn-quick-retry');
    const excluded = [...(window._excludedIds || []), data.fetish_id, ...(data.compound || []).map(item => item.fetish_id)];
    if (retryBtn) retryBtn.style.display = excluded.length > 0 ? '' : 'none';
    return displayName;
  }


  function renderResultDrama(data, displayName, escapeHtml) {
    const kicker = document.getElementById('result-kicker');
    const badges = document.getElementById('result-badges');
    const rival = document.getElementById('result-rival');
    const round = data.continued === true ? '延長戦の推理' : '最初の推理';
    if (kicker) kicker.textContent = data._historyReplay
      ? (data.provisional ? '過去の診断結果（暫定）です。' : '過去の診断結果です。')
      : data.provisional
        ? ({
            low_confidence: `自信はまだ少しないけど、${round}は……（暫定）`,
            question_pool_exhausted: `質問はここまで。${round}は……（暫定）`,
            insufficient_information: `手がかりは少ないけど、${round}は……（暫定）`,
          }[data.provisional_reason] || data.provisional_message || 'まだ読み切れないな。今の推理は……（暫定）')
        : `手がかりをつないだよ。${round}は……`;
    if (badges) {
      badges.innerHTML = `<span id="result-prob" aria-describedby="result-score-note">候補スコア ${escapeHtml(data.probability)} / 100</span>`;
    }
    if (rival) {
      if (data.provisional) {
        rival.textContent = data._historyReplay
          ? '保存時点の候補スコアです。'
          : data.can_continue === false
            ? '今の手がかりではここまで。別の角度から遊び直せます。'
            : '追加質問に答えると、結果をさらに絞り込めます。';
      } else if (data.runner_up && data.runner_up.gap_points > 0) {
        rival.textContent = `対抗候補「${data.runner_up.fetish_name}」との差は${data.runner_up.gap_points}ポイントでした。`;
      } else if (data.runner_up) {
        rival.textContent = `対抗候補は「${data.runner_up.fetish_name}」でした。`;
      } else {
        rival.textContent = '';
      }
      rival.classList.toggle('hidden', !rival.textContent);
    }
  }

  function animateCandidateScore(target) {
    const scoreEl = document.getElementById('result-prob');
    if (!scoreEl) return;
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      scoreEl.textContent = `候補スコア ${target} / 100`;
      return;
    }
    let current = 0;
    const step = Math.max(1, Math.round(target / 30));
    const timer = setInterval(() => {
      current = Math.min(current + step, target);
      scoreEl.textContent = `候補スコア ${current} / 100`;
      if (current >= target) clearInterval(timer);
    }, 30);
  }

  function renderTopChart(items, escapeHtml) {
    const chartEl = document.getElementById('top-chart');
    if (!chartEl) return;
    if (items && items.length > 1) {
      const maxP = items[0].probability;
      chartEl.innerHTML = items.map((item, index) => {
        const targetW = Math.round(item.probability / maxP * 100);
        const primaryClass = index === 0 ? ' chart-row-primary' : '';
        const name = escapeHtml(item.fetish_name);
        return `<div class="chart-row${primaryClass}">
          <div class="chart-name" title="${name}">${index === 0 ? '本命 ' : ''}${name}</div>
          <progress class="chart-progress" aria-label="${name}の相対スコア（本命を100とした比較）" max="100" value="${targetW}">${targetW}</progress>
          <div class="chart-value">${escapeHtml(item.probability)} / 100</div>
        </div>`;
      }).join('');
    } else {
      chartEl.innerHTML = '';
    }
  }

  function resetFeedbackControls(historyReplay = false, canContinue = true) {
    const quickFeedback = document.getElementById("quick-feedback");
    const quickFeedbackStatus = document.getElementById("quick-feedback-status");
    if (quickFeedback) {
      quickFeedback.classList.toggle('hidden', historyReplay);
      quickFeedback.querySelectorAll("button").forEach(btn => { btn.disabled = historyReplay; });
    }
    // Replaying a local result does not restore the server-side diagnosis session.
    document.querySelectorAll('[data-action="continue-game"]').forEach(continueButton => {
      continueButton.classList.toggle('hidden', historyReplay || !canContinue);
      continueButton.disabled = historyReplay || !canContinue;
    });
    window.HekiFeedback?.resetOvertimeOffer();
    if (quickFeedbackStatus) {
      quickFeedbackStatus.textContent = "";
      quickFeedbackStatus.classList.add("hidden");
    }
    const controls = [
      ["result-details", '[data-action="toggle-result-details"]', "結果を詳しく見る"],
      ["result-more-actions", '[data-action="toggle-result-actions"]', "もう一度遊ぶ"],
      ["detail-feedback-panel", '[data-action="toggle-detail-feedback"]', "各結果を詳しく評価する"],
    ];
    controls.forEach(([panelId, selector, label]) => {
      document.getElementById(panelId)?.classList.add("hidden");
      const toggle = document.querySelector(selector);
      if (!toggle) return;
      toggle.setAttribute("aria-expanded", "false");
      toggle.textContent = label;
      const unavailable = panelId === 'detail-feedback-panel' && historyReplay;
      toggle.classList.toggle('hidden', unavailable);
      toggle.disabled = unavailable;
    });
  }

  function renderConfirmItems(data, escapeHtml) {
    const items = [{fetish_id: data.fetish_id, fetish_name: data.fetish_name, probability: data.probability}];
    (data.compound || []).forEach(item => items.push(item));
    const container = document.getElementById('confirm-items');
    if (!container) return;
    container.innerHTML = items.map(item => {
      const id = Number.parseInt(item.fetish_id, 10);
      return `<div class="confirm-item" id="ci-${id}" data-id="${id}" data-state="">
        <span class="confirm-item-name">${escapeHtml(item.fetish_name)}</span>
        <span class="confirm-item-prob">${escapeHtml(item.probability)} / 100</span>
        <div class="confirm-toggle">
          <button data-action="set-item-state" data-id="${id}" data-state="yes" aria-label="${escapeHtml(item.fetish_name)}: 当たっている" aria-pressed="false">○</button>
          <button data-action="set-item-state" data-id="${id}" data-state="maybe" aria-label="${escapeHtml(item.fetish_name)}: 惜しい" aria-pressed="false">△</button>
          <button data-action="set-item-state" data-id="${id}" data-state="no" aria-label="${escapeHtml(item.fetish_name)}: 違う" aria-pressed="false">×</button>
        </div>
      </div>`;
    }).join('');
  }

  function renderProfile(profile, escapeHtml) {
    const section = document.getElementById('profile-section');
    const list = document.getElementById('profile-list');
    if (!section || !list) return;
    if (profile && profile.length > 0) {
      list.innerHTML = profile.map(row => `<div class="profile-item">${escapeHtml(row.fetish_name)}<span>${escapeHtml(row.probability)} / 100</span></div>`).join('');
      section.classList.remove('hidden');
    } else {
      section.classList.add('hidden');
    }
  }

  function renderRelated(related, escapeHtml) {
    const section = document.getElementById('related-section');
    const tags = document.getElementById('related-tags');
    if (!section || !tags) return;
    if (related && related.length > 0) {
      tags.innerHTML = related.map(row => `<a class="related-tag" href="/fetish/${Number.parseInt(row.fetish_id, 10)}" target="_blank" rel="noopener">${escapeHtml(row.fetish_name)}</a>`).join('');
      section.classList.remove('hidden');
    } else {
      section.classList.add('hidden');
    }
  }

  function renderReasons(reasons, escapeHtml) {
    const section = document.getElementById('reasons-section');
    const list = document.getElementById('reasons-list');
    if (!section || !list) return;
    if (reasons && reasons.length) {
      const ansText = {1:'はい', 0.5:'どちらかといえばはい', '-0.5':'どちらかといえばいいえ', '-1':'いいえ'};
      list.innerHTML = reasons.map(row => `<div class="reason-item"><span>${escapeHtml(row.text)}</span><span class="ans-badge">${escapeHtml(ansText[row.ans] || row.ans)}</span></div>`).join('');
      section.classList.remove('hidden');
    } else {
      section.classList.add('hidden');
    }
  }

  function renderContrastiveReasons(reasons, runnerUp, escapeHtml) {
    const normalSection = document.getElementById('reasons-section');
    if (!normalSection) return;
    let section = document.getElementById('contrastive-reasons-section');
    if (!section) {
      section = document.createElement('section');
      section.id = 'contrastive-reasons-section';
      section.className = 'reasons-section hidden';
      section.setAttribute('aria-labelledby', 'contrastive-reasons-label');
      section.innerHTML = `
        <div class="reasons-label" id="contrastive-reasons-label"></div>
        <div id="contrastive-reasons-list"></div>`;
      normalSection.before(section);
    }
    const label = section.querySelector('#contrastive-reasons-label');
    const list = section.querySelector('#contrastive-reasons-list');
    const rows = (reasons || []).filter(row => row && row.text).slice(0, 3);
    if (!runnerUp || !rows.length) {
      if (list) list.innerHTML = '';
      section.classList.add('hidden');
      return;
    }
    if (label) {
      label.textContent = `対抗候補「${runnerUp.fetish_name}」との差になった回答`;
    }
    const ansText = {1:'はい', 0.5:'どちらかといえばはい', '-0.5':'どちらかといえばいいえ', '-1':'いいえ'};
    if (list) {
      list.innerHTML = rows.map(row => `<div class="reason-item"><span>${escapeHtml(row.text)}</span><span class="ans-badge">${escapeHtml(ansText[row.ans] || row.ans)}</span></div>`).join('');
    }
    section.classList.remove('hidden');
  }
  function renderCompoundReasons(data, escapeHtml) {
    const section = document.getElementById('compound-reasons-section');

    const list = document.getElementById('compound-reasons-list');
    if (!section || !list) return;
    const compound = data.compound || [];
    if (!compound.length) {
      list.innerHTML = '';
      section.classList.add('hidden');
      return;
    }
    const ansText = {1:'はい', 0.5:'どちらかといえばはい', '-0.5':'どちらかといえばいいえ', '-1':'いいえ'};
    const components = [
      {fetish_name: data.fetish_name, reasons: data.reasons || []},
      ...compound,
    ];
    list.innerHTML = components.map(item => {
      const reasons = (item.reasons || []).filter(row => row && row.text).slice(0, 3);
      const reasonHtml = reasons.length
        ? reasons.map(row => `<div class="compound-reason-row"><span>${escapeHtml(row.text)}</span><span class="ans-badge">${escapeHtml(ansText[row.ans] || row.ans)}</span></div>`).join('')
        : '<div class="compound-reason-empty">個別の決め手はまだ十分に絞れていません。</div>';
      return `<article class="compound-reason-card"><h3>${escapeHtml(item.fetish_name)}</h3>${reasonHtml}</article>`;
    }).join('');
    section.classList.remove('hidden');
  }


  function workReason(work, isCross, resultName, suppliedReason = '') {
    if (typeof work === 'object' && work !== null) {
      const supplied = work.reason || work.recommendation_reason || work.match_reason;
      if (supplied) return String(supplied);
    }
    if (suppliedReason) return String(suppliedReason);
    return isCross
      ? `${resultName || '今回の結果'}の組み合わせ要素を楽しめる作品です。`
      : `${resultName || '今回の結果'}との関連から選びました。`;
  }

  function workIdentity(work) {
    const item = (typeof work === 'object' && work !== null) ? work : {};
    return {
      workId: item.work_id || '',
      editionId: item.edition_id || '',
      title: item.title || String(work || ''),
    };
  }

  function recordWorkImpression(card, seen) {
    const workId = card.dataset.impressionWorkId || '';
    const editionId = card.dataset.impressionEditionId || '';
    const title = card.dataset.impressionTitle || '';
    const key = workId ? `work:${workId}:${editionId}` : `title:${title}`;
    if (seen.has(key)) return;
    seen.add(key);
    try {
      window.trackGameplayEvent('work_impression', {
        source: 'works',
        outcome: 'success',
        work_id: workId,
        edition_id: editionId,
      });
    } catch {
      // Metrics must never interfere with viewing recommendations.
    }
  }

  function trackVisibleWorkImpressions(container, seen) {
    if (!container || !seen || !window.trackGameplayEvent) return;
    const cards = [...container.querySelectorAll('.work-recommendation')];
    impressionObservers.get(container)?.disconnect();
    if (!('IntersectionObserver' in window)) {
      impressionObservers.delete(container);
      cards.forEach(card => recordWorkImpression(card, seen));
      return;
    }
    const observer = new window.IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (!entry.isIntersecting || entry.intersectionRatio < 0.5) return;
        recordWorkImpression(entry.target, seen);
        observer.unobserve(entry.target);
        delete entry.target.dataset.impressionObserved;
      });
    }, {threshold: 0.5});
    impressionObservers.set(container, observer);
    cards.forEach(card => {
      const workId = card.dataset.impressionWorkId || '';
      const editionId = card.dataset.impressionEditionId || '';
      const title = card.dataset.impressionTitle || '';
      const key = workId ? `work:${workId}:${editionId}` : `title:${title}`;
      if (seen.has(key) || card.dataset.impressionObserved === 'true') return;
      card.dataset.impressionObserved = 'true';
      observer.observe(card);
    });
  }

  function renderWorkRecommendation(item, helpers, featured = false) {
    const escapeHtml = helpers.escapeHtml || (value => String(value ?? ''));
    const tag = renderWorkTag(item.work, item.isCross ? 'cross' : '', helpers);
    const reason = workReason(item.work, item.isCross, helpers.resultName, item.reason);
    const identity = workIdentity(item.work);
    return `<article class="work-recommendation${featured ? ' featured' : ''}" data-impression-work-id="${escapeHtml(identity.workId)}" data-impression-edition-id="${escapeHtml(identity.editionId)}" data-impression-title="${escapeHtml(identity.title)}">${tag}<p>${escapeHtml(reason)}</p></article>`;
  }

  function renderWorks(data, helpers) {
    const worksSec = document.getElementById('works-section');
    const worksLabel = document.getElementById('works-label');
    const crossTagsEl = document.getElementById('cross-works-tags');
    const worksTagsEl = document.getElementById('works-tags');
    if (!worksSec || !worksLabel || !crossTagsEl || !worksTagsEl) return;
    const isCompound = data.compound && data.compound.length > 0;
    const hasCross = data.cross_works && data.cross_works.length > 0;
    const hasWorks = data.works && data.works.length > 0;
    if (hasCross || hasWorks) {
      worksLabel.textContent = isCompound ? 'この組み合わせが刺さる人へ' : 'おすすめ作品';
      const allWorks = [
        ...(data.cross_works || []).map(work => ({work, isCross: true})),
        ...(data.works || []).map(work => ({work, isCross: false})),
      ];
      allWorks.forEach((item, index) => {
        item.reason = data.work_recommendations?.[index]?.reason || '';
      });
      let seenImpressions = impressionSets.get(data);
      if (!seenImpressions) {
        seenImpressions = new Set();
        impressionSets.set(data, seenImpressions);
      }
      worksSec._workImpressionSeen = seenImpressions;
      const featured = allWorks.slice(0, 3);
      const remaining = allWorks.slice(3);
      crossTagsEl.innerHTML = `<div class="works-cross-label">今回の結果から選んだ${featured.length}作品</div>`
        + featured.map(item => renderWorkRecommendation(item, helpers, true)).join('');
      worksTagsEl.innerHTML = remaining.length
        ? `<button class="works-more-toggle" data-action="toggle-more-works" aria-expanded="false">ほか${remaining.length}作品を見る</button><div class="works-more hidden">${remaining.map(item => renderWorkRecommendation(item, helpers)).join('')}</div>`
        : '';
      worksSec.classList.remove('hidden');
    } else {
      worksSec.classList.add('hidden');
    }
  }


  function trackFeaturedWorks(data) {
    const seen = (data && typeof data === 'object') ? impressionSets.get(data) : null;
    const section = document.getElementById('works-section');
    if (!seen || !section || section.classList.contains('hidden')) return;
    trackVisibleWorkImpressions(document.getElementById('cross-works-tags'), seen);
  }

  function toggleMoreWorks(button) {
    const more = button?.nextElementSibling;
    if (!more) return;
    const expanded = button.getAttribute('aria-expanded') === 'true';
    button.setAttribute('aria-expanded', String(!expanded));
    more.classList.toggle('hidden', expanded);
    if (!expanded) {
      const worksSection = button.closest('#works-section');
      trackVisibleWorkImpressions(more, worksSection?._workImpressionSeen);
    }
    button.textContent = expanded ? `ほか${more.children.length}作品を見る` : 'おすすめ作品を閉じる';
  }
  function toggleResultDetails(button) {
    const panel = document.getElementById("result-details");
    if (!panel || !button) return;
    const expanded = button.getAttribute("aria-expanded") === "true";
    button.setAttribute("aria-expanded", String(!expanded));
    button.textContent = expanded ? "結果を詳しく見る" : "詳細を閉じる";
    panel.classList.toggle("hidden", expanded);
    if (!expanded) trackFeaturedWorks(window._guessData);
  }

  function toggleResultActions(button) {
    const panel = document.getElementById("result-more-actions");
    if (!panel || !button) return;
    const expanded = button.getAttribute("aria-expanded") === "true";
    button.setAttribute("aria-expanded", String(!expanded));
    button.textContent = expanded ? "もう一度遊ぶ" : "閉じる";
    panel.classList.toggle("hidden", expanded);
  }


  return {
    setText,
    renderWorkTag,
    showScreen,
    showToast,
    renderGuess,
    trackFeaturedWorks,
    toggleMoreWorks,
    toggleResultDetails,
    toggleResultActions,
    renderContrastiveReasons,
    renderCompoundReasons,
    renderWorks,
    renderResultDrama,
  };
})();
