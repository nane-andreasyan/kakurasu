// Pure trace playback: a reducer over the solvers' event streams, plus
// checkpointing so scrubbing backward replays rather than inverts.
//
// No DOM, no fetch, no module-level state, so it imports cleanly under
// `node --test tests/playback.test.js` and a stored checkpoint can never be
// corrupted by a later call.
//
// THE EVENT CONTRACT (binding; the tables live in the module docstrings of
// kakurasu/backtracking.py and kakurasu/sat_solver.py). Every event is
// `{step, kind, payload, explain}` and one kind means exactly one payload
// shape, so this file dispatches on `kind` and indexes the payload without
// guarding. `explain` is written at solve time and is rendered verbatim —
// never reconstructed here.
//
//   backtracking
//     init                n, rows, cols, forward_check, propagate,
//                         white_first, fewest_first
//     domains_ready       total, lines, tightest_line, tightest_index,
//                         tightest_clue, tightest_count, loosest_line,
//                         loosest_index, loosest_clue, loosest_count
//     presearch_summary   count, percent, patterns_remaining, contradiction
//     presearch_conflict  line_kind, index, clue
//     select_cell         row, col
//     assign              row, col, value
//     prune               row, col, value, removed, row_remaining,
//                         col_remaining
//     forced              row, col, value, count, line
//     conflict            row, col, value
//     backtrack           row, col, value
//     solved              nodes
//     exhausted           nodes, timed_out
//   SAT
//     encode_line         line, index, clue, nodes, clauses_added,
//                         total_clauses
//     encode_done         n_vars, n_clauses
//     solve_result        satisfiable, backend, conflicts, decisions,
//                         propagations
//     probe               row, col, value, forced
//     done                solved, timed_out, cells_forced
//
// Rows and columns are 1-indexed in every payload; everything this module
// stores (grid, highlight.cells, highlight.line.index) is 0-indexed.
//
// UNDOING A BRANCH. The solver undoes a branch with one trail rewind, but it
// only emits a single `backtrack` for the cell it decided — the cells that
// propagation forced inside that branch get no event of their own. Replaying
// `backtrack` as "clear this one cell" would therefore leave those forced
// cells standing on the board for the rest of the run. So the state carries
// the same structure the solver does: `assign` opens a frame, `forced`
// records into the open frame, and `backtrack` closes the top frame and
// clears every cell in it. Cells forced before the first branch sit outside
// any frame and are never taken back, which is exactly right.

/** A fresh state. `n`/`clues` are optional: a backtracking `init` supplies
 *  them, but a SAT trace has no such event, so its caller passes them in. */
export function initialState(n = 0, clues = null) {
  return {
    n,
    clues,
    options: null,
    grid: emptyGrid(n),        // null = not decided, 0 = white, 1 = shaded
    forced: emptyGrid(n),      // true where a solver said the cell is forced
    highlight: { role: null, cells: [], line: null },
    explain: '',
    status: 'running',         // 'running' | 'solved' | 'exhausted' | 'done'
    timedOut: false,
    trail: [],                 // open branch frames: { row, col, cells: [[r,c]] }
    stats: {
      // backtracking
      nodes: 0,
      backtracks: 0,
      forced: 0,
      pruned: 0,
      patternsAtStart: null,   // domains_ready: size of every line's domain
      presearchCount: null,
      presearchPercent: null,
      patternsRemaining: null,
      presearchContradiction: false,
      // SAT
      encodedLines: 0,
      bddNodes: 0,
      clauses: 0,
      vars: 0,
      conflicts: null,
      decisions: null,
      propagations: null,
      backend: null,
      probed: 0,
      cellsForced: 0,
    },
  };
}

function emptyGrid(n) {
  return Array.from({ length: n }, () => new Array(n).fill(null));
}

/* ---------- copy-on-write helpers (purity without copying everything) ---------- */

