// Page shell (tabs, API helper) + Play mode.
// To add a mode: add its tab/panel in index.html, put its logic in a function,
// and call registerMode('name', { onShow() {...} }). Reuse api(), setMessage()
// and renderGrid() from grid.js; reuse the CSS custom properties on :root.
import { renderGrid } from './grid.js';

/* ---------- shared helpers ---------- */

export async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`Server error ${res.status} on ${path}`);
  return res.json();
}

export function setMessage(node, text, kind) {
  node.textContent = text;
  node.classList.toggle('good', kind === 'good');
  node.classList.toggle('bad', kind === 'bad');
}

/* ---------- tabs ---------- */

const modes = {};
export function registerMode(name, hooks) { modes[name] = hooks; }

function showTab(name) {
  document.querySelectorAll('[role="tab"]').forEach((t) => {
    t.setAttribute('aria-selected', String(t.dataset.tab === name));
  });
  document.querySelectorAll('.panel').forEach((p) => { p.hidden = p.id !== `panel-${name}`; });
  if (modes[name] && modes[name].onShow) modes[name].onShow();
}

const tabs = [...document.querySelectorAll('[role="tab"]')];
tabs.forEach((t, i) => {
  t.addEventListener('click', () => showTab(t.dataset.tab));
  t.addEventListener('keydown', (ev) => {
    const enabled = tabs.filter((x) => !x.disabled);
    const k = enabled.indexOf(t);
    let next = null;
    if (ev.key === 'ArrowRight') next = enabled[(k + 1) % enabled.length];
    if (ev.key === 'ArrowLeft') next = enabled[(k - 1 + enabled.length) % enabled.length];
    if (next) { ev.preventDefault(); next.focus(); showTab(next.dataset.tab); }
  });
});

/* ---------- Play mode ---------- */

const DIFFS = ['easy', 'medium', 'hard'];

function initPlay() {
  const $ = (id) => document.getElementById(id);
  const sizeSel = $('play-size'), diffSel = $('play-difficulty');
  const info = $('play-info'), msg = $('play-msg'), wrap = $('play-grid');
  const buttons = ['play-new', 'play-check', 'play-reset', 'play-reveal'].map($);

  let index = {};          // size -> difficulty_counts, from GET /api/puzzles
  let puzzle = null;       // { clues, n }
  let grid = [];
  let view = null;
  let token = 0;           // discards responses from superseded requests

  const emptyGrid = (n) => Array.from({ length: n }, () => new Array(n).fill(0));
  const busy = (b) => buttons.forEach((x) => { x.disabled = b; });

  function fillDifficulties() {
    const counts = index[sizeSel.value] || {};
    const prev = diffSel.value;
    diffSel.textContent = '';
    for (const d of DIFFS.filter((d) => counts[d])) {
      const o = document.createElement('option');
      o.value = d;
      o.textContent = `${d[0].toUpperCase()}${d.slice(1)} (${counts[d]} available)`;
      diffSel.append(o);
    }
    if ([...diffSel.options].some((o) => o.value === prev)) diffSel.value = prev;
  }

  function redraw() { view.update({ grid, clues: puzzle.clues }); }

  async function newPuzzle() {
    const my = ++token;
    busy(true);
    setMessage(msg, '');
    info.textContent = 'Loading puzzle...';
    try {
      const p = await api('/api/puzzle/new', { n: Number(sizeSel.value), difficulty: diffSel.value });
      if (my !== token) return;
      puzzle = p;
      grid = emptyGrid(p.n);
      view = renderGrid(wrap, p.n, { grid, clues: p.clues }, {
        onToggle(r, c) { grid[r][c] = grid[r][c] ? 0 : 1; setMessage(msg, ''); redraw(); },
      });
      info.textContent = `${p.n} x ${p.n}, difficulty: ${p.difficulty}.`;
      if (p.note) {
        const n = document.createElement('span');
        n.className = 'note';
        n.textContent = p.note;
        info.append(n);
      }
    } catch (e) {
      if (my === token) info.textContent = `Could not load a puzzle (${e.message}).`;
    } finally {
      if (my === token) busy(false);
    }
  }

  async function check() {
    if (!puzzle) return;
    try {
      const v = await api('/api/validate', { clues: puzzle.clues, grid });
      if (v.solved) { setMessage(msg, 'Solved! Every row and column matches its target.', 'good'); return; }
      const badR = v.row_ok.flatMap((ok, i) => (ok ? [] : [i + 1]));
      const badC = v.col_ok.flatMap((ok, i) => (ok ? [] : [i + 1]));
      const parts = [];
      if (badR.length) parts.push(`row${badR.length > 1 ? 's' : ''} ${badR.join(', ')}`);
      if (badC.length) parts.push(`column${badC.length > 1 ? 's' : ''} ${badC.join(', ')}`);
      setMessage(msg, `Not solved yet. Still off: ${parts.join(' and ')}.`, 'bad');
    } catch (e) { setMessage(msg, `Check failed (${e.message}).`, 'bad'); }
  }

  async function reveal() {
    if (!puzzle) return;
    busy(true);
    setMessage(msg, 'Finding the solution...');
    try {
      const r = await api('/api/puzzle/reveal', { clues: puzzle.clues });
      if (!r.solution) { setMessage(msg, 'No solution found within the time limit.', 'bad'); return; }
      grid = r.solution.map((row) => row.slice());
      redraw();
      setMessage(msg, 'Solution revealed.', 'good');
    } catch (e) { setMessage(msg, `Reveal failed (${e.message}).`, 'bad'); }
    finally { busy(false); }
  }

  function reset() {
    if (!puzzle) return;
    grid = emptyGrid(puzzle.n);
    redraw();
    setMessage(msg, '');
  }

  sizeSel.addEventListener('change', () => { fillDifficulties(); newPuzzle(); });
  diffSel.addEventListener('change', newPuzzle);
  $('play-new').addEventListener('click', newPuzzle);
  $('play-check').addEventListener('click', check);
  $('play-reset').addEventListener('click', reset);
  $('play-reveal').addEventListener('click', reveal);

  (async () => {
    try {
      const data = await api('/api/puzzles');
      for (const [n, v] of Object.entries(data.sizes)) index[n] = v.difficulty_counts;
      const sizes = Object.keys(index).map(Number).sort((a, b) => a - b);
      for (const n of sizes) sizeSel.append(new Option(`${n} x ${n}`, n));
      sizeSel.value = sizes.includes(4) ? '4' : String(sizes[0]);
      fillDifficulties();
      await newPuzzle();
    } catch (e) {
      info.textContent = `Could not reach the puzzle server (${e.message}). Start it with: python app.py`;
    }
  })();
}

registerMode('play', {});
initPlay();
