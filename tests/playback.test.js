import test from 'node:test';
import assert from 'node:assert/strict';
import {
  initialState, applyEvent, applyAll, stateAt, buildCheckpoints,
  traceBanner, panelStatus, panelStatusText, gapBefore, fmt, num, shareLine,
  satSummaryText, durationText, phaseLine,
} from '../static/playback.js';

/* ------------------------------------------------------------------ *
 * A deterministic stand-in for a backtracking trace. Shapes match the *
 * payload tables in kakurasu/backtracking.py exactly (row/col, not    *
 * r/c), because the reducer is only useful if it reads the real keys. *
 * ------------------------------------------------------------------ */
const N = 6;

function makeSyntheticTrace(count) {
  const events = [];
  const push = (kind, payload) =>
    events.push({ step: events.length, kind, payload, explain: `${kind} #${events.length}` });

  push('init', {
    n: N, rows: [3, 7, 2, 9, 4, 11], cols: [5, 6, 1, 8, 10, 2],
    forward_check: true, propagate: true, white_first: true, fewest_first: true,
  });
  push('presearch_summary', {
    count: 2, percent: (2 * 100) / (N * N), patterns_remaining: 404, contradiction: false,
  });

  let seed = 7;
  const rnd = () => { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed / 0x80000000; };
  const cell = () => [Math.floor(rnd() * N) + 1, Math.floor(rnd() * N) + 1];
  const stack = [];

  while (events.length < count) {
    if (stack.length === 0 || (stack.length < N && rnd() < 0.58)) {
      const [row, col] = cell();
      const value = rnd() < 0.5 ? 1 : 0;
      push('select_cell', { row, col });
      push('assign', { row, col, value });
      stack.push({ row, col, value });
      if (rnd() < 0.5) {
        push('prune', {
          row, col, value, removed: 3, row_remaining: 12, col_remaining: 9,
        });
      }
      // Propagation forces extra cells inside this branch; a backtrack has to
      // take them back too, and the trace never says so explicitly.
      if (rnd() < 0.5) {
        const [fr, fc] = cell();
        push('forced', {
          row: fr, col: fc, value: rnd() < 0.5 ? 1 : 0, count: 3, line: `row ${fr}`,
        });
      }
    } else {
      const top = stack.pop();
      if (rnd() < 0.4) push('conflict', top);
      push('backtrack', top);
    }
  }
  return events.slice(0, count);
}

/* ---------------- the brief's four tests (R3 applied) ---------------- */

test('stateAt matches sequential application at every index', () => {
  const events = makeSyntheticTrace(1200);
  const cps = buildCheckpoints(events, 500);
  for (const i of [0, 1, 499, 500, 501, 999, 1199]) {
    assert.deepEqual(stateAt(events, i, cps), applyAll(events.slice(0, i + 1)));
  }
});

test('scrubbing backward lands on the same state as arriving forward', () => {
  const events = makeSyntheticTrace(1200);
  const cps = buildCheckpoints(events, 500);
  stateAt(events, 1199, cps);  // arrive at the end first, then scrub back
  assert.deepEqual(stateAt(events, 300, cps), applyAll(events.slice(0, 301)));
});

test('a backtrack event restores the cell it undoes', () => {
  const s = applyAll([
    { kind: 'assign', payload: { row: 1, col: 1, value: 1 } },
    { kind: 'backtrack', payload: { row: 1, col: 1, value: 1 } },
  ]);
  assert.equal(s.grid[0][0], null);
});

test('buildCheckpoints on a trace shorter than the interval still works', () => {
  const cps = buildCheckpoints(makeSyntheticTrace(10), 500);
  assert.ok(cps instanceof Map);
  assert.deepEqual([...cps.keys()], []);  // nothing to check point yet
});

test('buildCheckpoints places one checkpoint per interval', () => {
  const events = makeSyntheticTrace(1200);
  assert.deepEqual([...buildCheckpoints(events, 500).keys()], [499, 999]);
  assert.deepEqual([...buildCheckpoints(events, 300).keys()], [299, 599, 899, 1199]);
});

/* ---------------- the reducer against the real contract ---------------- */

test('backtracking undoes the cells propagation forced inside the branch', () => {
  const s = applyAll([
    { kind: 'init', payload: { n: 3, rows: [0, 0, 0], cols: [0, 0, 0] } },
    { kind: 'assign', payload: { row: 1, col: 1, value: 1 } },
    { kind: 'forced', payload: { row: 2, col: 2, value: 1, count: 1, line: 'row 2' } },
    { kind: 'forced', payload: { row: 3, col: 3, value: 0, count: 1, line: 'row 3' } },
    { kind: 'backtrack', payload: { row: 1, col: 1, value: 1 } },
  ]);
  assert.deepEqual(s.grid, [
    [null, null, null], [null, null, null], [null, null, null],
  ]);
});

