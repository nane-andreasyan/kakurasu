// Page shell (tabs) + Play mode.
// To add a mode: add its tab/panel in index.html, put its logic in a function,
// and call registerMode('name', { onShow() {...} }). Reuse api() and
// setMessage() from shared.js and renderGrid() from grid.js; reuse the CSS
// custom properties on :root.
//
// A mode module must import api()/setMessage() from ./shared.js, never from
// here: app.js imports the mode modules, so importing back would be a cycle.
import { renderGrid } from './grid.js';
import { api, setMessage } from './shared.js';
import { initRules } from './rules.js';
import {
  initialState, applyEvent, stateAt, buildCheckpoints,
  traceBanner, gapBefore, panelStatus, fmt,
} from './playback.js';

/* ---------- tabs ---------- */

const modes = {};
export function registerMode(name, hooks) { modes[name] = hooks; }

function showTab(name) {
  document.querySelectorAll('[role="tab"]').forEach((t) => {
    const sel = t.dataset.tab === name;
    t.setAttribute('aria-selected', String(sel));
    t.tabIndex = sel ? 0 : -1;      // roving tabindex: only the selected tab is a tab stop
  });
  document.querySelectorAll('.panel').forEach((p) => { p.hidden = p.id !== `panel-${name}`; });
  if (modes[name] && modes[name].onShow) modes[name].onShow();
}

const tabs = [...document.querySelectorAll('[role="tab"]')];
tabs.forEach((t) => { t.tabIndex = t.getAttribute('aria-selected') === 'true' ? 0 : -1; });
tabs.forEach((t, i) => {
  t.addEventListener('click', () => showTab(t.dataset.tab));
  t.addEventListener('keydown', (ev) => {
    const enabled = tabs.filter((x) => !x.disabled);
    const k = enabled.indexOf(t);
    let next = null;
    if (ev.key === 'ArrowRight') next = enabled[(k + 1) % enabled.length];
    if (ev.key === 'ArrowLeft') next = enabled[(k - 1 + enabled.length) % enabled.length];
    if (ev.key === 'Home') next = enabled[0];
    if (ev.key === 'End') next = enabled[enabled.length - 1];
    if (next) { ev.preventDefault(); next.focus(); showTab(next.dataset.tab); }
  });
});

/* ---------- puzzle pickers, shared by Play and Solver ---------- */

const DIFFS = ['easy', 'medium', 'hard'];
const $ = (id) => document.getElementById(id);

let indexPromise = null;

/** GET /api/puzzles once per page load; every mode reads the same index. */
function puzzleIndex() {
  if (!indexPromise) {
    indexPromise = api('/api/puzzles').then((data) => {
      const counts = {};
      for (const [n, v] of Object.entries(data.sizes)) counts[n] = v.difficulty_counts;
      return counts;
    });
  }
  return indexPromise;
}

/**
 * Fill a size <select> from the corpus index and return a function that
 * rebuilds the difficulty <select> for the chosen size, so a combination the
 * corpus does not have can never be picked.
 */
function wirePickers(counts, sizeSel, diffSel) {
  const sizes = Object.keys(counts).map(Number).sort((a, b) => a - b);
  for (const n of sizes) sizeSel.append(new Option(`${n} x ${n}`, n));
  sizeSel.value = sizes.includes(4) ? '4' : String(sizes[0]);
  const fill = () => {
    const c = counts[sizeSel.value] || {};
    const prev = diffSel.value;
    diffSel.textContent = '';
    for (const d of DIFFS.filter((x) => c[x])) {
      diffSel.append(new Option(`${d[0].toUpperCase()}${d.slice(1)} (${c[d]} available)`, d));
    }
    if ([...diffSel.options].some((o) => o.value === prev)) diffSel.value = prev;
  };
  fill();
  return fill;
}

/* ---------- Play mode ---------- */

function initPlay() {
  const sizeSel = $('play-size'), diffSel = $('play-difficulty');
  const info = $('play-info'), msg = $('play-msg'), wrap = $('play-grid');
  const buttons = ['play-new', 'play-check', 'play-reset', 'play-reveal'].map($);

  let puzzle = null;       // { clues, n }
  let grid = [];
  let view = null;
  let token = 0;           // discards responses from superseded requests
  let fillDifficulties = () => {};

  const emptyGrid = (n) => Array.from({ length: n }, () => new Array(n).fill(0));
  const busy = (b) => buttons.forEach((x) => { x.disabled = b; });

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
      fillDifficulties = wirePickers(await puzzleIndex(), sizeSel, diffSel);
      await newPuzzle();
    } catch (e) {
      info.textContent = `Could not reach the puzzle server (${e.message}). Start it with: python app.py`;
    }
  })();
}

