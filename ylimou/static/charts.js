/* Μικρά SVG γραφήματα (χωρίς εξωτερικές βιβλιοθήκες): οριζόντιες μπάρες και γραμμή, με tooltip. */
(() => {
  const NS = 'http://www.w3.org/2000/svg';
  const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const el = (tag, attrs = {}, parent) => {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    if (parent) parent.appendChild(e);
    return e;
  };
  const fmt = v => (Math.round(v * 10) / 10).toString().replace('.', ',');

  function tooltip(host) {
    let t = host.querySelector('.chart-tip');
    if (!t) { t = document.createElement('div'); t.className = 'chart-tip'; host.appendChild(t); }
    return {
      show(html, x, y) { t.innerHTML = html; t.style.left = x + 'px'; t.style.top = y + 'px'; t.classList.add('on'); },
      hide() { t.classList.remove('on'); }
    };
  }

  // Οριζόντιες μπάρες: data = [{label, value}], opts = {max, unit, color}
  function bars(host, data, opts = {}) {
    host.innerHTML = '';
    if (!data.length) { host.innerHTML = '<p class="muted small">Δεν υπάρχουν δεδομένα ακόμη.</p>'; return; }
    const color = opts.color || css('--brand') || '#2f5d50';
    const W = Math.max(300, host.clientWidth || 560), rowH = 30;
    const labelW = Math.min(W * 0.38, 170, Math.max(90, ...data.map(d => d.label.length * 7)));
    const H = data.length * rowH + 26, plotW = W - labelW - 50;
    const max = opts.max || Math.max(1, ...data.map(d => d.value));
    const svg = el('svg', {viewBox: `0 0 ${W} ${H}`, class: 'chart', role: 'img', 'aria-label': opts.title || ''}, host);
    // πλέγμα
    for (let i = 0; i <= 4; i++) {
      const x = labelW + plotW * i / 4;
      el('line', {x1: x, x2: x, y1: 0, y2: H - 22, class: 'grid'}, svg);
      el('text', {x, y: H - 6, class: 'axis', 'text-anchor': 'middle'}, svg).textContent = fmt(max * i / 4);
    }
    const tip = tooltip(host);
    data.forEach((d, i) => {
      const y = i * rowH + 6, w = Math.max(2, plotW * d.value / max);
      el('text', {x: labelW - 8, y: y + 13, class: 'lbl', 'text-anchor': 'end'}, svg).textContent =
        d.label.length > labelW / 7.6 ? d.label.slice(0, Math.floor(labelW / 7.6) - 1) + '…' : d.label;
      el('rect', {x: labelW, y, width: w, height: 18, rx: 4, fill: color}, svg);
      el('text', {x: labelW + w + 6, y: y + 13, class: 'val'}, svg).textContent = fmt(d.value) + (opts.unit || '');
      const hit = el('rect', {x: 0, y: y - 4, width: W, height: rowH, fill: 'transparent'}, svg);
      hit.addEventListener('mousemove', e => {
        const r = host.getBoundingClientRect();
        tip.show(`<b>${d.label}</b><br>${fmt(d.value)}${opts.unit || ''}${d.extra ? '<br>' + d.extra : ''}`,
          e.clientX - r.left + 12, e.clientY - r.top + 12);
      });
      hit.addEventListener('mouseleave', tip.hide);
    });
  }

  // Γραμμή: data = [{label, value}], opts = {min, max, unit, color}
  function line(host, data, opts = {}) {
    host.innerHTML = '';
    if (data.length < 1) { host.innerHTML = '<p class="muted small">Δεν υπάρχουν δεδομένα ακόμη.</p>'; return; }
    const color = opts.color || css('--brand') || '#2f5d50';
    const W = Math.max(300, host.clientWidth || 560), H = 230, L = 40, R = 16, T = 14, B = 40, pw = W - L - R, ph = H - T - B;
    const min = opts.min ?? 0, max = opts.max ?? Math.max(...data.map(d => d.value));
    const X = i => L + (data.length === 1 ? pw / 2 : pw * i / (data.length - 1));
    const Y = v => T + ph - ph * (v - min) / ((max - min) || 1);
    const svg = el('svg', {viewBox: `0 0 ${W} ${H}`, class: 'chart', role: 'img', 'aria-label': opts.title || ''}, host);
    for (let i = 0; i <= 4; i++) {
      const v = min + (max - min) * i / 4, y = Y(v);
      el('line', {x1: L, x2: W - R, y1: y, y2: y, class: 'grid'}, svg);
      el('text', {x: L - 6, y: y + 4, class: 'axis', 'text-anchor': 'end'}, svg).textContent = fmt(v);
    }
    const step = Math.ceil(data.length / 8);
    data.forEach((d, i) => {
      if (i % step === 0 || i === data.length - 1) {
        el('text', {x: X(i), y: H - B + 18, class: 'axis', 'text-anchor': 'middle'}, svg).textContent =
          d.label.length > 12 ? d.label.slice(0, 11) + '…' : d.label;
      }
    });
    el('polyline', {points: data.map((d, i) => `${X(i)},${Y(d.value)}`).join(' '), fill: 'none',
                    stroke: color, 'stroke-width': 2, 'stroke-linejoin': 'round'}, svg);
    const tip = tooltip(host);
    data.forEach((d, i) => {
      el('circle', {cx: X(i), cy: Y(d.value), r: 4.5, fill: color, stroke: '#fff', 'stroke-width': 2}, svg);
      const hit = el('circle', {cx: X(i), cy: Y(d.value), r: 14, fill: 'transparent'}, svg);
      hit.addEventListener('mousemove', e => {
        const r = host.getBoundingClientRect();
        tip.show(`<b>${d.label}</b><br>${fmt(d.value)}${opts.unit || ''}${d.extra ? '<br>' + d.extra : ''}`,
          e.clientX - r.left + 12, e.clientY - r.top + 12);
      });
      hit.addEventListener('mouseleave', tip.hide);
    });
  }

  window.Charts = {bars, line};
  const draw = () => document.querySelectorAll('[data-chart]').forEach(h => {
    const data = JSON.parse(h.dataset.values || '[]');
    const opts = JSON.parse(h.dataset.opts || '{}');
    (h.dataset.chart === 'line' ? line : bars)(h, data, opts);
  });
  draw();
  let t; window.addEventListener('resize', () => { clearTimeout(t); t = setTimeout(draw, 200); });
})();