test('cells forced before any branch survive a later backtrack', () => {
  const s = applyAll([
    { kind: 'init', payload: { n: 2, rows: [0, 0], cols: [0, 0] } },
    { kind: 'forced', payload: { row: 1, col: 1, value: 1, count: 1, line: 'row 1' } },
    { kind: 'assign', payload: { row: 2, col: 2, value: 1 } },
    { kind: 'backtrack', payload: { row: 2, col: 2, value: 1 } },
  ]);
  assert.deepEqual(s.grid, [[1, null], [null, null]]);
});

test('nested branches unwind one frame per backtrack', () => {
  const evs = [
    { kind: 'init', payload: { n: 2, rows: [0, 0], cols: [0, 0] } },
    { kind: 'assign', payload: { row: 1, col: 1, value: 1 } },
    { kind: 'assign', payload: { row: 1, col: 2, value: 1 } },
    { kind: 'backtrack', payload: { row: 1, col: 2, value: 1 } },
  ];
  assert.deepEqual(applyAll(evs).grid, [[1, null], [null, null]]);
  assert.deepEqual(
    applyAll([...evs, { kind: 'backtrack', payload: { row: 1, col: 1, value: 1 } }]).grid,
    [[null, null], [null, null]],
  );
});

test('nodes and backtracks count assign and backtrack events', () => {
  const events = makeSyntheticTrace(1200);
  const s = applyAll(events);
  assert.equal(s.stats.nodes, events.filter((e) => e.kind === 'assign').length);
  assert.equal(s.stats.backtracks, events.filter((e) => e.kind === 'backtrack').length);
  assert.ok(s.stats.nodes > 0 && s.stats.backtracks > 0);
});

test('a trace with no presearch_summary still replays (propagation timed out)', () => {
  // Hazard 2: pre-search propagation can time out, and then the trace goes
  // init -> exhausted with nothing in between.
  const s = applyAll([
    { kind: 'init', payload: { n: 2, rows: [1, 1], cols: [1, 1] } },
    { kind: 'select_cell', payload: { row: 1, col: 1 } },
    { kind: 'exhausted', payload: { nodes: 0, timed_out: true } },
  ]);
  assert.equal(s.stats.presearchCount, null);
  assert.equal(s.status, 'exhausted');
  assert.equal(s.timedOut, true);
});

test('presearch_conflict is recorded without ending the run', () => {
  const s = applyAll([
    { kind: 'init', payload: { n: 2, rows: [9, 0], cols: [0, 0] } },
    { kind: 'presearch_conflict', payload: { line_kind: 'row', index: 1, clue: 9 } },
  ]);
  assert.deepEqual(s.highlight.line, { kind: 'row', index: 0 });
  assert.equal(s.status, 'running');
});

test('solved records the final node count and status', () => {
  const s = applyAll([
    { kind: 'init', payload: { n: 2, rows: [0, 0], cols: [0, 0] } },
    { kind: 'solved', payload: { nodes: 41 } },
  ]);
  assert.equal(s.status, 'solved');
  assert.equal(s.stats.nodes, 41);
});

test('applyEvent keeps the event explain verbatim', () => {
  const s = applyEvent(initialState(), {
    kind: 'select_cell', payload: { row: 2, col: 3 }, explain: 'Because of the clue.',
  });
  assert.equal(s.explain, 'Because of the clue.');
  assert.deepEqual(s.highlight, { role: 'select', cells: [[1, 2]], line: null });
});

test('applyEvent does not mutate the state it is given', () => {
  // Checkpoints hand out stored states; a mutating reducer would corrupt them.
  const before = applyAll([
    { kind: 'init', payload: { n: 2, rows: [0, 0], cols: [0, 0] } },
    { kind: 'assign', payload: { row: 1, col: 1, value: 1 } },
  ]);
  const snapshot = JSON.stringify(before);
  applyEvent(before, { kind: 'assign', payload: { row: 2, col: 2, value: 1 } });
  applyEvent(before, { kind: 'backtrack', payload: { row: 1, col: 1, value: 1 } });
  assert.equal(JSON.stringify(before), snapshot);
});

