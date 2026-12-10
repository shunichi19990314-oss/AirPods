(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const state = {
    ready: false,
    status: null,
    devices: [],
    filter: 'candidates',
    selectedAddress: null,
    hasScanned: false,
    scanning: false,
    progressTimer: null,
    scanStartedAt: 0,
    scanDuration: 12
  };

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, (character) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    })[character]);
  }

  function iconMarkup(kind) {
    if (kind === 'warning') {
      return '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.5 21 20H3L12 3.5Z"/><path d="M12 9v4.8M12 17.2h.01"/></svg>';
    }
    if (kind === 'headphones') {
      return '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4.5 13v-1a7.5 7.5 0 0 1 15 0v1"/><path d="M4.5 13h3v6h-1a2 2 0 0 1-2-2v-4Zm15 0h-3v6h1a2 2 0 0 0 2-2v-4Z"/></svg>';
    }
    return '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.8" cy="10.8" r="6.3"/><path d="m15.4 15.4 4.2 4.2M10.8 7.8v6M7.8 10.8h6"/></svg>';
  }

  function setAdapterPill(kind, text) {
    const pill = $('adapterPill');
    pill.className = `adapter-pill ${kind}`;
    $('adapterPillText').textContent = text;
  }

  function renderSetup(status) {
    const setupPanel = $('setupPanel');
    if (status.ready) {
      setupPanel.hidden = true;
      return;
    }
    setupPanel.hidden = false;
    $('setupMessage').textContent = status.message || 'Bluetooth の状態を確認してください。';
    const steps = Array.isArray(status.setup) ? status.setup : [];
    $('setupSteps').innerHTML = steps.map((step) => `<li>${escapeHtml(step)}</li>`).join('');
  }

  function renderStatus(status) {
    state.status = status;
    state.ready = Boolean(status.ready);
    $('platformPill').innerHTML = `<span class="platform-dot"></span> ${escapeHtml(status.platform || 'Linux')} · ${escapeHtml(status.architecture || '--')}`;
    $('footerPlatform').textContent = `${status.platform || 'Linux'} ${status.architecture || ''}`.trim();
    if (status.version) $('versionLabel').textContent = `v${status.version}`;

    if (status.ready) {
      setAdapterPill('ready', 'Bluetooth 準備完了');
    } else if (status.reason === 'missing_bluetoothctl') {
      setAdapterPill('error', 'BlueZ 未設定');
    } else if (status.reason === 'no_adapter') {
      setAdapterPill('off', 'アダプター未検出');
    } else {
      setAdapterPill('off', 'Bluetooth を確認');
    }
    $('scanButton').disabled = !state.ready || state.scanning;
    renderSetup(status);

    if (!state.hasScanned && !state.scanning) {
      if (status.ready) {
        renderEmpty('スキャンして近くの情報を確認', 'AirPods をケースに入れ、必要に応じてペアリングモードにしてからスキャンしてください。', 'scan');
      } else {
        renderEmpty('Bluetooth の準備が必要です', status.message || 'アダプターと BlueZ の状態を確認してください。', 'warning');
      }
    }
  }

  async function refreshStatus() {
    const button = $('refreshStatusButton');
    if (button) button.disabled = true;
    setAdapterPill('checking', '状態を確認中');
    try {
      const response = await fetch('/api/status', { headers: { 'Accept': 'application/json' }, cache: 'no-store' });
      if (!response.ok) throw new Error('status_unavailable');
      renderStatus(await response.json());
    } catch (_error) {
      renderStatus({
        ready: false,
        reason: 'server_unavailable',
        platform: 'Linux',
        architecture: '--',
        message: 'ローカルアプリに接続できません。起動中のサーバーを確認してください。',
        setup: ['アプリを起動した端末上で開いていることを確認', '端末から python3 run.py を再実行']
      });
    } finally {
      if (button) button.disabled = false;
    }
  }

  function renderEmpty(title, description, kind = 'search', showScan = false) {
    const results = $('results');
    results.innerHTML = `
      <div class="empty-state ${state.hasScanned ? 'device-empty' : ''}">
        <span class="empty-icon">${iconMarkup(kind)}</span>
        <strong>${escapeHtml(title)}</strong>
        <span>${escapeHtml(description)}</span>
        ${showScan && state.ready ? '<button class="empty-action" type="button" data-action="scan">もう一度スキャンする <span aria-hidden="true">→</span></button>' : ''}
      </div>`;
  }

  function formatRssi(value) {
    if (typeof value !== 'number' || !Number.isFinite(value)) return '電波強度 —';
    return `電波強度 ${value} dBm`;
  }

  function deviceIcon() {
    return '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7.4 4.5c-1.5 0-2.4 1.2-2.4 2.8v2.2c0 1.1.6 1.8 1.5 1.8s1.2-.6 1.2-1.5v-.8m8.9-4.5c1.5 0 2.4 1.2 2.4 2.8v2.2c0 1.1-.6 1.8-1.5 1.8s-1.2-.6-1.2-1.5v-.8M6.5 12.7v5m11-5v5"/></svg>';
  }

  function renderCheckList(device) {
    return (device.checks || []).map((check) => `
      <li class="check-item ${check.observed ? 'observed' : ''}">
        <span class="check-mark">${check.observed ? '✓' : '–'}</span>
        <span>${escapeHtml(check.label)}<small>${escapeHtml(check.note)}</small></span>
      </li>`).join('');
  }

  function renderDevice(device) {
    const expanded = device.address === state.selectedAddress;
    const chips = [];
    if (device.candidate) chips.push('<span class="candidate-chip">AirPods 名</span>');
    if (device.has_apple_manufacturer_id) chips.push('<span class="apple-chip">Apple ID</span>');
    const rssi = formatRssi(device.rssi);
    const uuidCount = Array.isArray(device.uuids) ? device.uuids.length : 0;
    const meta = [device.masked_address || 'MAC —', rssi, `${uuidCount} サービス`]
      .map(escapeHtml)
      .join('<span class="meta-separator">·</span>');

    return `
      <article class="device-entry ${expanded ? 'expanded' : ''}">
        <button class="device-row" type="button" data-address="${escapeHtml(device.address)}" aria-expanded="${expanded}" aria-label="${escapeHtml(device.name)} の詳細を${expanded ? '閉じる' : '表示する'}">
          <span class="device-icon">${deviceIcon()}</span>
          <span class="device-meta">
            <span class="device-titleline"><strong>${escapeHtml(device.name)}</strong>${chips.join('')}</span>
            <p>${meta}</p>
          </span>
          <span class="device-verdict"><i></i>未検証</span>
          <span class="device-chevron" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg></span>
        </button>
        ${expanded ? `
          <div class="device-detail">
            <div class="detail-verdict">
              <span class="detail-label">真贋判定</span>
              <strong>未検証</strong>
              <p>${escapeHtml(device.summary || 'Bluetooth の公開情報だけでは純正かどうか確認できません。')}</p>
            </div>
            <ul class="check-list">${renderCheckList(device)}</ul>
          </div>` : ''}
      </article>`;
  }

  function renderDevices() {
    const candidates = state.devices.filter((device) => device.candidate);
    const visible = state.filter === 'candidates' ? candidates : state.devices;
    $('candidateCount').textContent = String(candidates.length);
    $('allCount').textContent = String(state.devices.length);
    $('resultCount').textContent = String(state.devices.length);
    $('resultSummary').hidden = !state.hasScanned;
    $('resultsFooter').hidden = !state.hasScanned || state.devices.length === 0;
    $('resultsSubtitle').textContent = state.hasScanned
      ? `${candidates.length} 台の AirPods 表示名候補 · ${state.devices.length} 台のデバイスを確認しました。`
      : '周辺のデバイスを検出して、公開情報を確認します。';

    if (state.filter === 'candidates') {
      $('candidateTab').classList.add('active');
      $('candidateTab').setAttribute('aria-selected', 'true');
      $('allTab').classList.remove('active');
      $('allTab').setAttribute('aria-selected', 'false');
    } else {
      $('allTab').classList.add('active');
      $('allTab').setAttribute('aria-selected', 'true');
      $('candidateTab').classList.remove('active');
      $('candidateTab').setAttribute('aria-selected', 'false');
    }

    if (visible.length === 0) {
      if (state.filter === 'candidates') {
        renderEmpty('AirPods の表示名候補は見つかりませんでした', '近くに置き、ケースを開いて必要ならペアリングモードにして再スキャンしてください。表示名が異なる機器は「周辺すべて」に表示されます。', 'headphones', true);
      } else {
        renderEmpty('近くの Bluetooth デバイスは見つかりませんでした', '機器を近くに置き、Bluetooth をオンにしてからもう一度お試しください。', 'search', true);
      }
      $('results').setAttribute('aria-busy', 'false');
      return;
    }

    if (state.selectedAddress && !visible.some((device) => device.address === state.selectedAddress)) {
      state.selectedAddress = null;
    }
    $('results').innerHTML = `<div class="device-list">${visible.map(renderDevice).join('')}</div>`;
    $('results').setAttribute('aria-busy', 'false');
  }

  function setFilter(filter) {
    state.filter = filter;
    if (!state.hasScanned) return;
    state.selectedAddress = null;
    renderDevices();
  }

  function setProgress(percent, remaining) {
    const bounded = Math.max(0, Math.min(100, Math.round(percent)));
    $('progressBar').value = bounded;
    $('progressBar').setAttribute('aria-valuenow', String(bounded));
    $('progressSeconds').textContent = `${Math.max(0, remaining)} 秒`;
    if (bounded > 75) $('progressMessage').textContent = '広告情報を整理しています';
    else if (bounded > 35) $('progressMessage').textContent = 'Bluetooth デバイスを検出しています';
  }

  function startProgress() {
    state.scanning = true;
    state.scanStartedAt = Date.now();
    $('scanButton').disabled = true;
    $('quitButton').disabled = true;
    $('scanButtonText').textContent = 'スキャン中…';
    $('scanProgress').hidden = false;
    $('scanError').hidden = true;
    $('results').setAttribute('aria-busy', 'true');
    if (!state.hasScanned) {
      renderEmpty('周辺のデバイスをスキャン中', 'Bluetooth 広告を読み取っています。スキャン完了までこのページを開いたままにしてください。');
    }
    setProgress(0, state.scanDuration);
    state.progressTimer = window.setInterval(() => {
      const elapsed = (Date.now() - state.scanStartedAt) / 1000;
      const percent = Math.min(96, elapsed / state.scanDuration * 100);
      setProgress(percent, Math.ceil(Math.max(0, state.scanDuration - elapsed)));
    }, 120);
  }

  function stopProgress() {
    state.scanning = false;
    if (state.progressTimer) window.clearInterval(state.progressTimer);
    state.progressTimer = null;
    $('scanProgress').hidden = true;
    $('scanButton').disabled = !state.ready;
    $('quitButton').disabled = false;
    $('scanButtonText').textContent = 'もう一度スキャン';
    $('results').setAttribute('aria-busy', 'false');
  }

  function showScanError(message) {
    const error = $('scanError');
    error.textContent = message;
    error.hidden = false;
  }

  async function startScan() {
    if (state.scanning || !state.ready) return;
    state.scanDuration = 12;
    startProgress();
    try {
      const response = await fetch('/api/scan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
        body: JSON.stringify({ seconds: state.scanDuration }),
        cache: 'no-store'
      });
      const payload = await response.json();
      if (!response.ok || !payload.ok) {
        if (payload.error === 'missing_bluetoothctl' || payload.error === 'no_adapter' || payload.error === 'adapter_off') {
          renderStatus({ ...state.status, ready: false, reason: payload.error, message: payload.message, setup: payload.setup || [] });
        }
        throw new Error(payload.message || 'スキャンに失敗しました。Bluetooth サービスの状態を確認してください。');
      }
      state.devices = Array.isArray(payload.devices) ? payload.devices : [];
      state.hasScanned = true;
      state.selectedAddress = null;
      state.filter = 'candidates';
      $('resultTimestamp').textContent = `スキャン ${new Date().toLocaleTimeString('ja-JP', { hour: '2-digit', minute: '2-digit' })}`;
      renderDevices();
    } catch (error) {
      showScanError(error instanceof Error ? error.message : 'スキャンを完了できませんでした。');
      if (!state.hasScanned) renderEmpty('スキャンを完了できませんでした', 'Bluetooth の設定を確認し、準備ができたらもう一度お試しください。', 'warning', true);
    } finally {
      stopProgress();
    }
  }

  $('scanButton').addEventListener('click', startScan);
  $('refreshStatusButton').addEventListener('click', refreshStatus);
  $('quitButton').addEventListener('click', async () => {
    if (!window.confirm('ローカルアプリを終了しますか？')) return;
    $('quitButton').disabled = true;
    try {
      const response = await fetch('/api/shutdown', { method: 'POST', cache: 'no-store' });
      if (!response.ok) throw new Error('shutdown_failed');
      state.ready = false;
      $('scanButton').disabled = true;
      $('scanButtonText').textContent = 'アプリ終了';
      setAdapterPill('off', 'アプリ終了');
      renderEmpty('AirPods Check を終了しました', 'このタブを閉じてください。次回はアプリランチャーから起動できます。', 'warning');
      $('setupPanel').hidden = true;
    } catch (_error) {
      $('quitButton').disabled = false;
      showScanError('終了できませんでした。アプリが起動中か確認してください。');
    }
  });
  $('candidateTab').addEventListener('click', () => setFilter('candidates'));
  $('allTab').addEventListener('click', () => setFilter('all'));

  $('results').addEventListener('click', (event) => {
    const action = event.target.closest('[data-action="scan"]');
    if (action) {
      startScan();
      return;
    }
    const row = event.target.closest('[data-address]');
    if (!row) return;
    const address = row.dataset.address;
    state.selectedAddress = state.selectedAddress === address ? null : address;
    renderDevices();
  });

  if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => navigator.serviceWorker.register('/sw.js').catch(() => {}));
  }

  refreshStatus();
})();
