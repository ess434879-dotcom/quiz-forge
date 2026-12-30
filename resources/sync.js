(function () {
  'use strict';

  var CFG = window.QUIZ_SYNC_CONFIG || {};
  var API_BASE = (CFG.apiBase || '').replace(/\/+$/, '');
  if (!API_BASE) return;

  var CODE_KEY = 'quiz_forge_sync_code_v1';
  var META_KEY = 'quiz_forge_sync_meta_v1';
  var INFO_KEY = 'quiz_forge_sync_info_v1';

  var origSetItem = Storage.prototype.setItem;
  var origGetItem = Storage.prototype.getItem;
  var isApplyingRemote = false;
  var isSyncing = false;
  var pendingDirty = false;
  var debounceTimer = null;
  var lastPullTs = 0;
  var revealCode = false;

  function safeGet(k) {
    try { return origGetItem.call(localStorage, k); } catch (e) { return null; }
  }
  function safeSet(k, v) {
    try { origSetItem.call(localStorage, k, v); } catch (e) {}
  }
  function safeParse(raw, fallback) {
    if (!raw) return fallback;
    try { return JSON.parse(raw); } catch (e) { return fallback; }
  }

  function getTrackedKeys() {
    var keys = [];
    if (Array.isArray(CFG.keys)) {
      for (var i = 0; i < CFG.keys.length; i++) {
        if (CFG.keys[i] && keys.indexOf(CFG.keys[i]) === -1) keys.push(CFG.keys[i]);
      }
    }
    if (window.QUIZ_CONFIG && window.QUIZ_CONFIG.storageKey && keys.indexOf(window.QUIZ_CONFIG.storageKey) === -1) {
      keys.push(window.QUIZ_CONFIG.storageKey);
    }
    if (typeof window.STORAGE_KEY === 'string' && window.STORAGE_KEY && keys.indexOf(window.STORAGE_KEY) === -1) {
      keys.push(window.STORAGE_KEY);
    }
    return keys;
  }

  function formatCode(raw) {
    var clean = String(raw || '').replace(/[^A-Za-z0-9]/g, '').toUpperCase().slice(0, 12);
    var parts = [];
    for (var i = 0; i < clean.length; i += 4) parts.push(clean.slice(i, i + 4));
    return parts.join('-');
  }

  function maskCode(code) {
    var f = formatCode(code);
    if (f.length >= 14) return f.slice(0, 4) + '-****-' + f.slice(-4);
    if (f.length >= 8) return f.slice(0, 4) + '-****';
    return f;
  }

  function getCode() {
    return formatCode(safeGet(CODE_KEY) || '');
  }
  function setCode(code) {
    if (code) safeSet(CODE_KEY, formatCode(code));
    else {
      try { localStorage.removeItem(CODE_KEY); } catch (e) {}
    }
  }

  function getMeta() {
    var m = safeParse(safeGet(META_KEY), {});
    return m && typeof m === 'object' ? m : {};
  }
  function setMeta(m) {
    safeSet(META_KEY, JSON.stringify(m || {}));
  }

  function getInfo() {
    var i = safeParse(safeGet(INFO_KEY), {});
    return i && typeof i === 'object' ? i : {};
  }
  function setInfo(patch) {
    var cur = getInfo();
    for (var k in patch) cur[k] = patch[k];
    safeSet(INFO_KEY, JSON.stringify(cur));
  }

  function recordLocalDiff(storageKey, oldRaw, newRaw) {
    var oldObj = safeParse(oldRaw, null);
    var newObj = safeParse(newRaw, null);
    if (!newObj || typeof newObj !== 'object') return;
    var meta = getMeta();
    var km = meta[storageKey] || {};
    var now = Date.now();

    // Track answer updates
    var oldAns = (oldObj && oldObj.answers && typeof oldObj.answers === 'object') ? oldObj.answers : {};
    var newAns = (newObj.answers && typeof newObj.answers === 'object') ? newObj.answers : {};
    km.answerTs = km.answerTs || {};
    for (var qid in newAns) {
      if (JSON.stringify(oldAns[qid]) !== JSON.stringify(newAns[qid])) {
        km.answerTs[qid] = now;
      }
    }

    // Track wrongs & favs additions / removals (LWW-Element-Set)
    var pairs = [['wrongs', 'wrongsOps'], ['favs', 'favsOps']];
    for (var p = 0; p < pairs.length; p++) {
      var field = pairs[p][0], opField = pairs[p][1];
      var oldSet = {}, newSet = {};
      var oArr = (oldObj && Array.isArray(oldObj[field])) ? oldObj[field] : [];
      var nArr = Array.isArray(newObj[field]) ? newObj[field] : [];
      for (var a = 0; a < oArr.length; a++) oldSet[String(oArr[a])] = true;
      for (var b = 0; b < nArr.length; b++) newSet[String(nArr[b])] = true;
      km[opField] = km[opField] || {};
      for (var k1 in newSet) {
        if (!oldSet[k1]) km[opField][k1] = { on: true, ts: now };
      }
      for (var k2 in oldSet) {
        if (!newSet[k2]) km[opField][k2] = { on: false, ts: now };
      }
    }

    meta[storageKey] = km;
    setMeta(meta);
  }

  function collectLocalPayload() {
    var keys = getTrackedKeys();
    var courses = {};
    for (var i = 0; i < keys.length; i++) {
      var k = keys[i];
      var parsed = safeParse(safeGet(k), null);
      if (parsed && typeof parsed === 'object') {
        courses[k] = parsed;
      }
    }
    return { courses: courses, meta: getMeta() };
  }

  function applyRemotePayload(courses, meta, forceOverwriteLocal) {
    var changedCurrent = false;
    var activeKey = (window.QUIZ_CONFIG && window.QUIZ_CONFIG.storageKey) || (typeof window.STORAGE_KEY === 'string' ? window.STORAGE_KEY : '');
    var keys = getTrackedKeys();

    isApplyingRemote = true;
    try {
      var applyKeys = {};
      for (var i = 0; i < keys.length; i++) applyKeys[keys[i]] = true;
      for (var rk in (courses || {})) applyKeys[rk] = true;

      for (var sk in applyKeys) {
        var remoteObj = courses && courses[sk];
        if (!remoteObj || typeof remoteObj !== 'object') {
          if (forceOverwriteLocal && safeGet(sk)) {
            localStorage.removeItem(sk);
            if (sk === activeKey || typeof window.renderHub === 'function') changedCurrent = true;
          }
          continue;
        }
        var oldRaw = safeGet(sk);
        var oldObj = safeParse(oldRaw, null);

        // Preserve each device's local theme & sound prefs when merging
        var toStore = Object.assign({}, remoteObj);
        if (!forceOverwriteLocal && oldObj && typeof oldObj === 'object') {
          if (oldObj.theme !== undefined) toStore.theme = oldObj.theme;
          if (oldObj.sound !== undefined) toStore.sound = oldObj.sound;
        }
        var newRaw = JSON.stringify(toStore);
        if (newRaw !== oldRaw) {
          safeSet(sk, newRaw);
          if (sk === activeKey || typeof window.renderHub === 'function') {
            changedCurrent = true;
          }
        }
      }
      if (meta && typeof meta === 'object') {
        setMeta(meta);
      }
    } finally {
      isApplyingRemote = false;
    }

    if (changedCurrent) {
      refreshActivePageUI(forceOverwriteLocal);
    }
    return changedCurrent;
  }

  function refreshActivePageUI(force) {
    try {
      if (typeof window.renderHub === 'function') {
        window.renderHub();
        return;
      }
      var tag = document.activeElement && document.activeElement.tagName;
      if (!force && (tag === 'INPUT' || tag === 'TEXTAREA')) {
        return;
      }
      if (typeof window.onQuizSyncReload === 'function') {
        window.onQuizSyncReload();
        return;
      }
      if (typeof window.loadState === 'function' && typeof window.render === 'function') {
        window.loadState();
        window.render();
      }
    } catch (e) {}
  }

  function apiPost(endpoint, body, extraOpts) {
    var opts = Object.assign({
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {})
    }, extraOpts || {});
    return fetch(API_BASE + endpoint, opts).then(function (res) {
      return res.json().catch(function () { return { ok: false, error: 'HTTP ' + res.status }; }).then(function (data) {
        if (!res.ok || !data.ok) {
          var err = new Error(data.error || ('同步失败（HTTP ' + res.status + '）'));
          err.status = res.status;
          throw err;
        }
        return data;
      });
    });
  }

  function formatTime(ts) {
    if (!ts) return '尚未同步';
    var d = new Date(ts);
    var p = function (n) { return String(n).padStart(2, '0'); };
    return p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
  }

  function showToast(msg, isErr) {
    var el = document.getElementById('qzSyncToast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'qzSyncToast';
      el.className = 'qz-sync-toast';
      document.body.appendChild(el);
    }
    el.textContent = msg;
    el.className = 'qz-sync-toast show' + (isErr ? ' err' : '');
    clearTimeout(el._t);
    el._t = setTimeout(function () { el.classList.remove('show'); }, 2800);
  }

  function updateButtonUI(statusText, stateCls) {
    var btn = document.getElementById('qzSyncBtn');
    if (!btn) return;
    var code = getCode();
    btn.className = 'btn qz-sync-btn ' + (stateCls || (code ? 'bound' : ''));
    if (statusText) {
      btn.innerHTML = statusText;
    } else if (code) {
      btn.innerHTML = '<span class="qz-sync-dot"></span>云同步';
    } else {
      btn.innerHTML = '☁ 云同步';
    }
    renderModalBody();
  }

  function performSync(mode, silent) {
    var code = getCode();
    if (!code || isSyncing) return Promise.resolve(false);
    isSyncing = true;
    pendingDirty = false;
    updateButtonUI('<span class="qz-sync-dot busy"></span>同步中', 'bound');

    var payload = collectLocalPayload();
    return apiPost('/push', {
      code: code,
      courses: payload.courses,
      meta: payload.meta,
      mode: mode || 'merge'
    }).then(function (res) {
      lastPullTs = Date.now();
      var changed = applyRemotePayload(res.courses, res.meta, false);
      setInfo({ revision: res.revision, updatedAt: res.updatedAt, lastSyncAt: Date.now(), lastErr: '' });
      updateButtonUI('<span class="qz-sync-dot"></span>云同步', 'bound');
      if (!silent) {
        showToast(mode === 'overwrite' ? '已用本机进度覆盖云端' : (changed ? '同步完成，已合并最新进度' : '已是最新进度'));
      }
      return true;
    }).catch(function (err) {
      setInfo({ lastErr: err.message || '网络异常' });
      updateButtonUI('<span class="qz-sync-dot err"></span>待同步', 'bound');
      if (!silent) showToast(err.message || '同步失败，请检查网络', true);
      return false;
    }).finally(function () {
      isSyncing = false;
      if (pendingDirty) scheduleAutoSync(1200);
    });
  }

  function scheduleAutoSync(delayMs) {
    if (!getCode()) return;
    pendingDirty = true;
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(function () {
      performSync('merge', true);
    }, delayMs || 1800);
  }

  function flushOnLeave() {
    var code = getCode();
    if (!code || !pendingDirty) return;
    pendingDirty = false;
    var payload = collectLocalPayload();
    try {
      fetch(API_BASE + '/push', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code: code, courses: payload.courses, meta: payload.meta, mode: 'merge' }),
        keepalive: true
      });
    } catch (e) {}
  }

  function createNewCode() {
    var btn = document.getElementById('qzCreateCodeBtn');
    if (btn) { btn.disabled = true; btn.textContent = '生成中...'; }
    var payload = collectLocalPayload();
    apiPost('/create', { courses: payload.courses, meta: payload.meta }).then(function (res) {
      setCode(res.code);
      revealCode = true;
      setInfo({ revision: res.revision, updatedAt: res.updatedAt, lastSyncAt: Date.now(), lastErr: '' });
      updateButtonUI();
      showToast('专属同步码已生成并上传本机进度');
    }).catch(function (err) {
      showToast(err.message || '生成失败，请检查网络', true);
      if (btn) { btn.disabled = false; btn.textContent = '✨ 生成我的专属同步码'; }
    });
  }

  function bindExistingCode(rawCode, fromLink) {
    var formatted = formatCode(rawCode);
    if (formatted.replace(/-/g, '').length < 8) {
      showToast('请输入完整的同步码（如 XXXX-XXXX-XXXX）', true);
      return;
    }
    var btn = document.getElementById('qzBindCodeBtn');
    if (btn) { btn.disabled = true; btn.textContent = '校验并合并中...'; }

    // 1. Verify code exists first so typos never silently create empty vaults
    apiPost('/pull', { code: formatted }).then(function () {
      setCode(formatted);
      // 2. Immediately merge local + cloud and pull unified state
      return performSync('merge', true);
    }).then(function (ok) {
      if (ok) {
        revealCode = false;
        updateButtonUI();
        showToast(fromLink ? '已通过链接自动绑定并合并云端进度' : '绑定成功！已自动合并本机与云端进度');
      }
    }).catch(function (err) {
      showToast(err.message || '绑定失败', true);
      if (btn) { btn.disabled = false; btn.textContent = '绑定并合并'; }
    });
  }

  function pullOverwriteLocal() {
    var code = getCode();
    if (!code) return;
    if (!window.confirm('确定用云端数据直接覆盖本机当前所有进度吗？本机未同步的改动将被替换。')) return;
    apiPost('/pull', { code: code }).then(function (res) {
      applyRemotePayload(res.courses, res.meta, true);
      setInfo({ revision: res.revision, updatedAt: res.updatedAt, lastSyncAt: Date.now(), lastErr: '' });
      updateButtonUI();
      showToast('已用云端进度覆盖本机');
    }).catch(function (err) {
      showToast(err.message || '拉取失败', true);
    });
  }

  function pushOverwriteCloud() {
    if (!window.confirm('确定用本机当前进度完全覆盖云端吗？（适用于您刚刚手动重置了某科进度，想同步清空云端时）')) return;
    performSync('overwrite', false);
  }

  function unbindDevice() {
    if (!window.confirm('确定解除本机的同步绑定吗？（本机已有刷题进度会完整保留，不会删除）')) return;
    setCode('');
    setInfo({ lastErr: '' });
    revealCode = false;
    updateButtonUI();
    showToast('已解除本机云同步绑定');
  }

  function buildBindLink(code) {
    var base = CFG.hubUrl ? new URL(CFG.hubUrl, window.location.href).href : (window.location.origin + '/');
    var u = new URL(base);
    u.searchParams.set('sync', formatCode(code));
    return u.toString();
  }

  function openManualSyncCopy(text, title) {
    var bd = document.getElementById('qzSyncManualCopy');
    if (!bd) {
      bd = document.createElement('div');
      bd.id = 'qzSyncManualCopy';
      bd.style.cssText = 'position:fixed;inset:0;background:rgba(15,23,42,.55);display:flex;align-items:center;justify-content:center;padding:16px;z-index:10050;';
      bd.innerHTML = '<div style="background:var(--card,#fff);color:var(--ink,#0f172a);border-radius:16px;max-width:460px;width:100%;padding:18px;box-shadow:0 20px 50px rgba(0,0,0,.25);display:flex;flex-direction:column;gap:10px;font-family:inherit;">'
        + '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;"><strong id="qzSyncMcTitle" style="font-size:15px;"></strong><button type="button" id="qzSyncMcClose" style="border:1px solid var(--line,#cbd5e1);background:transparent;color:inherit;border-radius:8px;padding:4px 10px;cursor:pointer;">关闭</button></div>'
        + '<div style="font-size:12px;color:var(--muted,#64748b);">当前环境限制自动复制，请长按或按 Ctrl+C 手动复制：</div>'
        + '<textarea id="qzSyncMcTa" readonly style="width:100%;min-height:84px;padding:10px;border-radius:10px;border:1px solid var(--line,#cbd5e1);background:var(--surface,#f8fafc);color:inherit;font:13px/1.5 ui-monospace,Consolas,monospace;box-sizing:border-box;word-break:break-all;-webkit-user-select:text;user-select:text;"></textarea>'
        + '<div style="display:flex;justify-content:flex-end;gap:8px;"><button type="button" id="qzSyncMcSel" style="border:1px solid var(--line,#cbd5e1);background:transparent;color:inherit;border-radius:8px;padding:6px 12px;cursor:pointer;">全选</button><button type="button" id="qzSyncMcOk" style="border:none;background:#2563eb;color:#fff;border-radius:8px;padding:6px 14px;cursor:pointer;">完成</button></div>'
        + '</div>';
      var hide = function () { bd.style.display = 'none'; };
      bd.addEventListener('click', function (e) { if (e.target === bd) hide(); });
      bd.querySelector('#qzSyncMcClose').addEventListener('click', hide);
      bd.querySelector('#qzSyncMcOk').addEventListener('click', hide);
      bd.querySelector('#qzSyncMcSel').addEventListener('click', function () {
        var ta = bd.querySelector('#qzSyncMcTa');
        ta.focus(); ta.select();
        try { ta.setSelectionRange(0, ta.value.length); } catch (e) {}
      });
      document.body.appendChild(bd);
    }
    bd.querySelector('#qzSyncMcTitle').textContent = title || '手动复制';
    var ta = bd.querySelector('#qzSyncMcTa');
    ta.value = text;
    bd.style.display = 'flex';
    setTimeout(function () {
      try { ta.focus({ preventScroll: true }); } catch (e) { ta.focus(); }
      ta.select();
      try { ta.setSelectionRange(0, ta.value.length); } catch (e) {}
    }, 0);
  }

  function copyText(text, okMsg) {
    if (navigator.clipboard && window.isSecureContext && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { showToast(okMsg); }).catch(function () { fallbackCopy(text, okMsg); });
    } else {
      fallbackCopy(text, okMsg);
    }
  }

  function fallbackCopy(text, okMsg) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0;font-size:16px;';
    document.body.appendChild(ta);
    try { ta.focus({ preventScroll: true }); } catch (e) { try { ta.focus(); } catch (_) {} }
    ta.select();
    try { ta.setSelectionRange(0, text.length); } catch (e) {}
    var ok = false;
    try { ok = !!document.execCommand('copy'); } catch (e) { ok = false; }
    document.body.removeChild(ta);
    if (ok) {
      showToast(okMsg);
    } else {
      showToast('自动复制受限，已打开手动复制框', true);
      openManualSyncCopy(text, okMsg ? '手动复制内容' : '手动复制');
    }
  }

  function injectStyles() {
    if (document.getElementById('qzSyncStyle')) return;
    var style = document.createElement('style');
    style.id = 'qzSyncStyle';
    style.textContent = [
      '.qz-sync-btn{display:inline-flex;align-items:center;gap:5px;white-space:nowrap;flex-shrink:0}',
      '.qz-sync-btn.bound{border-color:rgba(22,163,74,.45);color:var(--green,#16a34a)}',
      '.qz-sync-dot{width:7px;height:7px;border-radius:50%;background:var(--green,#16a34a);display:inline-block;flex-shrink:0}',
      '.qz-sync-dot.busy{background:var(--amber,#d97706);animation:qzPulse 1s infinite}',
      '.qz-sync-dot.err{background:var(--red,#dc2626)}',
      '@keyframes qzPulse{0%,100%{opacity:1}50%{opacity:.35}}',
      '.qz-topbar-actions{display:inline-flex;align-items:center;gap:8px;flex-shrink:0}',
      '.qz-sync-backdrop{position:fixed;inset:0;z-index:9999;background:rgba(15,23,42,.52);backdrop-filter:blur(3px);display:none;align-items:center;justify-content:center;padding:16px}',
      '.qz-sync-backdrop.open{display:flex}',
      '.qz-sync-card{width:100%;max-width:440px;background:var(--surface,#fff);color:var(--text,#141c2b);border:1px solid var(--border,#dfe5ef);border-radius:18px;box-shadow:0 20px 50px rgba(0,0,0,.22);overflow:hidden;font-family:inherit}',
      '.qz-sync-head{display:flex;align-items:center;justify-content:space-between;padding:15px 18px;border-bottom:1px solid var(--border,#dfe5ef)}',
      '.qz-sync-head h3{margin:0;font-size:16px;font-weight:800}',
      '.qz-sync-close{border:none;background:transparent;color:var(--text-muted,#5e6a7e);font-size:20px;line-height:1;cursor:pointer;padding:2px 6px;border-radius:6px}',
      '.qz-sync-close:hover{background:var(--surface-2,#f1f4f9)}',
      '.qz-sync-body{padding:18px;font-size:13.5px;line-height:1.55}',
      '.qz-sync-desc{margin:0 0 14px;color:var(--text-muted,#5e6a7e);font-size:13px}',
      '.qz-sync-primary{width:100%;border:none;background:var(--primary,#d1242f);color:#fff;font-weight:700;font-size:14px;padding:11px 16px;border-radius:11px;cursor:pointer;transition:opacity .15s}',
      '.qz-sync-primary:hover{opacity:.92}',
      '.qz-sync-primary:disabled{opacity:.6;cursor:wait}',
      '.qz-sync-div{display:flex;align-items:center;gap:10px;margin:16px 0;color:var(--text-muted,#5e6a7e);font-size:12px}',
      '.qz-sync-div::before,.qz-sync-div::after{content:"";flex:1;height:1px;background:var(--border,#dfe5ef)}',
      '.qz-sync-row{display:flex;gap:8px}',
      '.qz-sync-input{flex:1;min-width:0;border:1.5px solid var(--border,#dfe5ef);background:var(--surface-2,#f1f4f9);color:var(--text,#141c2b);border-radius:10px;padding:9px 12px;font-size:14px;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;letter-spacing:.08em;text-transform:uppercase;outline:none}',
      '.qz-sync-input:focus{border-color:var(--primary,#d1242f);background:var(--surface,#fff)}',
      '.qz-sync-codebox{background:var(--surface-2,#f1f4f9);border:1px solid var(--border,#dfe5ef);border-radius:12px;padding:14px;text-align:center;margin-bottom:12px}',
      '.qz-sync-codetext{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:21px;font-weight:800;letter-spacing:.1em;color:var(--text,#141c2b);word-break:break-all;margin-bottom:10px}',
      '.qz-sync-minirow{display:flex;flex-wrap:wrap;justify-content:center;gap:8px}',
      '.qz-sync-meta{display:flex;justify-content:space-between;align-items:center;font-size:12px;color:var(--text-muted,#5e6a7e);margin-bottom:14px;padding:0 2px}',
      '.qz-sync-actions{display:grid;grid-template-columns:1fr 1fr;gap:8px}',
      '.qz-sync-actions .qz-full{grid-column:1 / -1}',
      '.qz-sync-btn-sec{border:1px solid var(--border,#dfe5ef);background:var(--surface,#fff);color:var(--text,#141c2b);padding:8px 12px;border-radius:9px;font-size:12.5px;font-weight:600;cursor:pointer}',
      '.qz-sync-btn-sec:hover{border-color:var(--primary,#d1242f);color:var(--primary,#d1242f)}',
      '.qz-sync-btn-danger{border:1px solid rgba(220,38,38,.35);background:transparent;color:var(--red,#dc2626);padding:8px 12px;border-radius:9px;font-size:12.5px;font-weight:600;cursor:pointer}',
      '.qz-sync-btn-danger:hover{background:rgba(220,38,38,.08)}',
      '.qz-sync-err{margin-bottom:10px;padding:8px 10px;border-radius:8px;background:rgba(220,38,38,.09);color:var(--red,#dc2626);font-size:12px}',
      '.qz-sync-toast{position:fixed;left:50%;bottom:26px;transform:translateX(-50%) translateY(16px);opacity:0;pointer-events:none;z-index:10000;background:#141c2b;color:#fff;padding:9px 16px;border-radius:999px;font-size:13px;font-weight:600;box-shadow:0 8px 24px rgba(0,0,0,.22);transition:all .2s ease;max-width:90vw;text-align:center}',
      '.qz-sync-toast.show{opacity:1;transform:translateX(-50%) translateY(0)}',
      '.qz-sync-toast.err{background:#dc2626}'
    ].join('\n');
    document.head.appendChild(style);
  }

  function ensureModal() {
    if (document.getElementById('qzSyncBackdrop')) return;
    var wrap = document.createElement('div');
    wrap.id = 'qzSyncBackdrop';
    wrap.className = 'qz-sync-backdrop';
    wrap.innerHTML =
      '<div class="qz-sync-card" role="dialog" aria-modal="true" aria-label="多端云同步">' +
        '<div class="qz-sync-head">' +
          '<h3>☁ 多端云同步</h3>' +
          '<button type="button" class="qz-sync-close" id="qzSyncClose" title="关闭">×</button>' +
        '</div>' +
        '<div class="qz-sync-body" id="qzSyncBody"></div>' +
      '</div>';
    document.body.appendChild(wrap);
    wrap.addEventListener('click', function (e) {
      if (e.target === wrap) closeModal();
    });
    document.getElementById('qzSyncClose').addEventListener('click', closeModal);
  }

  function openModal() {
    ensureModal();
    renderModalBody();
    document.getElementById('qzSyncBackdrop').classList.add('open');
  }
  function closeModal() {
    var el = document.getElementById('qzSyncBackdrop');
    if (el) el.classList.remove('open');
  }

  function renderModalBody() {
    var body = document.getElementById('qzSyncBody');
    if (!body) return;
    var code = getCode();
    var info = getInfo();

    if (!code) {
      body.innerHTML =
        '<p class="qz-sync-desc">免注册账号。生成一个专属随机同步码后，在平板、手机和电脑绑定同一个码，所有科目的闯关星级、错题本、收藏与做题记录都会自动智能合并。</p>' +
        '<button type="button" class="qz-sync-primary" id="qzCreateCodeBtn">✨ 生成我的专属同步码</button>' +
        '<div class="qz-sync-div">已有同步码？在当前设备输入绑定</div>' +
        '<div class="qz-sync-row">' +
          '<input type="text" class="qz-sync-input" id="qzBindInput" placeholder="XXXX-XXXX-XXXX" maxlength="16" autocomplete="off" />' +
          '<button type="button" class="qz-sync-btn-sec" id="qzBindCodeBtn" style="white-space:nowrap">绑定并合并</button>' +
        '</div>';

      document.getElementById('qzCreateCodeBtn').addEventListener('click', createNewCode);
      var inp = document.getElementById('qzBindInput');
      inp.addEventListener('input', function () {
        var cur = inp.value;
        var f = formatCode(cur);
        if (cur !== f) inp.value = f;
      });
      inp.addEventListener('keydown', function (e) {
        if (e.key === 'Enter') bindExistingCode(inp.value, false);
      });
      document.getElementById('qzBindCodeBtn').addEventListener('click', function () {
        bindExistingCode(inp.value, false);
      });
      return;
    }

    var shown = revealCode ? code : maskCode(code);
    body.innerHTML =
      '<div class="qz-sync-codebox">' +
        '<div class="qz-sync-codetext">' + shown + '</div>' +
        '<div class="qz-sync-minirow">' +
          '<button type="button" class="qz-sync-btn-sec" id="qzToggleReveal">' + (revealCode ? '🙈 隐藏' : '👁 显示完整码') + '</button>' +
          '<button type="button" class="qz-sync-btn-sec" id="qzCopyCode">📋 复制同步码</button>' +
          '<button type="button" class="qz-sync-btn-sec" id="qzCopyLink">🔗 复制一键绑定链接</button>' +
        '</div>' +
      '</div>' +
      '<div class="qz-sync-meta">' +
        '<span>状态：<strong>' + (isSyncing ? '同步中...' : (info.lastErr ? '待重试' : '已自动开启')) + '</strong>' + (info.revision ? ' · v' + info.revision : '') + '</span>' +
        '<span>最近同步：' + formatTime(info.lastSyncAt) + '</span>' +
      '</div>' +
      (info.lastErr ? '<div class="qz-sync-err">上次同步失败：' + String(info.lastErr).replace(/</g, '&lt;') + '</div>' : '') +
      '<div class="qz-sync-actions">' +
        '<button type="button" class="qz-sync-primary qz-full" id="qzSyncNow">🔄 立即合并同步</button>' +
        '<button type="button" class="qz-sync-btn-sec" id="qzPushOverwrite">⬆ 以本机覆盖云端</button>' +
        '<button type="button" class="qz-sync-btn-sec" id="qzPullOverwrite">⬇ 以云端覆盖本机</button>' +
        '<button type="button" class="qz-sync-btn-danger qz-full" id="qzUnbind">解除本机绑定（保留本地记录）</button>' +
      '</div>';

    document.getElementById('qzToggleReveal').addEventListener('click', function () {
      revealCode = !revealCode;
      renderModalBody();
    });
    document.getElementById('qzCopyCode').addEventListener('click', function () {
      copyText(code, '已复制同步码：' + code);
    });
    document.getElementById('qzCopyLink').addEventListener('click', function () {
      copyText(buildBindLink(code), '已复制一键绑定链接，发到平板/手机点开即可绑定');
    });
    document.getElementById('qzSyncNow').addEventListener('click', function () {
      performSync('merge', false);
    });
    document.getElementById('qzPushOverwrite').addEventListener('click', pushOverwriteCloud);
    document.getElementById('qzPullOverwrite').addEventListener('click', pullOverwriteLocal);
    document.getElementById('qzUnbind').addEventListener('click', unbindDevice);
  }

  function mountTopbarButton() {
    if (document.getElementById('qzSyncBtn')) return;
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'qzSyncBtn';
    btn.title = '多端云同步';
    btn.addEventListener('click', openModal);

    var topRight = document.querySelector('.top-right');
    if (topRight) {
      var themeBtnSub = document.getElementById('themeBtn');
      if (themeBtnSub && themeBtnSub.parentNode === topRight) {
        topRight.insertBefore(btn, themeBtnSub);
      } else {
        topRight.appendChild(btn);
      }
      updateButtonUI();
      return;
    }

    var topbarInner = document.querySelector('.topbar-inner');
    var themeBtn = document.getElementById('themeBtn');
    if (topbarInner && themeBtn && themeBtn.parentNode === topbarInner) {
      var actions = document.createElement('div');
      actions.className = 'qz-topbar-actions';
      topbarInner.insertBefore(actions, themeBtn);
      actions.appendChild(btn);
      actions.appendChild(themeBtn);
      updateButtonUI();
    }
  }

  function hookLocalStorage() {
    if (window.__QUIZ_SYNC_HOOKED__) return;
    window.__QUIZ_SYNC_HOOKED__ = true;
    Storage.prototype.setItem = function (k, v) {
      var tracked = this === localStorage && !isApplyingRemote && getTrackedKeys().indexOf(k) !== -1;
      var oldVal = tracked ? safeGet(k) : null;
      origSetItem.call(this, k, v);
      if (tracked && oldVal !== String(v)) {
        try { recordLocalDiff(k, oldVal, String(v)); } catch (e) {}
        scheduleAutoSync(1800);
      }
    };
  }

  function checkUrlSyncParam() {
    try {
      var url = new URL(window.location.href);
      var param = url.searchParams.get('sync');
      if (!param) return false;
      url.searchParams.delete('sync');
      window.history.replaceState({}, '', url.pathname + url.search + url.hash);
      var formatted = formatCode(param);
      if (!formatted || formatted.replace(/-/g, '').length < 8) return false;
      var existing = getCode();
      if (existing === formatted) {
        performSync('merge', false);
        return true;
      }
      if (!existing || window.confirm('检测到一键云同步链接（' + maskCode(formatted) + '），是否切换到该同步码并合并进度？')) {
        bindExistingCode(formatted, true);
        return true;
      }
    } catch (e) {}
    return false;
  }

  function init() {
    injectStyles();
    hookLocalStorage();
    mountTopbarButton();

    var handledParam = checkUrlSyncParam();
    if (!handledParam && getCode()) {
      performSync('merge', true);
    }

    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'hidden') {
        flushOnLeave();
      } else if (document.visibilityState === 'visible' && getCode() && Date.now() - lastPullTs > 15000) {
        performSync('merge', true);
      }
    });
    window.addEventListener('pagehide', flushOnLeave);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