test('an unknown event kind is ignored rather than thrown on', () => {
  const s = applyAll([{ kind: 'something_new', payload: {}, explain: 'hello' }]);
  assert.equal(s.explain, 'hello');
});

/* ---------------- the SAT side of the contract ---------------- */

test('the SAT trace fills the grid from probe events and ends done', () => {
  const s = applyAll([
    { kind: 'encode_line', payload: { line: 'row', index: 1, clue: 1, nodes: 4, clauses_added: 6, total_clauses: 6 } },
    { kind: 'encode_line', payload: { line: 'col', index: 2, clue: 2, nodes: 3, clauses_added: 5, total_clauses: 11 } },
    { kind: 'encode_done', payload: { n_vars: 17, n_clauses: 11 } },
    { kind: 'solve_result', payload: { satisfiable: true, backend: 'Cadical153', conflicts: 0, decisions: 0, propagations: 9 } },
    { kind: 'probe', payload: { row: 1, col: 1, value: 1, forced: true } },
    { kind: 'probe', payload: { row: 2, col: 2, value: 0, forced: false } },
    { kind: 'done', payload: { solved: true, timed_out: false, cells_forced: 1 } },
  ], initialState(2));
  assert.deepEqual(s.grid, [[1, null], [null, 0]]);
  assert.equal(s.stats.encodedLines, 2);
  assert.equal(s.stats.bddNodes, 7);
  assert.equal(s.stats.clauses, 11);
  assert.equal(s.stats.vars, 17);
  assert.equal(s.stats.conflicts, 0);
  assert.equal(s.stats.propagations, 9);
  assert.equal(s.stats.backend, 'Cadical153');
  assert.equal(s.stats.probed, 2);
  assert.equal(s.stats.cellsForced, 1);
  assert.equal(s.status, 'done');
  assert.equal(s.forced[0][0], true);
  assert.equal(s.forced[1][1], false);  // probed and NOT forced: a uniqueness defect
});

test('encode_line highlights the line it is encoding, zero-indexed', () => {
  const s = applyAll(
    [{ kind: 'encode_line', payload: { line: 'col', index: 3, clue: 2, nodes: 1, clauses_added: 1, total_clauses: 1 } }],
    initialState(4),
  );
  assert.deepEqual(s.highlight.line, { kind: 'col', index: 2 });
  assert.deepEqual(s.highlight.cells, []);
});

/* ---------------- UI-facing pure helpers ---------------- */

test('the truncation banner needs events, not just the truncated flag', () => {
  // Hazard 1: a disabled recorder reports truncated:false with a huge total.
  assert.equal(traceBanner({ events: [], truncated: false, total: 143902 }), null);
  assert.equal(
    traceBanner({ events: new Array(20000).fill(0), truncated: true, total: 143902 }),
    'showing 20,000 of 143,902 steps',
  );
  assert.equal(traceBanner({ events: new Array(51).fill(0), truncated: false, total: 51 }), null);
});

test('gapBefore reports the steps truncation dropped, and only there', () => {
  const events = [{ step: 0 }, { step: 1 }, { step: 90000 }, { step: 90001 }];
  assert.equal(gapBefore(events, 0), 0);
  assert.equal(gapBefore(events, 1), 0);
  assert.equal(gapBefore(events, 2), 89998);
  assert.equal(gapBefore(events, 3), 0);
});

test('a finished panel reports how far ahead it finished', () => {
  assert.deepEqual(panelStatus(20, 51), { step: 20, done: false, text: 'step 20 / 51' });
  assert.deepEqual(panelStatus(20, 51, true), { step: 20, done: false, text: 'step 20 / 51 — running' });
  assert.deepEqual(panelStatus(51, 51), { step: 51, done: true, text: 'step 51 / 51  ✓ done' });
  assert.deepEqual(panelStatus(4118, 51), {
    step: 51, done: true, text: 'step 51 / 51  ✓ done — finished 4,067 steps ago',
  });
});

test('a trace with no events never claims to have finished', () => {
  // Hazard 3: the untraced pass timed out, so the server skipped the traced
  // one. "done", and later "finished 4,067 steps ago", would both be lies.
  for (const tick of [0, 1, 4118]) {
    assert.deepEqual(panelStatus(tick, 0), { step: 0, done: false, text: 'no steps to play' });
  }
});

