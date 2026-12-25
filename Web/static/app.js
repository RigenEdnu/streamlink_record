(function () {
  const $ = (s, c) => (c || document).querySelector(s);
  const $$ = (s, c) => [...(c || document).querySelectorAll(s)];
  let mode = 'live';
  let outputFormat = 'mp4';

  function fmtDur(sec) {
    const h = String(Math.floor(sec / 3600)).padStart(2, '0');
    const m = String(Math.floor((sec % 3600) / 60)).padStart(2, '0');
    const s = String(sec % 60).padStart(2, '0');
    return `${h}:${m}:${s}`;
  }

  function setMsg(text) { $('#msg').textContent = text; }

  async function apiJson(url, opts) {
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    return data;
  }

  function applyStateKey(stateKey) {
    $('#status-badge').textContent = stateKey;
    $('#kpi-dur-pill').textContent = stateKey;
    $('#logs-status-badge').textContent = stateKey;
    const active = stateKey === 'RECORDING';
    $('#status-badge').classList.toggle('nb-live-dot--rec', active);
    $('#logs-status-badge').classList.toggle('nb-live-dot--rec', active);
  }

  async function refreshStatusAndLogs() {
    try {
      const st = await apiJson('/api/status');
      applyStateKey(st.state_key || 'STANDBY');
      $('#k-dur').textContent = fmtDur(st.duration_seconds || 0);
      $('#k-size').textContent = `${Number(st.file_size_mb || 0).toFixed(1)} MB`;
      $('#k-br').textContent = String(Math.round(st.bitrate_kbps || 0));
      $('#k-up').textContent = `${Number(st.total_uploaded_mb || 0).toFixed(0)} MB`;
      $('#k-q-pill').textContent = `Q: ${st.queue_length || 0}`;
      const pct = Math.max(0, Math.min(100, Number(st.disk_used_pct || 0)));
      $('#disk-pct').textContent = `${pct.toFixed(0)}%`;
      $('#disk-arc').style.strokeDashoffset = (440 * (1 - pct / 100)).toFixed(2);
      $('#disk-text').textContent = `Sisa ${st.disk_free_gb} GB / ${st.disk_total_gb} GB (min ${st.min_free_disk_gb} GB)`;
      $('#disk-side-note').textContent = `Sisa ${st.disk_free_gb} GB. Guard aktif di ${st.min_free_disk_gb} GB.`;
    } catch (e) {
      setMsg(`Gagal memuat status: ${e.message}`);
    }
    try {
      const lg = await apiJson('/api/logs?lines=80');
      const box = $('#log-box');
      box.textContent = (lg.lines || []).join('\n');
      box.scrollTop = box.scrollHeight;
    } catch (_) {}
  }

  async function loadHistory() {
    const data = await apiJson('/api/history');
    $('#arc-body').innerHTML = (data.items || []).map(x =>
      `<tr><td>${x.title || '-'}</td><td class="nb-mono"><a href="${x.ia_url}" target="_blank" rel="noreferrer">${x.identifier}</a></td><td>${x.mode}</td><td class="nb-mono">${x.file_size_mb} MB</td><td class="nb-mono">${x.timestamp}</td></tr>`
    ).join('') || '<tr><td colspan="5">Belum ada riwayat arsip.</td></tr>';
  }

  async function loadLibs() {
    const data = await apiJson('/api/libraries');
    $('#lib-body').innerHTML = (data.items || []).map(p => {
      const pill = p.update_available ? 'nb-pill--yellow' : 'nb-pill--mint';
      const label = p.update_available ? 'Update tersedia' : 'OK';
      return `<tr><td class="nb-mono">${p.name}</td><td class="nb-mono">${p.installed || '-'}</td><td class="nb-mono">${p.latest || '-'}</td><td><span class="nb-pill ${pill}">${label}</span></td></tr>`;
    }).join('') || '<tr><td colspan="4">Tidak ada data package.</td></tr>';
  }

  function bindSeg(id, onChange) {
    const el = $(id);
    const btns = $$('button', el);
    btns.forEach((b, i) => b.onclick = () => {
      el.style.setProperty('--i', i);
      btns.forEach((x, j) => x.setAttribute('aria-pressed', j === i));
      onChange(b);
    });
  }

  bindSeg('#mode-seg', b => { mode = b.dataset.m; });
  bindSeg('#fmt-seg', b => { outputFormat = b.dataset.f; $('#k-fmt-pill').textContent = outputFormat.toUpperCase(); });
  $('#btn-theme').onclick = () => { const r = document.documentElement; r.dataset.theme = r.dataset.theme === 'dark' ? 'light' : 'dark'; };

  $$('.nav-btn').forEach(btn => btn.onclick = () => {
    const v = btn.dataset.v;
    $$('.vw').forEach(s => { s.hidden = s.id !== `v-${v}`; });
    $$('.nav-btn').forEach(b => b === btn ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current'));
    if (v === 'arc') loadHistory().catch(e => setMsg(e.message));
    if (v === 'lib') loadLibs().catch(e => setMsg(e.message));
  });

  $('#btn-start').onclick = async () => {
    try {
      const d = await apiJson('/api/record/start', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode, url: $('#stream-url').value.trim(), quality: $('#quality').value, output_format: outputFormat }),
      });
      setMsg(d.message); refreshStatusAndLogs();
    } catch (e) { setMsg(`Error: ${e.message}`); }
  };
  $('#btn-stop').onclick = async () => {
    try { const d = await apiJson('/api/record/stop', { method: 'POST' }); setMsg(d.message); refreshStatusAndLogs(); }
    catch (e) { setMsg(`Error: ${e.message}`); }
  };
  $('#btn-clean').onclick = async () => {
    try { const d = await apiJson('/api/storage/clean', { method: 'POST' }); setMsg(d.message); refreshStatusAndLogs(); }
    catch (e) { setMsg(`Error: ${e.message}`); }
  };
  $('#btn-ref-arc').onclick = () => loadHistory().catch(e => setMsg(e.message));
  $('#btn-upd-lib').onclick = async () => {
    try { $('#lib-out').textContent = 'Mengupdate package...'; const d = await apiJson('/api/libraries/update', { method: 'POST' }); $('#lib-out').textContent = d.output || 'Selesai.'; loadLibs(); }
    catch (e) { $('#lib-out').textContent = `Error: ${e.message}`; }
  };

  refreshStatusAndLogs();
  setInterval(refreshStatusAndLogs, 3000);
})();