function withGrid(state, writes) {
  // writes: [[r, c, value], ...] into `grid`. Only the touched rows are cloned.
  const grid = state.grid.slice();
  const n = Math.max(state.n, ...writes.map(([r]) => r + 1), ...writes.map((w) => w[1] + 1));
  while (grid.length < n) grid.push(new Array(n).fill(null));
  const touched = new Set(writes.map(([r]) => r));
  for (const r of touched) {
    const row = (grid[r] || []).slice();
    while (row.length < n) row.push(null);
    grid[r] = row;
  }
  for (const [r, c, v] of writes) grid[r][c] = v;
  return { grid, n: Math.max(state.n, n) };
}

function withForced(state, r, c, value, n) {
  const forced = state.forced.slice();
  while (forced.length < n) forced.push(new Array(n).fill(null));
  const row = (forced[r] || []).slice();
  while (row.length < n) row.push(null);
  row[c] = value;
  forced[r] = row;
  return forced;
}

const hl = (role, cells, line = null) => ({ role, cells, line });

/* ---------- the reducer ---------- */

/** Pure: returns a new state, never touches the one it is given. */
export function applyEvent(state, event) {
  const p = event.payload || {};
  const next = { ...state, explain: event.explain || '', highlight: hl(null, []) };
  const stats = { ...state.stats };
  next.stats = stats;

  switch (event.kind) {
    /* ----- backtracking ----- */
    case 'init': {
      const n = p.n;
      return {
        ...initialState(n, { rows: p.rows, cols: p.cols }),
        options: {
          forward_check: p.forward_check,
          propagate: p.propagate,
          white_first: p.white_first,
          fewest_first: p.fewest_first,
        },
        explain: event.explain || '',
      };
    }

    // The opening position: every line's domain straight from its clue,
    // before anything has been ruled out. Fires for every configuration.
    case 'domains_ready':
      stats.patternsAtStart = p.total;
      return next;

    case 'presearch_summary':
      stats.presearchCount = p.count;
      stats.presearchPercent = p.percent;
      stats.patternsRemaining = p.patterns_remaining;
      stats.presearchContradiction = p.contradiction;
      return next;

    case 'presearch_conflict':
      next.highlight = hl('conflict', [], { kind: p.line_kind, index: p.index - 1 });
      return next;

    case 'select_cell':
      next.highlight = hl('select', [[p.row - 1, p.col - 1]]);
      return next;

    case 'assign': {
      const r = p.row - 1;
      const c = p.col - 1;
      Object.assign(next, withGrid(state, [[r, c, p.value]]));
      next.trail = [...state.trail, { row: p.row, col: p.col, cells: [[r, c]] }];
      next.highlight = hl('assign', [[r, c]]);
      stats.nodes += 1;
      return next;
    }

    case 'prune':
      stats.pruned += p.removed;
      next.highlight = hl('prune', [[p.row - 1, p.col - 1]]);
      return next;

    case 'forced': {
      const r = p.row - 1;
      const c = p.col - 1;
      Object.assign(next, withGrid(state, [[r, c, p.value]]));
      next.forced = withForced(state, r, c, true, next.n);
      if (state.trail.length) {
        // Belongs to the open branch, so a backtrack takes it back as well.
        const trail = state.trail.slice();
        const top = trail[trail.length - 1];
        trail[trail.length - 1] = { ...top, cells: [...top.cells, [r, c]] };
        next.trail = trail;
      }
      stats.forced += 1;
      next.highlight = hl('forced', [[r, c]], lineRef(p.line));
      return next;
    }

    case 'conflict':
      next.highlight = hl('conflict', [[p.row - 1, p.col - 1]]);
      return next;

    case 'backtrack': {
      const frame = state.trail[state.trail.length - 1];
      // Fall back to the payload's own cell if the stream starts mid-branch
      // (a truncated trace can drop the matching `assign`).
      const cells = frame ? frame.cells : [[p.row - 1, p.col - 1]];
      Object.assign(next, withGrid(state, cells.map(([r, c]) => [r, c, null])));
      next.forced = state.forced.length
        ? cells.reduce((f, [r, c]) => withForced({ forced: f }, r, c, null, next.n), state.forced)
        : state.forced;
      next.trail = state.trail.slice(0, -1);
      next.highlight = hl('backtrack', [[p.row - 1, p.col - 1]]);
      stats.backtracks += 1;
      return next;
    }

    case 'solved':
      next.status = 'solved';
      stats.nodes = p.nodes;
      return next;

    case 'exhausted':
      next.status = 'exhausted';
      next.timedOut = p.timed_out;
      stats.nodes = p.nodes;
      return next;

    /* ----- SAT ----- */
    case 'encode_line':
      stats.encodedLines += 1;
      stats.bddNodes += p.nodes;
      stats.clauses = p.total_clauses;
      next.highlight = hl('encode', [], { kind: p.line, index: p.index - 1 });
      return next;

    case 'encode_done':
      stats.vars = p.n_vars;
      stats.clauses = p.n_clauses;
      return next;

    case 'solve_result':
      stats.conflicts = p.conflicts;
      stats.decisions = p.decisions;
      stats.propagations = p.propagations;
      stats.backend = p.backend;
      stats.satisfiable = p.satisfiable;
      return next;

    case 'probe': {
      const r = p.row - 1;
      const c = p.col - 1;
      Object.assign(next, withGrid(state, [[r, c, p.value]]));
      next.forced = withForced(state, r, c, !!p.forced, next.n);
      stats.probed += 1;
      if (p.forced) stats.cellsForced += 1;
      next.highlight = hl('probe', [[r, c]]);
      return next;
    }

    case 'done':
      next.status = 'done';
      next.timedOut = p.timed_out;
      stats.cellsForced = p.cells_forced;
      stats.solved = p.solved;
      return next;

    default:
      // An unknown kind still carries its explain; dropping the run would be
      // a worse failure than showing one unillustrated sentence.
      return next;
  }
}