test('an empty panel is never labelled "stepped on its own"', () => {
  // Clicking Step on a panel whose trace is empty set `manual`, and the
  // readout then said "no steps to play - stepped on its own". Nothing was
  // stepped: there was nothing to step.
  const empty = panelStatus(0, 0);
  assert.equal(panelStatusText(empty, true, 0), 'no steps to play');
  assert.equal(panelStatusText(empty, false, 0), 'no steps to play');
  // A panel with a real trace still reports being off the shared clock.
  const real = panelStatus(7, 51);
  assert.equal(panelStatusText(real, true, 51), 'step 7 / 51 \u2014 stepped on its own');
  assert.equal(panelStatusText(real, false, 51), 'step 7 / 51');
});

test('fmt groups thousands', () => {
  assert.equal(fmt(143902), '143,902');
  assert.equal(fmt(7), '7');
});

test('a missing metric renders as a dash, never "NaN"', () => {
  // A dev server started before a metric existed answers without that key,
  // and `undefined` used to reach the page as the literal "NaN".
  assert.equal(fmt(undefined), '—');
  assert.equal(fmt(null), '—');
  assert.equal(fmt(NaN), '—');
  assert.equal(fmt(0), '0');
  assert.equal(fmt(1234), '1,234');
});

const CONFLICT_WORDS = {
  singular: 'guess broke a clue',
  plural: 'guesses broke a clue',
  tail: 'of every guess it tried',
  none: 'It never guessed',
};

test('shareLine states the count and its share of the total', () => {
  assert.equal(shareLine(11, 92, CONFLICT_WORDS),
    '11 guesses broke a clue — 12.0% of every guess it tried');
});

test('shareLine says so in words when there were no choices at all', () => {
  // Propagation alone settles small puzzles, so zero nodes is a normal
  // result, not missing data. A bare percentage rendered it as
  // "0 guesses broke a clue — — of every guess it tried".
  assert.equal(shareLine(0, 0, CONFLICT_WORDS), 'It never guessed');
});

test('shareLine keeps a real zero when choices were in fact made', () => {
  assert.equal(shareLine(0, 40, CONFLICT_WORDS),
    '0 guesses broke a clue — 0.0% of every guess it tried');
});

test('shareLine agrees in number', () => {
  assert.equal(shareLine(1, 4, CONFLICT_WORDS),
    '1 guess broke a clue — 25.0% of every guess it tried');
});

test('shareLine falls back to a dash when either value is absent', () => {
  // An out-of-date server answers without the newest keys. "Not known" and
  // "never happened" are different claims, so they get different text.
  assert.equal(shareLine(undefined, 92, CONFLICT_WORDS), '—');
  assert.equal(shareLine(11, undefined, CONFLICT_WORDS), '—');
  assert.equal(shareLine(null, null, CONFLICT_WORDS), '—');
});


const satResp = (over = {}) => ({
  solution: [[1, 0], [0, 1]],
  timed_out: false,
  invalid: false,
  metrics: { backend: 'Cadical153', conflicts: 7, decisions: 20,
             cells_forced_by_probing: 4, probe_complete: true, ...over.metrics },
  ...over,
});

test('satSummaryText never says "Solved" when there is no grid', () => {
  // The case that shipped broken twice: the opener was unconditional, then
  // guarded by !timed_out, which still let a run that timed out BEFORE
  // solving announce itself as solved.
  const out = satSummaryText(
    satResp({ solution: null, timed_out: true,
              metrics: { backend: 'Cadical153', conflicts: 0, decisions: 0,
                         cells_forced_by_probing: 0, probe_complete: false } }),
    2, 'CaDiCaL', 10);
  assert.ok(!out.text.includes('Solved'), out.text);
  assert.match(out.text, /No grid/);
  assert.match(out.text, /unknown whether this puzzle has a solution/);
});

test('satSummaryText reports an unsatisfiable board as proved, not solved', () => {
  const out = satSummaryText(satResp({ solution: null }), 2, 'CaDiCaL', 10);
  assert.ok(!out.text.includes('Solved by'), out.text);
  assert.match(out.text, /proved these clues contradictory/);
  assert.equal(out.bad, false);
});

test('satSummaryText flags an invalid grid as a defect', () => {
  const out = satSummaryText(satResp({ invalid: true }), 2, 'CaDiCaL', 10);
  assert.equal(out.bad, true);
  assert.match(out.text, /does not satisfy the clues/);
});

test('satSummaryText does not cry "not unique" when probing was cut short', () => {
  // Unprobed cells are unknown, not free. Claiming a generator defect from
  // them would be a false alarm on every timed-out run.
  const out = satSummaryText(
    satResp({ timed_out: true,
              metrics: { backend: 'Cadical153', conflicts: 7, decisions: 20,
                         cells_forced_by_probing: 1, probe_complete: false } }),
    2, 'CaDiCaL', 10);
  assert.equal(out.bad, false);
  assert.ok(!out.text.includes('NOT forced'), out.text);
  assert.match(out.text, /not every cell was tested/);
});

