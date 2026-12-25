window.HekiShare = (() => {
  let diagnosedName = '';
  let cachedPayload = null;
  let cachedPayloadKey = '';
  let pendingPayloadKey = '';

  function setDiagnosedName(value) {
    diagnosedName = value || '';
  }

  function trackShareEvent(eventName, options = {}) {
    const payload = {
      event_name: eventName,
      result_name: options.resultName || diagnosedName || '',
      channel: options.channel || '',
      success: Object.prototype.hasOwnProperty.call(options, 'success') ? options.success : null,
      work_title: options.workTitle || '',
      work_id: options.workId || '',
      edition_id: options.editionId || '',
      page: options.page || '',
    };
    try {
      fetch('/api/share_event', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(payload),
        keepalive: true,
      }).catch(() => {});
    } catch (error) {
      // Share tracking must never block the share flow.
    }
  }

  function resultTitle(probability) {
    return 'あなたの『癖』は……';
  }

  function resultRarity(probability) {
    return 'AI観測ログ';
  }

  function buildShareText(name, probability, guessData = {}) {
    const result = name ? `『${name}』` : '診断結果';
    const provisional = guessData.provisional === true ? '（暫定）' : '';
    const score = probability !== '' && probability != null
      ? `\n候補スコア ${probability} / 100（正解の確率ではありません。）`
      : '';
    return `私の推理結果${provisional}：${result}${score}\nあなたなら、何を見抜かれる？`;
  }

  function legacyShareUrl(name, probability, desc, provisional = false) {
    const shareUrl = new URL('/r', window.location.origin);
    shareUrl.searchParams.set('f', name);
    if (probability !== '') shareUrl.searchParams.set('p', probability);
    if (desc) shareUrl.searchParams.set('d', desc);
    if (provisional) shareUrl.searchParams.set('provisional', '1');
    return shareUrl.toString();
  }

  async function createShortShareUrl(name, probability, desc, provisional) {
    try {
      const res = await fetch('/api/share_link', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({name, probability, desc}),
      });
      if (!res.ok) return '';
      const data = await res.json();
      if (!data.share_url || Boolean(data.result?.provisional) !== provisional) return '';
      return new URL(data.share_url, window.location.origin).toString();
    } catch (error) {
      return '';
    }
  }

  function shareInputs(name = diagnosedName) {
    const guessData = window._guessData || {};
    const probability = guessData.probability ?? '';
    const desc = [guessData.fetish_desc, ...(guessData.compound || []).map(item => item.fetish_desc)].filter(Boolean).join('\n').slice(0, 120);
    return {guessData, probability, desc, name: name || diagnosedName || '', provisional: guessData.provisional === true, historyReplay: guessData._historyReplay === true};
  }

  function payloadKey(inputs) {
    return [inputs.name, inputs.probability, inputs.desc, inputs.provisional, inputs.historyReplay].join('\u001f');
  }

  function buildPayload(inputs, url) {
    const opening = buildShareText(inputs.name, inputs.probability, inputs.guessData);
    return {
      guessData: inputs.guessData,
      probability: inputs.probability,
      url,
      text: `${opening}\n#へきネイター`,
    };
  }

  function prepareSharePayload(name = diagnosedName) {
    const inputs = shareInputs(name);
    const key = payloadKey(inputs);
    if (!cachedPayload || cachedPayloadKey !== key) {
      cachedPayload = buildPayload(inputs, legacyShareUrl(inputs.name, inputs.probability, inputs.desc, inputs.provisional));
      cachedPayloadKey = key;
    }
    if (!inputs.historyReplay && pendingPayloadKey !== key) {
      pendingPayloadKey = key;
      createShortShareUrl(inputs.name, inputs.probability, inputs.desc, inputs.provisional).then(shortUrl => {
        if (!shortUrl || cachedPayloadKey !== key) return;
        cachedPayload = buildPayload(inputs, shortUrl);
      }).catch(() => {});
    }
    return cachedPayload;
  }

  function sharePayloadImmediate(name = diagnosedName) {
    const inputs = shareInputs(name);
    if (cachedPayload && cachedPayloadKey === payloadKey(inputs)) return cachedPayload;
    return prepareSharePayload(name);
  }

  function openXShare(name = diagnosedName, trackButton = true) {
    const payload = sharePayloadImmediate(name);
    // With noopener, even a successful launch normally returns null. A click
    // is observable; whether X opened or a post was sent is not.
    let success = null;
    try {
      window.open(
        'https://twitter.com/intent/tweet?text=' + encodeURIComponent(payload.text) + '&url=' + encodeURIComponent(payload.url),
        '_blank',
        'noopener',
      );
    } catch {
      success = false;
    }
    if (trackButton) trackShareEvent('share_button_click', {resultName: name, channel: 'x', success});
    trackShareEvent('x_share_click', {resultName: name, channel: 'x', success});
    if (success === false) showShareOptions(payload, 'x-failure');
  }

  function shareResult(name = diagnosedName) {
    const payload = sharePayloadImmediate(name);
    trackShareEvent('share_button_click', {resultName: name, channel: 'button', success: true});
    if (typeof navigator.share === 'function') {
      const onFailure = error => {
        // Cancellation is a valid user decision, not an error or consent to
        // open a second dialog.
        if (error?.name === 'AbortError') return;
        trackShareEvent('web_share_failure', {resultName: name, channel: 'web_share', success: false});
        showShareOptions(payload, 'native-failure');
      };
      try {
        Promise.resolve(navigator.share({title: `魔人の推理結果${payload.guessData.provisional === true ? '（暫定）' : ''} 『${name || '???'}』`, text: payload.text, url: payload.url}))
          .then(() => trackShareEvent('web_share_success', {resultName: name, channel: 'web_share', success: true}))
          .catch(onFailure);
      } catch (error) {
        onFailure(error);
      }
      return;
    }
    showShareOptions(payload);
  }

  function showShareOptions(payload, state = 'choose') {
    const descriptions = {
      choose: 'Xで共有するか、下のテキストをコピーしてください。',
      'native-failure': '端末の共有画面を利用できませんでした。Xで共有するか、テキストをコピーできます。',
      'x-failure': 'Xの共有画面を開けませんでした。テキストをコピーして手動で共有できます。',
    };
    const description = document.getElementById('share-fallback-desc');
    if (description) description.textContent = descriptions[state] + ' リンクを知っている人は診断結果を閲覧できます。';
    showFallbackText(`${payload.text}\n${payload.url}`);
  }

  function copyFallbackText() {
    const textarea = document.getElementById("share-fallback-text");
    if (!textarea) return;
    const text = textarea.value;
    if (navigator.clipboard) {
      navigator.clipboard.writeText(text)
        .then(() => {
          window.closeModal?.("modal-share-fallback");
          showToast("クリップボードにコピーしました", "#27ae60");
          trackShareEvent("copy_success", {resultName: diagnosedName, channel: "clipboard", success: true});
        })
        .catch(() => {
          textarea.focus();
          textarea.select();
          trackShareEvent("copy_failure", {resultName: diagnosedName, channel: "clipboard", success: false});
        });
      return;
    }
    textarea.focus();
    textarea.select();
    showToast("共有テキストを選択しました", "#1a4a8a");
  }

  function showFallbackText(text) {
    const textarea = document.getElementById("share-fallback-text");
    if (!textarea) {
      showToast("この環境では共有テキストを表示できません", "#c0392b");
      return;
    }
    textarea.value = text;
    if (window.openModal) openModal("modal-share-fallback");
    else document.getElementById("modal-share-fallback")?.classList.remove("hidden");
  }