function lineRef(line) {
  // `forced`'s `line` is prose: "row 4" / "column 11".
  const m = /^(row|column)\s+(\d+)$/.exec(String(line || ''));
  return m ? { kind: m[1] === 'row' ? 'row' : 'col', index: Number(m[2]) - 1 } : null;
}

/** Fold `events` into `start` (a fresh state by default). */
export function applyAll(events, start = initialState()) {
  let s = start;
  for (const e of events) s = applyEvent(s, e);
  return s;
}

/** Map from event index -> state after that event, one per `interval` events.
 *  Backward scrubbing restarts from the nearest earlier entry (spec 11.2). */
export function buildCheckpoints(events, interval = 500, start = initialState()) {
  const cps = new Map();
  let s = start;
  for (let i = 0; i < events.length; i++) {
    s = applyEvent(s, events[i]);
    if ((i + 1) % interval === 0) cps.set(i, s);
  }
  return cps;
}

/** State after `events[0..index]`. `index < 0` is the state before step 1.
 *  Reads checkpoints but never writes to them, and `applyEvent` is pure, so
 *  the order the indices are asked for cannot change the answer. */
export function stateAt(events, index, checkpoints, start = initialState()) {
  let from = -1;
  let s = start;
  if (checkpoints) {
    for (const key of checkpoints.keys()) {
      if (key <= index && key > from) { from = key; s = checkpoints.get(key); }
    }
  }
  for (let i = from + 1; i <= index && i < events.length; i++) s = applyEvent(s, events[i]);
  return s;
}

/* ---------- small pure helpers the panel renders ---------- */

/**
 * Thousands-grouped number, or an em dash when there is no number.
 *
 * A metric key the server does not send arrives as `undefined` and used to
 * render as the literal "NaN" — which happened for real when a long-running
 * dev server still had the pre-change module loaded and returned a metrics
 * object missing the keys added since it booted. An em dash says "no value"
 * without looking like arithmetic went wrong.
 *
 * `null` and `''` are treated as absent rather than as zero: `Number(null)`
 * is 0 in JavaScript, which would turn an unknown metric into a confident
 * "0". `traced_runtime_ms` is genuinely null whenever the traced pass was
 * skipped, so this is not hypothetical.
 */
export const num = (v) => (v === null || v === '' ? NaN : Number(v));
export const fmt = (n) => (Number.isFinite(num(n))
  ? num(n).toLocaleString('en-US')
  : '—');

