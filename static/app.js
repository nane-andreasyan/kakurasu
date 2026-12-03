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
  traceBanner, gapBefore, panelStatus, panelStatusText, fmt, num, shareLine,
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
  const skipBtn = $('solver-skip');

  let fillDifficulties = () => {};
  let puzzle = null;       // { n, clues, difficulty, ... }
  let token = 0;           // discards responses from superseded requests
  let tick = 0;            // shared clock: events played so far
  let maxTotal = 0;
  let playing = false;
  let raf = null, lastFrame = null, carry = 0;
  let forwardCheckPref = true;   // remembered while `propagate` greys it out
  // The finished run's numbers, held back until the clock reaches the end.
  // Both the metrics table and each panel's summary describe the COMPLETED
  // search, so showing them at step 0 both spoils the comparison and reads as
  // a bug ("0 nodes explored" while you are still stepping).
  let pending = null;
  let metricsShown = false;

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
      // This panel's own position, and whether it was moved by hand. Spec 11.2
      // gives each panel its own counter and scrubber driven by one shared
      // Play; stepping a panel on its own detaches it from that shared clock
      // until the next shared control is used.
      pos: 0,
      manual: false,
      shown: false,         // is this run's summary currently revealed?
      stepBtn: $(`solver-${key}-step`),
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
      ? 'Forward-check is greyed out because Propagate is on, and Propagate already does '
        + 'everything Forward-check does before going further. Ticking both gives exactly '
        + 'the same search as Propagate alone.'
      : '';
  }

  const options = () =>
    Object.fromEntries(TOGGLES.map((t) => [t, $(`solver-opt-${t}`).checked]));

  /* ----- loading a puzzle ----- */

  const busy = (b) =>
    [runBtn, newBtn, sizeSel, diffSel, playBtn, stepBtn, restartBtn, skipBtn,
      ...Object.values(panels).map((p) => p.stepBtn)]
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
    pending = null;          // before setTick, or it would reveal a dead run
    metricsShown = false;
    for (const panel of Object.values(panels)) { resetPanel(panel, puzzle); panel.shown = false; }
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
      pending = { bt, sat, n: puzzle.n };
      holdResults();
      setTick(0);   // with no events to play this reaches the end at once
      setMessage(msg, maxTotal
        ? 'Ready. Press Play, or step either panel on its own.'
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
    panel.pos = 0;
    panel.manual = false;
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

  /** Move the shared clock. Re-attaches every panel to it. */
  function setTick(value) {
    tick = Math.max(0, Math.min(maxTotal, Math.round(value)));
    for (const panel of Object.values(panels)) {
      panel.manual = false;
      panel.pos = Math.min(tick, panel.total);
      seek(panel, panel.pos);
      render(panel);
    }
    tickEl.textContent = maxTotal ? `clock ${fmt(tick)} / ${fmt(maxTotal)}` : '';
    if (tick >= maxTotal) pause();
    syncResults();
  }

  /**
   * Move one panel on its own, leaving the other where it is. The shared clock
   * is untouched, so pressing Play or Restart pulls both panels back onto it.
   */
  function setPanelPos(panel, value) {
    pause();
    panel.manual = true;
    panel.pos = Math.max(0, Math.min(panel.total, Math.round(value)));
    seek(panel, panel.pos);
    render(panel);
    syncResults();
  }

  /**
   * Show a finished run's totals only once the clock has actually reached that
   * run's end, and hide them again if it is scrubbed back. Each panel is
   * judged on its own length, so the shorter run reports as soon as it is
   * done rather than waiting for the longer one.
   */
  function syncResults() {
    if (!pending) return;
    for (const key of ['bt', 'sat']) {
      const panel = panels[key];
      // A panel with no recorded steps has nothing to play, so it reports at
      // once rather than waiting on the other panel's clock.
      const done = panel.total === 0 || panel.pos >= panel.total;
      if (done === panel.shown) continue;
      panel.shown = done;
      if (!done) {
        panel.summaryEl.textContent = 'Totals appear once this run reaches its last step.';
        panel.summaryEl.classList.remove('bad');
      } else if (key === 'bt') {
        panel.summaryEl.textContent = btSummary(pending.bt);
      } else {
        satSummary(panel, pending.sat, pending.n);
      }
    }
    // The table compares both runs, so it waits for both to have finished —
    // however they got there, shared clock or stepped one at a time.
    const done = Object.values(panels).every((p) => p.shown);
    if (done !== metricsShown) {
      metricsShown = done;
      if (done) fillMetrics(pending.bt.metrics, pending.sat.metrics);
      else holdMetrics();
    }
  }

  /** The metrics table before the animation has finished. */
  function holdMetrics() {
    metricsBody.textContent = '';
    const tr = document.createElement('tr');
    const td = document.createElement('td');
    td.colSpan = 3;
    td.className = 'held';
    td.textContent = 'Results appear when both runs finish. Choose Skip to end to see them now.';
    tr.append(td);
    metricsBody.append(tr);
  }

  /** Put every panel and the table back into the "not finished yet" state. */
  function holdResults() {
    metricsShown = false;
    for (const panel of Object.values(panels)) panel.shown = false;
    holdMetrics();
    for (const panel of Object.values(panels)) {
      panel.summaryEl.textContent = 'Totals appear once this run reaches its last step.';
      panel.summaryEl.classList.remove('bad');
    }
  }

  function render(panel) {
    const st = panel.state;
    // While the panel follows the shared clock, pass that clock in so a short
    // run can report how far ahead it finished (spec 11.2). Once it has been
    // stepped on its own that comparison is meaningless, so pass its own
    // position and let it report a plain "done".
    const status = panelStatus(panel.manual ? panel.pos : tick, panel.total,
                               playing && !panel.manual);
    panel.statusEl.textContent = panelStatusText(status, panel.manual, panel.total);
    panel.statusEl.classList.toggle('done', status.done && panel.total > 0);
    panel.scrub.value = String(panel.pos);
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

  // PySAT names its backends after the library and version (e.g. "Cadical153").
  // That tells a reader nothing, so show the solver's ordinary name and say
  // what it is.
  const BACKEND_NAMES = { Cadical153: 'CaDiCaL', Glucose42: 'Glucose', Minisat22: 'MiniSat' };
  const backendName = (b) =>
    `${BACKEND_NAMES[b] || b}, an off-the-shelf SAT solver we hand the formula to`;

  // One decimal is enough at 13x13, but the Runtime row now breaks a run into
  // phases, and on a small puzzle every phase is under a millisecond — four
  // numbers all reading "0.0 ms" say nothing. Keep two significant figures.
  const ms = (x) => {
    const v = num(x);
    if (!Number.isFinite(v)) return '—';
    const places = v === 0 ? 1 : Math.abs(v) < 0.1 ? 3 : Math.abs(v) < 1 ? 2 : 1;
    return `${v.toFixed(places)} ms`;
  };
  const minusPhase = (total, part) => {
    const rest = num(total) - num(part);
    // Separately-taken timings, so rounding can leave a part a hair over the
    // whole. Never print a negative duration, and keep the em dash when
    // either side is missing — see fmt() in playback.js for how that happens.
    return Number.isFinite(rest) ? Math.max(0, rest) : NaN;
  };
  // Search time is what is left of the run once the two phases that precede
  // the first guess are taken out. The server times those two directly rather
  // than the search, because they are the ones with a clean start and end.
  const searchMs = (bt) => minusPhase(bt.runtime_ms,
    num(bt.setup_ms) + num(bt.presearch_ms));
  // SAT's comparable total EXCLUDES probing. Backtracking returns the first
  // solution it finds and never checks whether a second exists; SAT then
  // probes all n*n cells to prove uniqueness. At 15x15 that probing is 90% of
  // SAT's runtime, so counting it here would not compare the same task — it
  // is the same conflation the benchmark's solve-rate chart had. Subtracting
  // from runtime_ms rather than adding encode_ms + solve_ms keeps the solver
  // construction, which is real work on the way to a solution.
  const satToSolutionMs = (sat) => minusPhase(sat.runtime_ms, sat.probe_ms);
  // Building the backend with the clauses is timed by neither encode_ms nor
  // solve_ms, and at 5x5 it is most of the run (0.7 ms against 0.2 ms for the
  // other two together). Deriving it keeps the row's arithmetic true: without
  // it the cell read "0.16 ms + 0.021 ms = 0.90 ms".
  const satHandoffMs = (sat) => minusPhase(satToSolutionMs(sat),
    num(sat.encode_ms) + num(sat.solve_ms));

  function fillMetrics(bt, sat) {
    // Row names are fixed by spec section 9; the gloss under each one is what
    // makes them readable by someone who has not read the spec.
    const rows = [
      ['Time to a solution', 'From the clues to a solved grid, counting each '
        + 'approach’s own setup. SAT’s uniqueness check is listed after the '
        + 'total and left out of it: backtracking stops at the first solution '
        + 'it finds and never proves there is no second one, so counting that '
        + 'work against SAT would not compare the same task.',
        // Was "N ms searching" for the whole of runtime_ms. That covered
        // building the domains and propagating too — and on a puzzle
        // propagation settles outright, it labelled a run with zero nodes
        // "searching".
        `${ms(bt.setup_ms)} listing each line’s shadings `
        + `+ ${ms(bt.presearch_ms)} narrowing them `
        + `+ ${ms(searchMs(bt))} searching = ${ms(bt.runtime_ms)}`,
        `${ms(sat.encode_ms)} writing the puzzle out as logic `
        + `+ ${ms(satHandoffMs(sat))} loading it into ${BACKEND_NAMES[sat.backend] || sat.backend} `
        + `+ ${ms(sat.solve_ms)} solving it = ${ms(satToSolutionMs(sat))}`
        + `, then ${ms(sat.probe_ms)} more proving it unique (not counted)`],
      ['Conflicts', 'How often each ran into a dead end, against the number of '
        + 'choices it made. Backtracking’s share is literal: that many of its '
        + 'own guesses broke a clue. SAT’s is a rate between two counters — a '
        + 'conflict there can follow a whole chain of decisions, so it does '
        + 'not name which ones were wrong.',
        shareLine(bt.conflicts, bt.nodes_explored, {
          singular: 'guess broke a clue outright',
          plural: 'guesses broke a clue outright',
          tail: 'of every guess it tried',
          none: 'It never guessed, so nothing could break — narrowing alone '
            + 'settled the grid',
        }),
        shareLine(sat.conflicts, sat.decisions, {
          singular: 'contradiction reached',
          plural: 'contradictions reached',
          tail: 'as many as the decisions it made — a rate, not a verdict on '
            + 'any one decision. Each conflict becomes a new rule that stops '
            + 'it happening again',
          none: 'It never had to decide, so it never hit a contradiction — the '
            + 'rules alone forced every cell',
        })],
      // "Work before search" was dropped here. It reported each solver's
      // pre-search phases as a share of its own runtime — which is the Time
      // to a solution row's own numbers restated as a ratio, not a fourth
      // measurement. Three rows that each say something are worth more than
      // four where one is arithmetic on another.
      ['Propagations', 'The units differ. Backtracking counts cells and SAT counts true/false assignments.',
        `${fmt(bt.cells_forced_by_propagation)} cells settled by narrowing alone`,
        `${fmt(sat.propagations)} values forced because only one option was left`],
    ];
    metricsBody.textContent = '';
    for (const [name, gloss, a, b] of rows) {
      const tr = document.createElement('tr');
      const th = document.createElement('th');
      th.scope = 'row';
      th.textContent = name;
      const g = document.createElement('span');
      g.className = 'metric-gloss';
      g.textContent = gloss;
      th.append(g);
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
    // "Finished after ..." was printed even for a run that ran out of time,
    // one clause before admitting the result is incomplete. A node is one
    // value tried at a cell, so on a 64-cell board the count runs to millions
    // and "cells tried" read as nonsense; say what is actually counted.
    const verb = resp.timed_out ? 'Gave up after trying' : 'Finished after trying';
    const parts = [`${verb} ${fmt(m.nodes_explored)} cell values, `
      + `undoing ${fmt(m.backtracks)} guesses, and ruling out `
      + `${fmt(m.patterns_pruned)} ways of filling a line.`];
    if (m.solved_by_propagation_alone) {
      parts.push('Narrowing alone settled every cell, so it never had to guess once.');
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
    // "Solved by ..." used to open every summary, including the one for clues
    // the solver had just proved contradictory. btSummary has always had this
    // branch; this side did not. Only reachable with hand-made clues, since
    // the corpus and the generator both only ever produce solvable boards.
    if (!resp.solution && !resp.timed_out && !resp.invalid) {
      panel.summaryEl.textContent =
        `${backendName(m.backend)} proved these clues contradictory: no `
        + 'arrangement of shaded cells satisfies all of them at once, so this '
        + 'puzzle has no solution. Reaching that took '
        + `${fmt(m.conflicts)} dead ends and ${fmt(m.decisions)} guesses.`;
      panel.summaryEl.classList.remove('bad');
      return;
    }
    let text = `Solved by ${backendName(m.backend)}. ${fmt(m.cells_forced_by_probing)} of `
      + `${fmt(n * n)} cells are pinned down by the logic alone. Along the way it hit `
      + `${fmt(m.conflicts)} dead ends and made ${fmt(m.decisions)} guesses.`;
    if (m.conflicts === 0 && m.decisions === 0) {
      text += ' This one needed no guessing at all — that is this small puzzle being easy, '
        + 'not the approach being magic: a typical 6×6 takes 57 dead ends and a typical '
        + '9×9 takes 570.';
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
    } else if (resp.timed_out && m.probe_complete === false) {
      text += ` Probing hit the ${SOLVE_TIMEOUT_S}s limit, so not every cell was tested.`;
    } else if (resp.timed_out) {
      // The budget expired, but probing finished: the grid and the uniqueness
      // check are both complete. Saying "not every cell was tested" here
      // would be false. The solve itself cannot be interrupted, so overrunning
      // and still finishing is a normal outcome, not a failure.
      text += ` It ran past the ${SOLVE_TIMEOUT_S}s limit — the solve cannot be `
        + 'interrupted once started — but finished, so this result is complete.';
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
  skipBtn.addEventListener('click', () => { pause(); setTick(maxTotal); });
  speedSel.addEventListener('change', () => { carry = 0; lastFrame = null; });
  for (const panel of Object.values(panels)) {
    // Each scrubber and Step moves only its own panel (spec 11.2). The shared
    // Play / Restart / Skip put both back on one clock.
    panel.scrub.addEventListener('input', () => setPanelPos(panel, Number(panel.scrub.value)));
    panel.stepBtn.addEventListener('click', () => setPanelPos(panel, panel.pos + 1));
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