document.addEventListener('click', event => {
  const link = event.target.closest('a[data-work-title]');
  if (!link) return;
  window.trackGameplayEvent?.('work_click', {
    source: 'works',
    outcome: 'success',
    work_id: link.dataset.workId || '',
    edition_id: link.dataset.editionId || '',
  });
  window.HekiShare.trackShareEvent('work_click', {
    resultName: link.dataset.resultName || diagnosedName || '',
    channel: link.dataset.workChannel || 'work',
    success: true,
    workTitle: link.dataset.workTitle || link.textContent || '',
    workId: link.dataset.workId || '',
    editionId: link.dataset.editionId || '',
    page: link.dataset.workPage || '',
  });
}, {capture: true});

  return {
    buildShareText,
    resultTitle,
    resultRarity,
    setDiagnosedName,
    prepareSharePayload,
    sharePayloadImmediate,
    shareResult,
    openXShare,
    trackShareEvent,
    legacyShareUrl,
    copyFallbackText,
  };
})();

window.setDiagnosedName = value => window.HekiShare.setDiagnosedName(value);
window._buildShareText = (name, prob, guessData) => window.HekiShare.buildShareText(name, prob, guessData);
window.shareResult = () => window.HekiShare.shareResult();
window.shareResultX = () => window.HekiShare.openXShare();
window.prepareSharePayload = () => window.HekiShare.prepareSharePayload();
window._trackShareEvent = (eventName, options) => window.HekiShare.trackShareEvent(eventName, options);

window._resultTitle = prob => window.HekiShare.resultTitle(prob);
window._resultRarity = prob => window.HekiShare.resultRarity(prob);