/**
 * The SAT panel's closing sentence, as { text, bad }.
 *
 * A pure function so the no-grid cases can be tested; they are the ones that
 * were wrong, and they are the ones a browser almost never shows. The order
 * of the branches is the whole content: **every path that produced no grid
 * must be taken before the one that opens "Solved by"**. That opener used to
 * be unconditional, then guarded by `!timed_out`, which still let a run that
 * timed out before solving announce itself as solved.
 *
 * `backend` is the display name, `limit` the timeout in seconds.
 */
export function satSummaryText(resp, n, backend, limit) {
  const m = resp.metrics || {};
  const cells = n * n;
  const free = cells - num(m.cells_forced_by_probing);
  const lead = `${fmt(m.conflicts)} dead ends and ${fmt(m.decisions)} guesses`;

  if (resp.invalid) {
    return { bad: true, text:
      `${backend} returned a grid that does not satisfy the clues, so it is `
      + 'not shown. ⚠ This is a solver defect.' };
  }
  if (!resp.solution) {
    if (resp.timed_out) {
      return { bad: false, text:
        `No grid: the ${limit}s limit ran out before ${backend} finished `
        + 'solving, so it is unknown whether this puzzle has a solution. '
        + `It got as far as ${lead}.` };
    }
    return { bad: false, text:
      `${backend} proved these clues contradictory: no arrangement of shaded `
      + 'cells satisfies all of them at once, so this puzzle has no solution. '
      + `Reaching that took ${lead}.` };
  }

  let text = `Solved by ${backend}. ${fmt(m.cells_forced_by_probing)} of `
    + `${fmt(cells)} cells are pinned down by the logic alone. Along the way `
    + `it hit ${lead.replace(' and ', ' and made ')}.`;
  // The probing cost belongs HERE, not in the metrics table. That table's one
  // job is a like-for-like comparison, and backtracking does no equivalent
  // work — but probing is most of what this panel just animated (81 of 102
  // events on a 9x9), so a reader who watched it needs the number somewhere.
  if (Number.isFinite(num(m.probe_ms)) && num(m.probe_ms) > 0) {
    text += ` Testing all ${fmt(cells)} cells that way cost `
      + `${durationText(m.probe_ms)} on top of the solve, which the metrics `
      + 'table leaves out of the comparison.';
  }
  if (num(m.conflicts) === 0 && num(m.decisions) === 0) {
    text += ' This one needed no guessing at all — that is this small puzzle '
      + 'being easy, not the approach being magic: a typical 6×6 takes 57 dead '
      + 'ends and a typical 9×9 takes 570.';
  }
  // Spec 7.3: on a unique puzzle every cell is forced. A free cell is a real
  // defect, but only a claim worth making when probing actually finished.
  if (m.probe_complete === false) {
    return { bad: false, text: text
      + ` Probing hit the ${limit}s limit, so not every cell was tested.` };
  }
  if (free > 0) {
    return { bad: true, text: text
      + ` ⚠ ${fmt(free)} cells are NOT forced, so this puzzle has more than `
      + 'one solution. That is a generator defect, not a display quirk.' };
  }
  if (resp.timed_out) {
    // Budget blown, yet grid and uniqueness check both complete: the solve
    // cannot be interrupted once started, so this is a normal outcome.
    return { bad: false, text: text
      + ` It ran past the ${limit}s limit — the solve cannot be interrupted `
      + 'once started — but finished, so this result is complete.' };
  }
  return { bad: false, text };
}

/**
 * A duration, with enough significant figures to stay informative.
 *
 * One decimal place is right at 13x13, but the Time to a solution row breaks
 * a run into phases, and on a small puzzle every phase is under a
 * millisecond — four numbers all reading "0.0 ms" say nothing.
 */
export function durationText(x) {
  const v = num(x);
  if (!Number.isFinite(v)) return '\u2014';
  const places = v === 0 ? 1 : Math.abs(v) < 0.1 ? 3 : Math.abs(v) < 1 ? 2 : 1;
  return `${v.toFixed(places)} ms`;
}