test('satSummaryText flags a genuinely free cell once probing finished', () => {
  const out = satSummaryText(
    satResp({ metrics: { backend: 'Cadical153', conflicts: 7, decisions: 20,
                         cells_forced_by_probing: 3, probe_complete: true } }),
    2, 'CaDiCaL', 10);
  assert.equal(out.bad, true);
  assert.match(out.text, /1 cells are NOT forced/);
});

test('satSummaryText says an overrun that still finished is complete', () => {
  const out = satSummaryText(satResp({ timed_out: true }), 2, 'CaDiCaL', 10);
  assert.equal(out.bad, false);
  assert.match(out.text, /ran past the 10s limit/);
  assert.match(out.text, /this result is complete/);
});

test('satSummaryText reports a clean solve plainly', () => {
  const out = satSummaryText(satResp(), 2, 'CaDiCaL', 10);
  assert.equal(out.bad, false);
  assert.match(out.text, /^Solved by CaDiCaL\. 4 of 4 cells/);
  assert.ok(!out.text.includes('⚠'), out.text);
});

/* ------------------------------------------------------------------ *
 * durationText / phaseLine — the Time to a solution row.              *
 * ------------------------------------------------------------------ */

test('durationText keeps sub-millisecond phases distinguishable', () => {
  // The whole reason this is not toFixed(1): on a 5x5 every phase of a SAT
  // run is under a millisecond, and three cells reading "0.0 ms" say nothing.
  assert.equal(durationText(0.021), '0.021 ms');
  assert.equal(durationText(0.9), '0.90 ms');
  assert.equal(durationText(12.34), '12.3 ms');
  assert.equal(durationText(0), '0.0 ms');
});

test('durationText dashes a missing duration instead of printing zero', () => {
  // Number(null) is 0 in JavaScript, which would turn "not measured" into a
  // confident "0.0 ms" — the failure num() exists to prevent.
  assert.equal(durationText(null), '\u2014');
  assert.equal(durationText(undefined), '\u2014');
  assert.equal(durationText(''), '\u2014');
});

test('phaseLine leads with the total, then explains it', () => {
  const out = phaseLine(2.4, [[0.7, 'listing shadings'], [0.2, 'narrowing them'], [1.5, 'searching']]);
  assert.match(out, /^2.4 ms total/);
  assert.equal(out,
    '2.4 ms total \u2014 0.70 ms listing shadings, 0.20 ms narrowing them, 1.5 ms searching');
});

test('phaseLine takes its own lead wording and a trailing clause', () => {
  const out = phaseLine(1.1, [[0.16, 'writing it out as logic']], {
    lead: 'to a solution',
    tail: '. Then 12.0 ms more proving it unique, not counted here.',
  });
  assert.match(out, /^1.1 ms to a solution \u2014 0.16 ms writing it out as logic\./);
  assert.match(out, /not counted here\.$/);
});

test('phaseLine keeps a missing phase visible rather than dropping it', () => {
  // Dropping it would silently change what the phases add up to, and the
  // reader has no way to tell a phase that took no time from one never sent.
  const out = phaseLine(2.4, [[0.7, 'listing shadings'], [null, 'narrowing them']]);
  assert.match(out, /\u2014 narrowing them$/);
  assert.match(out, /^2.4 ms total/);
});

test('satSummaryText reports what probing cost, where probing was animated', () => {
  // The metrics table deliberately excludes this number, so if the panel does
  // not carry it the time a viewer just watched elapse appears nowhere at all.
  const out = satSummaryText(satResp({ metrics: { probe_ms: 4179.6 } }), 2, 'CaDiCaL', 10);
  assert.equal(out.bad, false);
  assert.match(out.text, /Testing all 4 cells that way cost 4179\.6 ms on top of the solve/);
});

test('satSummaryText stays silent about probing when there was none', () => {
  // probe=false is a real call path (/api/puzzle/reveal), and "cost — " or
  // "cost 0.0 ms" would both read as a defect rather than as "not applicable".
  for (const probe_ms of [undefined, 0, null]) {
    const out = satSummaryText(satResp({ metrics: { probe_ms } }), 2, 'CaDiCaL', 10);
    assert.ok(!out.text.includes('Testing all'), `probe_ms=${probe_ms}: ${out.text}`);
  }
});