/* ---------- Solver mode ---------- */

// One shared clock drives both panels. At 1x it advances STEP_RATE events a
// second; each panel plays its own trace against that clock and stops at its
// own length, which is how the length asymmetry stays visible (spec 11.2).
const STEP_RATE = 40;
const CHECKPOINT = 500;          // spec 11.2: replay from the last checkpoint
const SOLVE_TIMEOUT_S = 10;      // spec 10, per pass
const TOGGLES = ['forward_check', 'propagate', 'white_first', 'fewest_first'];
const ROLES = ['select', 'assign', 'prune', 'forced', 'conflict', 'backtrack', 'encode', 'probe'];

function initSolver() {
  const sizeSel = $('solver-size'), diffSel = $('solver-difficulty');
  const info = $('solver-info'), msg = $('solver-msg'), tickEl = $('solver-tick');
  const playBtn = $('solver-play'), stepBtn = $('solver-step'), restartBtn = $('solver-restart');
  const speedSel = $('solver-speed'), runBtn = $('solver-run'), newBtn = $('solver-new');
  const noteEl = $('solver-toggle-note'), metricsBody = $('solver-metrics-body');

  let fillDifficulties = () => {};
  let puzzle = null;       // { n, clues, difficulty, ... }
  let token = 0;           // discards responses from superseded requests
  let tick = 0;            // shared clock: events played so far
  let maxTotal = 0;
  let playing = false;
  let raf = null, lastFrame = null, carry = 0;
  let forwardCheckPref = true;   // remembered while `propagate` greys it out

  const panels = { bt: makePanel('bt'), sat: makePanel('sat') };

  function makePanel(key) {
    return {
      key,
      wrap: $(`solver-${key}-grid`),
      statusEl: $(`solver-${key}-status`),
      scrub: $(`solver-${key}-scrub`),
      bannerEl: $(`solver-${key}-banner`),
      explainEl: $(`solver-${key}-explain`),
      summaryEl: $(`solver-${key}-summary`),
      view: null,
      events: [],
      total: 0,
      checkpoints: new Map(),
      base: initialState(),
      state: initialState(),
      index: -1,            // index of the last applied event
      placeholder: 'Not run yet.',   // shown when the step has no explain
    };
  }

  /* ----- the four heuristic checkboxes ----- */

  function syncToggles() {
    const prop = $('solver-opt-propagate');
    const fc = $('solver-opt-forward_check');
    if (prop.checked && !fc.disabled) {
      forwardCheckPref = fc.checked;
      fc.checked = true;
      fc.disabled = true;
    } else if (!prop.checked && fc.disabled) {
      fc.disabled = false;
      fc.checked = forwardCheckPref;
    }
    noteEl.textContent = prop.checked
      ? 'Forward-check is greyed out because propagation is on: propagation works over the '
        + 'filtered pattern domains, so it already does forward-checking’s filtering '
        + '(spec §6.4). The two together are the same search as propagation alone, which '
        + 'makes four of the sixteen ablation cells identical by construction.'
      : '';
  }

  const options = () =>
    Object.fromEntries(TOGGLES.map((t) => [t, $(`solver-opt-${t}`).checked]));

  /* ----- loading a puzzle ----- */

  const busy = (b) =>
    [runBtn, newBtn, sizeSel, diffSel, playBtn, stepBtn, restartBtn]
      .forEach((x) => { x.disabled = b; });

  async function newPuzzle() {
    const my = ++token;
    busy(true);
    pause();
    setMessage(msg, '');
    info.textContent = 'Loading puzzle...';
    try {
      const p = await api('/api/puzzle/new', { n: Number(sizeSel.value), difficulty: diffSel.value });
      if (my !== token) return;
      puzzle = p;
      info.textContent = `${p.n} x ${p.n}, difficulty: ${p.difficulty}. `
        + 'Press "Run both solvers" to trace it.';
      if (p.note) {
        const n = document.createElement('span');
        n.className = 'note';
        n.textContent = p.note;
        info.append(n);
      }
      clearRun();
    } catch (e) {
      if (my === token) info.textContent = `Could not load a puzzle (${e.message}).`;
    } finally {
      if (my === token) busy(false);
    }
  }

  /** Drop the last run: boards, summaries, metrics table and the shared clock. */
  function clearRun() {
    for (const panel of Object.values(panels)) resetPanel(panel, puzzle);
    metricsBody.textContent = '';
    maxTotal = 0;            // or the clock would keep the last run's length
    setTick(0);
  }

  /** Blank, locked board showing the clues, before anything has been solved. */
  function resetPanel(panel, p) {
    Object.assign(panel, makePanel(panel.key));
    panel.base = initialState(p.n, p.clues);
    panel.state = panel.base;
    panel.view = renderGrid(panel.wrap, p.n, blankView(panel.base, p.clues), { onToggle() {} });
    panel.scrub.max = '0';
    panel.scrub.value = '0';
    panel.bannerEl.textContent = '';
    panel.summaryEl.textContent = '';
    panel.summaryEl.classList.remove('bad');
    render(panel);
  }

  // grid.js draws 0/1; an undecided cell is drawn as unshaded and then marked
  // as undecided by decorate(), so "now N" shows the sum of what is decided.
  const blankView = (state, clues) => ({
    grid: state.grid.map((row) => row.map((v) => (v === 1 ? 1 : 0))),
    clues,
    locked: true,
  });

  /* ----- running both solvers ----- */

  async function run() {
    if (!puzzle) return;
    const my = ++token;
    busy(true);
    pause();
    setMessage(msg, 'Solving twice per approach (untraced for the timings, traced for the animation)...');
    try {
      const [bt, sat] = await Promise.all([
        api('/api/solve/backtracking', {
          clues: puzzle.clues, options: options(), trace: true, timeout_s: SOLVE_TIMEOUT_S,
        }),
        api('/api/solve/sat', { clues: puzzle.clues, trace: true, timeout_s: SOLVE_TIMEOUT_S }),
      ]);
      if (my !== token) return;
      loadTrace(panels.bt, bt);
      loadTrace(panels.sat, sat);
      maxTotal = Math.max(panels.bt.total, panels.sat.total);
      fillMetrics(bt.metrics, sat.metrics);
      panels.bt.summaryEl.textContent = btSummary(bt);
      satSummary(panels.sat, sat, puzzle.n);
      setTick(0);
      setMessage(msg, maxTotal
        ? 'Ready. Press Play, or drag the longer run’s scrubber.'
        : 'Both runs finished, but neither recorded any steps to play.', 'good');
    } catch (e) {
      if (my === token) {
        // Do not leave the previous run's animation or numbers on screen.
        clearRun();
        setMessage(msg, `Solve failed (${e.message}).`, 'bad');
      }
    } finally {
      if (my === token) busy(false);
    }
  }

  function loadTrace(panel, resp) {
    panel.events = resp.trace.events;
    panel.total = panel.events.length;
    panel.base = initialState(puzzle.n, puzzle.clues);
    panel.checkpoints = buildCheckpoints(panel.events, CHECKPOINT, panel.base);
    panel.state = panel.base;
    panel.index = -1;
    panel.scrub.max = String(panel.total);
    panel.scrub.value = '0';
    panel.placeholder = panel.total ? 'At the start: nothing has been decided yet.' : '';
    // Hazard: a trace legitimately carries no events at all (the untraced pass
    // timed out, so the server skipped the traced one). Say so plainly rather
    // than showing an idle panel that looks broken.
    panel.bannerEl.textContent = traceBanner(resp.trace) || (panel.total ? '' : (
      resp.timed_out
        ? `No steps to show: the untraced run hit the ${SOLVE_TIMEOUT_S}s limit, so the `
          + 'traced run was skipped. The metrics below are still from that run.'
        : 'No steps were recorded for this run.'));
  }

  /* ----- transport ----- */

  function seek(panel, step) {
    const target = Math.min(step, panel.total) - 1;
    if (target === panel.index) return;
    if (target > panel.index && target - panel.index <= CHECKPOINT) {
      for (let i = panel.index + 1; i <= target; i++) {
        panel.state = applyEvent(panel.state, panel.events[i]);
      }
    } else {
      // Backward (or a long jump): replay from the nearest earlier checkpoint
      // rather than trying to invert events.
      panel.state = stateAt(panel.events, target, panel.checkpoints, panel.base);
    }
    panel.index = target;
  }

  function setTick(value) {
    tick = Math.max(0, Math.min(maxTotal, Math.round(value)));
    for (const panel of Object.values(panels)) {
      seek(panel, tick);
      render(panel);
    }
    tickEl.textContent = maxTotal ? `clock ${fmt(tick)} / ${fmt(maxTotal)}` : '';
    if (tick >= maxTotal) pause();
  }

  function render(panel) {
    const st = panel.state;
    const status = panelStatus(tick, panel.total, playing);
    panel.statusEl.textContent = status.text;
    panel.statusEl.classList.toggle('done', status.done && panel.total > 0);
    panel.scrub.value = String(status.step);
    // Scrubbers drive the one shared clock, so a panel shorter than the longest
    // run cannot be dragged without rewinding the longer one. It still shows
    // its own step (spec 11.2).
    panel.scrub.disabled = panel.total < maxTotal;
    if (panel.view) panel.view.update(blankView(st, (st.clues || puzzle.clues)));
    decorate(panel);
    const gap = gapBefore(panel.events, panel.index);
    panel.explainEl.textContent =
      (gap ? `[${fmt(gap)} steps are missing here: the trace was capped at 20,000 events, `
        + 'so the board jumps rather than changing one step at a time.] ' : '')
      + (st.explain || panel.placeholder);
  }

  /** Cell marks that do not rely on colour: dashed = undecided, a dot = decided
   *  white, the printed weight = shaded, a corner triangle = forced, and an
   *  outline plus the sentence below the grid = the step being shown. */
  function decorate(panel) {
    const st = panel.state;
    const roles = new Map(st.highlight.cells.map(([r, c]) => [`${r},${c}`, st.highlight.role]));
    const line = st.highlight.line;
    for (const b of panel.wrap.querySelectorAll('.cell')) {
      const r = Number(b.dataset.r), c = Number(b.dataset.c);
      const v = st.grid[r] ? st.grid[r][c] : null;
      const role = roles.get(`${r},${c}`) || null;
      b.classList.toggle('unset', v === null || v === undefined);
      b.classList.toggle('decided-white', v === 0);
      b.classList.toggle('forced', !!(st.forced[r] && st.forced[r][c]));
      for (const x of ROLES) b.classList.toggle(`hl-${x}`, role === x);
      b.classList.toggle('in-line', !!line
        && (line.kind === 'row' ? r === line.index : c === line.index));
    }
  }

  function frame(now) {
    if (!playing) return;
    if (lastFrame === null) lastFrame = now;
    carry += ((now - lastFrame) / 1000) * STEP_RATE * Number(speedSel.value);
    lastFrame = now;
    const whole = Math.floor(carry);
    if (whole > 0) { carry -= whole; setTick(tick + whole); }
    if (playing) raf = requestAnimationFrame(frame);
  }

  function announce(on) {
    for (const panel of Object.values(panels)) {
      panel.explainEl.setAttribute('aria-live', on ? 'polite' : 'off');
    }
  }

  function play() {
    if (playing || !maxTotal) return;
    if (tick >= maxTotal) setTick(0);
    playing = true;
    lastFrame = null;
    carry = 0;
    playBtn.textContent = '⏸ Pause';
    // Announcing a new sentence every few milliseconds is useless to a
    // screen reader; pausing turns the announcements back on.
    announce(false);
    raf = requestAnimationFrame(frame);
  }

  function pause() {
    playing = false;
    if (raf !== null) cancelAnimationFrame(raf);
    raf = null;
    playBtn.textContent = '▶ Play';
    announce(true);
  }

  /* ----- metrics (spec 9) ----- */

  const ms = (x) => (x == null ? '—' : `${Number(x).toFixed(1)} ms`);
  const pct = (a, b) => (b ? `${((100 * a) / b).toFixed(1)}%` : '—');

  function fillMetrics(bt, sat) {
    const rows = [
      ['Runtime',
        `${ms(bt.runtime_ms)} of search`,
        `encode ${ms(sat.encode_ms)} + solve ${ms(sat.solve_ms)} + probe ${ms(sat.probe_ms)} `
        + `= ${ms(sat.runtime_ms)}`],
      ['Conflicts',
        `${fmt(bt.backtracks)} backtracks`,
        `${fmt(sat.conflicts)} conflicts, snapshotted before probing`],
      ['Propagations',
        `${fmt(bt.cells_forced_by_propagation)} cells forced by the propagation fixpoint`,
        `${fmt(sat.propagations)} unit propagations`],
      ['Problem size',
        `${fmt(bt.patterns_remaining_after_presearch)} line patterns left after pre-search`,
        `${fmt(sat.n_vars)} variables, ${fmt(sat.n_clauses)} clauses`],
      ['Work before search',
        `${bt.percent_determined_presearch.toFixed(1)}% of cells determined before branching`,
        `${pct(sat.encode_ms, sat.runtime_ms)} of the time spent encoding`],
    ];
    metricsBody.textContent = '';
    for (const [name, a, b] of rows) {
      const tr = document.createElement('tr');
      const th = document.createElement('th');
      th.scope = 'row';
      th.textContent = name;
      tr.append(th);
      for (const text of [a, b]) {
        const td = document.createElement('td');
        td.textContent = text;
        tr.append(td);
      }
      metricsBody.append(tr);
    }
  }

  function btSummary(resp) {
    const m = resp.metrics;
    const parts = [`${fmt(m.nodes_explored)} nodes explored, ${fmt(m.backtracks)} backtracks, `
      + `${fmt(m.patterns_pruned)} pattern removals.`];
    if (m.solved_by_propagation_alone) {
      parts.push('Propagation alone settled every cell, so the search never branched at all.');
    }
    if (resp.invalid) {
      parts.push('⚠ INVALID: the solver returned a grid that does not satisfy the clues, so '
        + 'it is not shown. This is a solver defect.');
    } else if (resp.timed_out) parts.push(`Hit the ${SOLVE_TIMEOUT_S}s limit; the result is incomplete.`);
    else if (!resp.solution) parts.push('No solution exists for these clues.');
    return parts.join(' ');
  }

  function satSummary(panel, resp, n) {
    const m = resp.metrics;
    const free = n * n - m.cells_forced_by_probing;
    let text = `${m.backend}: ${fmt(m.cells_forced_by_probing)} of ${fmt(n * n)} cells are `
      + `forced by the formula. ${fmt(m.conflicts)} conflicts, ${fmt(m.decisions)} decisions.`;
    if (m.conflicts === 0 && m.decisions === 0) {
      text += ' This instance needed no search at all. That is a '
        + 'property of this small puzzle, not of the approach: at 6×6 the median is 57 '
        + 'conflicts and at 9×9 it is 570.';
    }
    // Spec 7.3: on a unique puzzle every cell is forced. A free cell is a real
    // defect and the UI must say so loudly rather than quietly showing n^2-1.
    const bad = resp.invalid || (free > 0 && !resp.timed_out && resp.solution);
    if (resp.invalid) {
      text += ' ⚠ INVALID: the solver returned a grid that does not satisfy the clues, so '
        + 'it is not shown. This is a solver defect.';
    } else if (bad) {
      text += ` ⚠ ${fmt(free)} cells are NOT forced, so this puzzle has more than one `
        + 'solution. That is a generator defect, not a display quirk.';
    } else if (resp.timed_out) {
      text += ` Probing hit the ${SOLVE_TIMEOUT_S}s limit, so not every cell was tested.`;
    }
    panel.summaryEl.textContent = text;
    panel.summaryEl.classList.toggle('bad', bad);
  }

  /* ----- wiring ----- */

  for (const t of TOGGLES) {
    $(`solver-opt-${t}`).addEventListener('change', () => {
      syncToggles();
      // The table and animation describe the old toggles; do not leave them up.
      if (puzzle && maxTotal) { pause(); clearRun(); setMessage(msg, 'Options changed. Press Run to measure them.'); }
    });
  }
  sizeSel.addEventListener('change', () => { fillDifficulties(); newPuzzle(); });
  diffSel.addEventListener('change', newPuzzle);
  newBtn.addEventListener('click', newPuzzle);
  runBtn.addEventListener('click', run);
  playBtn.addEventListener('click', () => (playing ? pause() : play()));
  stepBtn.addEventListener('click', () => { pause(); setTick(tick + 1); });
  restartBtn.addEventListener('click', () => { pause(); setTick(0); });
  speedSel.addEventListener('change', () => { carry = 0; lastFrame = null; });
  for (const panel of Object.values(panels)) {
    // Each scrubber drives the one shared clock: that is what keeps the two
    // panels on the same timeline while their counters stay independent.
    panel.scrub.addEventListener('input', () => { pause(); setTick(Number(panel.scrub.value)); });
  }

  syncToggles();
  (async () => {
    try {
      fillDifficulties = wirePickers(await puzzleIndex(), sizeSel, diffSel);
      await newPuzzle();
    } catch (e) {
      info.textContent = `Could not reach the puzzle server (${e.message}). Start it with: python app.py`;
    }
  })();
}

/* ---------- boot ---------- */

registerMode('play', {});

let rulesBuilt = false;
registerMode('rules', {
  onShow() {
    if (rulesBuilt) return;
    rulesBuilt = true;
    initRules(document.getElementById('panel-rules'));
  },
});

let solverStarted = false;
registerMode('solver', {
  onShow() {
    if (solverStarted) return;      // first visit only; it loads a puzzle
    solverStarted = true;
    initSolver();
  },
});

initPlay();