/**
 * "2.4 ms total \u2014 0.7 ms listing shadings, 0.2 ms narrowing them, 1.5 ms searching"
 *
 * The total LEADS. It is the only number being compared across the two
 * columns, so a reader scanning the row should hit it first; the phases are
 * the explanation of it, not the route to it. Written the other way round
 * ("a + b + c = total") the comparable figure landed at the end of a long
 * cell, different distances into each column.
 *
 * `parts` is [value, what-it-was-spent-on] pairs. A part whose value is
 * missing still prints, as an em dash: dropping it would silently change what
 * the phases add up to.
 */
export function phaseLine(total, parts, { lead = 'total', tail = '' } = {}) {
  const body = parts.map(([v, what]) => `${durationText(v)} ${what}`).join(', ');
  const head = `${durationText(total)} ${lead}`;
  return body ? `${head} \u2014 ${body}${tail}` : `${head}${tail}`;
}

/**
 * A count and its share of a total, as one sentence:
 * "11 guesses broke a clue — 12.0% of every guess it tried".
 *
 * Three cases, and the middle one is the reason this exists:
 *
 * - Either value absent -> "—". An out-of-date server answers without the
 *   newest keys, and a dash says "not known" without claiming a number.
 * - `total` is zero -> `none`, in words. A share of nothing is not missing
 *   data: it means the solver never made a choice of that kind. Propagation
 *   alone settles small puzzles, so backtracking reaches zero nodes often,
 *   and a bare percentage renders that as "0 guesses broke a clue — — of
 *   every guess it tried", which reads like two bugs rather than a result.
 * - Otherwise the sentence, with `singular` when the count is exactly one.
 */
export function shareLine(count, total, { singular, plural, tail, none }) {
  const c = num(count);
  const t = num(total);
  if (!Number.isFinite(c) || !Number.isFinite(t)) return '—';
  if (t === 0) return none;
  return `${fmt(c)} ${c === 1 ? singular : plural} — `
    + `${((100 * c) / t).toFixed(1)}% ${tail}`;
}

/**
 * "showing 20,000 of 143,902 steps", or null when there is nothing to say.
 *
 * Deliberately NOT keyed off `truncated` alone. A disabled recorder returns
 * `truncated: false` with the real `total`, which is honest (it kept no
 * events, so it dropped none from a kept set) but would print "showing 0 of
 * 143,902". An empty trace is the caller's "no events" case, not a
 * truncation banner.
 */
export function traceBanner(trace) {
  const kept = trace.events.length;
  if (kept === 0) return null;
  if (kept >= trace.total) return null;
  return `showing ${fmt(kept)} of ${fmt(trace.total)} steps`;
}

/** Steps the trace skips immediately before `events[i]` (0 when contiguous). */
export function gapBefore(events, i) {
  if (i <= 0) return 0;
  return Math.max(0, events[i].step - events[i - 1].step - 1);
}

/**
 * One panel's transport readout at shared tick `tick`.
 *
 * Both panels advance on the same clock, so a panel whose trace is shorter
 * stops at its own total and reports the distance the other side has run
 * since. That gap is the whole point of the dual transport (spec 11.2) and
 * must not be normalised away.
 */
/**
 * The readout with the "stepped on its own" note applied, or not.
 *
 * A panel that has been moved by its own Step/scrubber is no longer on the
 * shared clock and says so. But a panel with an empty trace has nothing to
 * step through, and one stray click on its Step button used to leave it
 * reading "no steps to play — stepped on its own". Nothing was stepped.
 */
export function panelStatusText(status, manual, total) {
  return status.text + (manual && total ? ' — stepped on its own' : '');
}

export function panelStatus(tick, total, playing = false) {
  // A trace with no events was not "finished" — it was never recorded (the
  // untraced pass timed out, so the server skipped the traced one). Saying
  // "done" there, and later "finished 4,067 steps ago", would be a lie.
  if (total === 0) return { step: 0, done: false, text: 'no steps to play' };
  const step = Math.min(tick, total);
  if (step < total) return { step, done: false, text: `step ${fmt(step)} / ${fmt(total)}${playing ? ' — running' : ''}` };
  const ago = tick - total;
  return {
    step,
    done: true,
    text: `step ${fmt(total)} / ${fmt(total)}  ✓ done`
      + (ago > 0 ? ` — finished ${fmt(ago)} steps ago` : ''),
  };
}
