/* Editor ΓΛΩΣΣΑΣ: χρωματισμός, αυτόματη στοίχιση, εκτέλεση, πίνακας τιμών */
(() => {
  const G = window.GLOSSA;
  const $ = id => document.getElementById(id);
  const code = $('code'), hl = $('hl'), gutter = $('gutter'), statusEl = $('status');
  const IND = '  ';

  const KW = new Set(('ΠΡΟΓΡΑΜΜΑ ΣΤΑΘΕΡΕΣ ΜΕΤΑΒΛΗΤΕΣ ΑΚΕΡΑΙΕΣ ΠΡΑΓΜΑΤΙΚΕΣ ΧΑΡΑΚΤΗΡΕΣ ΛΟΓΙΚΕΣ ΑΡΧΗ ' +
    'ΤΕΛΟΣ_ΠΡΟΓΡΑΜΜΑΤΟΣ ΔΙΑΒΑΣΕ ΓΡΑΨΕ ΑΝ ΤΟΤΕ ΑΛΛΙΩΣ_ΑΝ ΑΛΛΙΩΣ ΤΕΛΟΣ_ΑΝ ΕΠΙΛΕΞΕ ΠΕΡΙΠΤΩΣΗ ' +
    'ΤΕΛΟΣ_ΕΠΙΛΟΓΩΝ ΟΣΟ ΕΠΑΝΑΛΑΒΕ ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ ΑΡΧΗ_ΕΠΑΝΑΛΗΨΗΣ ΜΕΧΡΙΣ_ΟΤΟΥ ΓΙΑ ΑΠΟ ΜΕΧΡΙ ' +
    'ΜΕ_ΒΗΜΑ ΚΑΛΕΣΕ ΔΙΑΔΙΚΑΣΙΑ ΤΕΛΟΣ_ΔΙΑΔΙΚΑΣΙΑΣ ΣΥΝΑΡΤΗΣΗ ΤΕΛΟΣ_ΣΥΝΑΡΤΗΣΗΣ ΑΚΕΡΑΙΑ ' +
    'ΠΡΑΓΜΑΤΙΚΗ ΧΑΡΑΚΤΗΡΑΣ ΛΟΓΙΚΗ').split(' '));
  const OPW = new Set(['ΚΑΙ', 'Η', 'ΟΧΙ', 'DIV', 'MOD']);
  const BOOL = new Set(['ΑΛΗΘΗΣ', 'ΨΕΥΔΗΣ']);
  const BUILT = new Set(['Α_Μ', 'Α_Τ', 'Τ_Ρ', 'ΗΜ', 'ΣΥΝ', 'ΕΦ', 'Ε', 'ΛΟΓ']);
  const QUOTE = {"'": "'", '"': '"', '‘': '’', '’': '’', '“': '”', '«': '»'};
  const strip = w => w.normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

  let errorLine = null, runLine = null;

  // ------------------------------------------------------------ χρωματισμός
  function hlLine(line) {
    let out = '', i = 0;
    const re = /([\p{L}_][\p{L}\p{N}_]*)|(\d+(?:\.\d+)?)|(<-|←|<=|>=|<>|\.\.|[-+*/^=<>()[\],:&])|(\s+)|(.)/uy;
    while (i < line.length) {
      const ch = line[i];
      if (ch === '!') { out += `<span class="c">${esc(line.slice(i))}</span>`; break; }
      if (QUOTE[ch]) {
        let j = line.indexOf(QUOTE[ch], i + 1);
        if (j === -1 && QUOTE[ch] === '’') j = line.indexOf("'", i + 1);
        j = j === -1 ? line.length : j + 1;
        out += `<span class="s">${esc(line.slice(i, j))}</span>`; i = j; continue;
      }
      re.lastIndex = i;
      const m = re.exec(line);
      if (!m) { out += esc(ch); i++; continue; }
      const [tok, id, num, op] = m;
      if (id) {
        const u = strip(id).toUpperCase();
        const tonos = /[\u0300-\u036f]/.test(id.normalize('NFD'));
        if (!tonos && KW.has(u)) out += `<span class="k">${esc(id)}</span>`;
        else if (!tonos && OPW.has(u)) out += `<span class="o">${esc(id)}</span>`;
        else if (!tonos && BOOL.has(u)) out += `<span class="n">${esc(id)}</span>`;
        else if (BUILT.has(u)) out += `<span class="f">${esc(id)}</span>`;
        else out += esc(id);
      } else if (num) out += `<span class="n">${esc(num)}</span>`;
      else if (op) out += `<span class="o">${esc(op)}</span>`;
      else out += esc(tok);
      i += tok.length;
    }
    return out;
  }

  function render() {
    const lines = code.value.split('\n');
    hl.innerHTML = lines.map((l, k) => {
      const cls = (k + 1 === errorLine ? ' err' : '') + (k + 1 === runLine ? ' run' : '');
      return `<span class="l${cls}">${hlLine(l) || ' '}</span>`;
    }).join('');
    gutter.innerHTML = lines.map((_, k) =>
      `<span class="${k + 1 === errorLine ? 'err' : ''}">${k + 1}</span>`).join('');
    sync();
  }
  function sync() { hl.scrollTop = code.scrollTop; hl.scrollLeft = code.scrollLeft; gutter.scrollTop = code.scrollTop; }

  // ------------------------------------------------------------ πληκτρολόγηση
  function insert(text) {
    code.focus();
    if (!document.execCommand('insertText', false, text)) {
      code.setRangeText(text, code.selectionStart, code.selectionEnd, 'end');
    }
    onChange();
  }
  function lineStart(pos) { return code.value.lastIndexOf('\n', pos - 1) + 1; }
  function currentLine() { const s = lineStart(code.selectionStart); return code.value.slice(s, code.selectionStart); }

  const OPENERS = /(ΤΟΤΕ|ΕΠΑΝΑΛΑΒΕ|ΑΡΧΗ_ΕΠΑΝΑΛΗΨΗΣ|ΑΛΛΙΩΣ|ΑΡΧΗ|ΜΕΤΑΒΛΗΤΕΣ|ΣΤΑΘΕΡΕΣ)\s*(!.*)?$/i;
  const STARTERS = /^\s*(ΓΙΑ|ΕΠΙΛΕΞΕ|ΠΕΡΙΠΤΩΣΗ)\b/i;

  code.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); runProgram(); return; }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save(); return; }
    if (e.key === 'Tab') {
      e.preventDefault();
      if (e.shiftKey) {
        const s = lineStart(code.selectionStart);
        if (code.value.startsWith(IND, s)) {
          const pos = code.selectionStart;
          code.setSelectionRange(s, s + IND.length); insert('');
          code.setSelectionRange(Math.max(s, pos - IND.length), Math.max(s, pos - IND.length));
        }
      } else insert(IND);
      return;
    }
    if (e.key === 'Enter') {
      e.preventDefault();
      const line = currentLine();
      let ind = (line.match(/^\s*/) || [''])[0];
      const plain = strip(line).toUpperCase();
      if (OPENERS.test(plain) || STARTERS.test(plain)) ind += IND;
      insert('\n' + ind);
    }
  });
  function onChange() {
    errorLine = null; runLine = null; render();
    try { if (!G.progId) localStorage.setItem('glossa_draft', code.value); } catch (e) {}
  }
  code.addEventListener('input', onChange);
  code.addEventListener('scroll', sync);

  document.querySelectorAll('.g-snippets button').forEach(b => b.addEventListener('click', () => {
    const ind = (currentLine().match(/^\s*/) || [''])[0];
    let s = b.dataset.s.replace(/\\n/g, '\n');
    // οι κενές γραμμές μέσα στη δομή παίρνουν επιπλέον εσοχή
    s = s.split('\n').map((l, k) => k === 0 ? l : (l === '' || l === '|' ? ind + IND + l : ind + l)).join('\n');
    const caret = s.indexOf('|');
    const startPos = code.selectionStart;
    insert(s.replace('|', ''));
    if (caret >= 0) code.setSelectionRange(startPos + caret, startPos + caret);
    else if (s.includes('\n')) {
      const p = startPos + s.indexOf('\n\n') + 1 + ind.length + IND.length;
      code.setSelectionRange(p, p);
    }
    code.focus();
  }));

  // ------------------------------------------------------------ κλήσεις στον server
  async function post(url, extra = {}) {
    const r = await fetch(url, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({code: code.value, input: $('input').value, ...extra})
    });
    if (!r.ok) throw new Error('Σφάλμα διακομιστή ' + r.status);
    return r.json();
  }
  function setStatus(html, cls = '') { statusEl.className = 'g-status ' + cls; statusEl.innerHTML = html; }
  function gotoLine(n) {
    if (!n) return;
    const lines = code.value.split('\n');
    const pos = lines.slice(0, n - 1).reduce((a, l) => a + l.length + 1, 0);
    const lh = parseFloat(getComputedStyle(code).lineHeight);
    code.scrollTop = Math.max(0, (n - 4) * lh);
    code.setSelectionRange(pos, pos + (lines[n - 1] || '').length);
    sync();
  }

  let lastResult = null;
  async function runProgram() {
    setStatus('⏳ Εκτέλεση…');
    let r;
    try { r = await post(G.urls.run, {trace: true}); } catch (e) { setStatus(esc(e.message), 'bad'); return; }
    lastResult = r;
    const con = $('console');
    con.innerHTML = r.output.map(o => o.t === 'in'
      ? `<span class="in">› ${esc(o.text)}</span>` : esc(o.text)).join('\n') || '<span class="muted">(καμία έξοδος)</span>';
    if (r.ok) {
      errorLine = null;
      setStatus(`✓ Ολοκληρώθηκε σε ${r.steps.toLocaleString('el')} βήματα.` +
        (r.warning ? ` <span class="warn">${esc(r.warning)}</span>` : ''), 'good');
    } else {
      errorLine = r.line;
      const where = r.line ? `<a href="#" data-line="${r.line}">Γραμμή ${r.line}</a>: ` : '';
      const kind = r.stage === 'syntax' ? 'Συντακτικό λάθος' : 'Λάθος εκτέλεσης';
      setStatus(`✗ ${kind}. ${where}${esc(r.error)}`, 'bad');
      con.innerHTML += (con.innerHTML ? '\n' : '') + `<span class="errtxt">✗ ${esc(r.error)}</span>`;
    }
    render();
    if (!r.ok) gotoLine(r.line);
    renderTrace(); renderVars(r);
    if (!r.ok && r.stage === 'syntax') showTab('out');
  }
  statusEl.addEventListener('click', e => {
    const a = e.target.closest('a[data-line]');
    if (a) { e.preventDefault(); gotoLine(+a.dataset.line); code.focus(); }
  });

  async function checkProgram() {
    const r = await post(G.urls.check);
    if (r.ok) { errorLine = null; setStatus('✓ ' + esc(r.message), 'good'); }
    else {
      errorLine = r.line;
      setStatus(`✗ <a href="#" data-line="${r.line}">Γραμμή ${r.line}</a>: ${esc(r.error)}`, 'bad');
      gotoLine(r.line);
    }
    render();
  }
  async function transform(url, msg) {
    const r = await post(url);
    code.focus(); code.select(); insert(r.code.replace(/\n$/, ''));
    code.setSelectionRange(0, 0); code.scrollTop = 0;
    setStatus(msg, 'good');
  }
  async function save() {
    const r = await post(G.urls.save, {id: G.progId, title: $('title').value});
    if (r.ok) {
      const first = !G.progId;
      G.progId = r.id;
      setStatus('💾 Αποθηκεύτηκε.', 'good');
      if (first) history.replaceState(null, '', '?prog=' + r.id);
    }
  }

  $('btn-run').onclick = runProgram;
  $('btn-check').onclick = checkProgram;
  $('btn-format').onclick = () => transform(G.urls.format, 'Έγινε μορφοποίηση.');
  $('btn-wrap').onclick = () => transform(G.urls.wrap,
    'Προστέθηκαν ΠΡΟΓΡΑΜΜΑ και ΜΕΤΑΒΛΗΤΕΣ. Έλεγξε τους τύπους και τα μεγέθη των πινάκων.');
  $('btn-save').onclick = save;
  $('btn-new').onclick = () => {
    if (code.value.trim() && !confirm('Νέο πρόγραμμα; Οι μη αποθηκευμένες αλλαγές θα χαθούν.')) return;
    G.progId = null; history.replaceState(null, '', location.pathname);
    $('title').value = ''; $('input').value = '';
    code.value = SKELETON; onChange(); code.focus();
  };
  $('btn-download').onclick = () => {
    const name = ($('title').value || 'programma').replace(/[\\/:*?"<>|]+/g, '_') + '.txt';
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([code.value], {type: 'text/plain;charset=utf-8'}));
    a.download = name; a.click(); URL.revokeObjectURL(a.href);
  };
  $('file').onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    code.value = await f.text(); $('title').value = f.name.replace(/\.\w+$/, '');
    G.progId = null; onChange();
  };
  $('examples').onchange = e => {
    const ex = G.examples[e.target.value]; if (!ex) return;
    code.value = ex[0].replace(/\n$/, ''); $('input').value = ex[1]; $('title').value = e.target.value;
    G.progId = null; history.replaceState(null, '', location.pathname);
    e.target.value = ''; onChange();
  };

  // ------------------------------------------------------------ αποτελέσματα
  function showTab(t) {
    document.querySelectorAll('.g-tabs button').forEach(b => b.classList.toggle('on', b.dataset.tab === t));
    document.querySelectorAll('.g-pane').forEach(p => p.classList.toggle('on', p.id === 'pane-' + t));
  }
  document.querySelectorAll('.g-tabs button').forEach(b => b.onclick = () => showTab(b.dataset.tab));
  $('compact').onchange = renderTrace;
  $('showcond').onchange = renderTrace;

  function traceRows() {
    if (!lastResult) return null;
    const evs = lastResult.events, main = (evs.find(e => e.scope) || {}).scope;
    const showCond = $('showcond').checked, compact = $('compact').checked;
    const cols = [];
    const colOf = e => {
      if (e.var !== undefined) return (e.scope && e.scope !== main ? e.scope + '.' : '') + e.var;
      if (e.cond !== undefined) return showCond ? 'Συνθήκη' : null;
      if (e.out !== undefined) return 'Έξοδος';
      if (e.call !== undefined) return 'Έξοδος';
      return null;
    };
    const rows = [];
    let row = null;
    for (const e of evs) {
      const c = colOf(e); if (!c) continue;
      if (c !== 'Συνθήκη' && c !== 'Έξοδος' && !cols.includes(c)) cols.push(c);
      const val = e.var !== undefined ? e.val : e.cond !== undefined
        ? `${e.kind}: ${e.cond ? 'Α' : 'Ψ'}` : e.out !== undefined ? e.out : e.call;
      if (!row || !compact || c in row.cells || row.scope !== e.scope) {
        row = {line: e.line, scope: e.scope, cells: {}}; rows.push(row);
      }
      row.cells[c] = val;
    }
    if (showCond && rows.some(r => 'Συνθήκη' in r.cells)) cols.push('Συνθήκη');
    if (rows.some(r => 'Έξοδος' in r.cells)) cols.push('Έξοδος');
    return {cols, rows};
  }
  function renderTrace() {
    const t = traceRows(), box = $('trace');
    if (!t) return;
    if (!t.rows.length) { box.innerHTML = '<p class="muted">Δεν υπάρχουν αλλαγές τιμών.</p>'; return; }
    box.classList.remove('muted');
    box.innerHTML = `<table><thead><tr><th>Γρ.</th>${t.cols.map(c => `<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>` +
      t.rows.map(r => `<tr><td class="ln">${r.line ?? ''}</td>${t.cols.map(c =>
        `<td class="${c === 'Συνθήκη' ? 'cond' : c === 'Έξοδος' ? 'outc' : ''}">${c in r.cells ? esc(String(r.cells[c])) : ''}</td>`).join('')}</tr>`).join('') +
      '</tbody></table>' + (lastResult.truncated ? '<p class="warn">Ο πίνακας κόπηκε: δείχνει μόνο τα πρώτα βήματα.</p>' : '');
  }
  $('btn-copy').onclick = () => {
    const t = traceRows(); if (!t) return;
    const tsv = [['Γρ.', ...t.cols].join('\t'),
      ...t.rows.map(r => [r.line, ...t.cols.map(c => r.cells[c] ?? '')].join('\t'))].join('\n');
    navigator.clipboard.writeText(tsv).then(() => setStatus('Ο πίνακας τιμών αντιγράφηκε (επικόλληση σε Word/Excel).', 'good'));
  };
  function renderVars(r) {
    const box = $('vars');
    if (!r.variables) { box.innerHTML = '<p class="muted">—</p>'; return; }
    box.classList.remove('muted');
    box.innerHTML = '<table><thead><tr><th>Όνομα</th><th>Τύπος</th><th>Τιμή</th></tr></thead><tbody>' +
      r.variables.map(v => `<tr><td>${esc(v.name)}</td><td class="muted">${esc(v.type)}</td><td>${esc(v.value)}</td></tr>`).join('') +
      '</tbody></table>';
  }

  // ------------------------------------------------------------ αρχικό περιεχόμενο
  const SKELETON = 'ΠΡΟΓΡΑΜΜΑ Νέο\nΜΕΤΑΒΛΗΤΕΣ\n  ΑΚΕΡΑΙΕΣ: α\nΑΡΧΗ\n  ΔΙΑΒΑΣΕ α\n  ΓΡΑΨΕ α\nΤΕΛΟΣ_ΠΡΟΓΡΑΜΜΑΤΟΣ';
  let imported = null;
  try { imported = sessionStorage.getItem('glossa_import'); sessionStorage.removeItem('glossa_import'); } catch (e) {}
  if (imported) {
    code.value = imported; $('title').value = 'Από έγγραφο'; G.progId = null;
    history.replaceState(null, '', location.pathname);
    if (!/^\s*ΠΡΟΓΡΑΜΜΑ\b/im.test(imported))
      setStatus('Αυτό είναι απόσπασμα κώδικα. Πάτα «⧉ Σε πρόγραμμα» για να προστεθούν ΠΡΟΓΡΑΜΜΑ και ΜΕΤΑΒΛΗΤΕΣ.', 'warn');
  } else if (!code.value.trim()) {
    let draft = null; try { draft = localStorage.getItem('glossa_draft'); } catch (e) {}
    code.value = draft || SKELETON;
  }
  render();
})();
