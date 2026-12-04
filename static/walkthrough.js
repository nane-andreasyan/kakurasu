import { renderGrid } from './grid.js';
import { applyEvent, initialState } from './playback.js';
import { api } from './shared.js';

const clues = { rows: [5, 5, 3, 7], cols: [4, 5, 6, 5] };
const n = clues.rows.length;
const startingState = initialState(n, clues);
const rowOnePatterns = [
  { shaded: [1, 4], sum: '1 + 4 = 5' },
  { shaded: [2, 3], sum: '2 + 3 = 5' },
];
const $ = (id) => document.getElementById(id);
const chapterButtons = [...document.querySelectorAll('[data-chapter]')];
const previous = $('lesson-prev');
const next = $('lesson-next');
const board = renderGrid($('lesson-board'), n, { ...startingState, locked: true });
const cells = [...$('lesson-board').querySelectorAll('.cell')];

// Keep every event in the replay, while exposing only the stops explained by the lesson.
function stops(events, descriptions) {
  const steps = [];
  let state = startingState;
  for (const event of events) {
    const frame = state.trail.at(-1);
    state = applyEvent(state, event);
    const stop = descriptions[steps.length];
    if (event.kind !== stop?.kind || (stop.matches && !stop.matches(event.payload))) continue;
    const changed = event.kind === 'backtrack' ? frame?.cells : null;
    steps.push({ ...stop, state, changed });
  }
  if (steps.length !== descriptions.length) throw new Error('Expected walkthrough events are missing');
  return steps;
}

function rowOneColumn(column, value) {
  return (event) => event.row === 1 && event.col === column && event.value === value;
}

function backtrackingSteps(events) {
  return stops(events, [
    { kind: 'domains_ready', title: 'Every line gets a list of possible shadings',
      copy: 'The solver treats each row and each column as one unknown, and the list of shadings that match its clue is what it has to choose from. Row 1 needs 5, and only two shadings reach it: 1 + 4, or 2 + 3. Because everything on the list already satisfies the clue, the solver never adds the clue up again \u2014 it only has to pick one shading per line that agrees with all the others.',
      detail: 'Every backtracking configuration starts from these same lists. Forward checking strikes shadings out as each cell is decided; with it off, the solver waits until a line is full and then checks whether the finished shading is on the list.',
      row: 0, patterns: [true, true] },
    { kind: 'assign', matches: rowOneColumn(1, 1), title: 'Guess one cell, not one shading',
      copy: 'A line can have hundreds of shadings; a cell has two values. So the solver branches on cells \u2014 here it walks the grid row by row and tries shaded first, starting at row 1, column 1.',
      row: 0, patterns: [true, true] },
    { kind: 'prune', matches: rowOneColumn(1, 1), title: 'One guess narrows two lists',
      copy: 'Every cell sits in one row and one column, so deciding it filters both lists at once. In row 1, the shading 2 + 3 needs column 1 empty, which the guess has just contradicted, so it is struck out. Only 1 + 4 survives.',
      row: 0, patterns: [true, 'Needs column 1 empty'], evidenceColumn: 1 },
    { kind: 'assign', matches: rowOneColumn(2, 1), title: 'Guess again, without reading the list',
      copy: 'Row 1 has one shading left and it needs column 2 empty \u2014 so that cell is already settled, for anyone who looks. Looking is what propagation does, and this run has it switched off. The solver simply takes the next cell and tries shaded first.',
      row: 0, patterns: [true, 'Needs column 1 empty'], evidenceColumn: 2 },
    { kind: 'conflict', matches: rowOneColumn(2, 1), title: 'Row 1 runs out of shadings',
      copy: 'Shading column 1 ruled out 2 + 3. Shading column 2 now rules out 1 + 4, which needs column 2 empty. Row 1 has nothing left \u2014 and a line with an empty list can never be completed, so this board is dead.',
      detail: 'By hand: the two shaded cells already add up to 3, and reaching 5 would need another 2. The cells still free in this row are worth 3 and 4.',
      row: 0, patterns: ['Needs column 2 empty', 'Needs column 1 empty'], evidenceColumn: 2 },
    { kind: 'backtrack', matches: rowOneColumn(2, 1), title: 'Undo the last guess',
      copy: 'Column 2 was the most recent guess, so it goes back to undecided and the shadings it ruled out come back. Column 1 stays shaded \u2014 nothing has disproved it yet.',
      row: 0, patterns: [true, 'Needs column 1 empty'], evidenceColumn: 2 },
    { kind: 'assign', matches: rowOneColumn(2, 0), title: 'Try the other value',
      copy: 'A cell has only two values, so there is one left to try. Leaving column 2 empty keeps 1 + 4 alive, and the solver moves on to column 3.',
      row: 0, patterns: [true, 'Needs column 1 empty'], evidenceColumn: 2 },
    { kind: 'solved', title: 'Reach a solution',
      copy: 'The rest of the grid is this same loop: guess a cell, strike out the shadings that disagree, undo the guess when a line is left with none. This run takes 24 guesses and undoes 8 of them. Row 1 ends on 1 + 4, and every crossing clue is satisfied too.',
      detail: 'Propagation would skip almost all of it. On this puzzle it settles all sixteen cells before the first guess is ever made.' },
  ]);
}

function satSteps(events, solution) {
  return stops(events, [
    { kind: 'encode_line', title: 'Turn a clue into an equation',
      copy: 'Each cell gets a Boolean variable. Its value is 1 when shaded and 0 when empty. The first four variables represent row 1, and the numbers multiplying them are the cell weights.',
      row: 0, patterns: [true, true], variables: true, formula: {
        title: 'Row 1 has target 5', equation: 'x₁ + 2x₂ + 3x₃ + 4x₄ = 5',
        rows: [
          ['(x₁, x₂, x₃, x₄) = (1, 0, 0, 1)', 'Shade positions 1 and 4.'],
          ['(x₁, x₂, x₃, x₄) = (0, 1, 1, 0)', 'Shade positions 2 and 3.'],
        ],
      } },
    { kind: 'encode_done', title: 'Put all eight clues together',
      copy: 'A SAT solver cannot add numbers, so each equation is rewritten as a pile of plain either/or rules called clauses, with extra bookkeeping variables standing in for the running total. A cell shared by a row and a column uses the same variable in both, so one assignment has to satisfy all eight clues at once.',
      variables: true, formula: {
        title: 'Two clues share x₁',
        rows: [
          ['Row 1 · x₁ + 2x₂ + 3x₃ + 4x₄ = 5', 'Weights increase from left to right.'],
          ['Column 1 · x₁ + 2x₅ + 3x₉ + 4x₁₃ = 4', 'Weights increase from top to bottom.'],
        ],
      } },
    { kind: 'solve_result', title: 'Find an assignment that fits every clue',
      copy: 'The SAT solver finds a setting for every variable that satisfies all the clauses. The board shows the values of the 16 cell variables in that solution.',
      detail: 'Finding one solution tells us x₁ can be shaded. The next check asks whether every solution must shade it.',
      model: solution, explainCdcl: true },
    { kind: 'probe', matches: ({ row, col }) => row === 1 && col === 1, title: 'Why must the top-left cell be shaded?',
      copy: 'The solution on the board has the top-left cell shaded. To see if it has to be shaded, the app asks SAT to find any solution with that cell empty, using the same clues.',
      detail: 'SAT reports that there is no solution with the top-left cell empty. That makes it shaded in every solution, which is what the corner mark means.',
      formula: { title: 'You can see the contradiction in three clues', rows: [
        ['Row 1 needs 5', 'With the top-left cell empty, only 2 + 3 can make 5. So the top-right cell must also be empty.'],
        ['Column 4 needs 5', 'With its top cell empty, only rows 2 and 3 can make 5. So row 3, column 4 must be shaded.'],
        ['Row 3 needs 3', 'A shaded cell in column 4 contributes 4 to this row. That already exceeds its target of 3.'],
      ] }, model: solution },
    { kind: 'done', title: 'Check the whole grid',
      copy: 'The app asks the same question about every other cell, and all sixteen come back forced \u2014 the corner marks show it. That is the same as saying the puzzle has exactly one solution: if any cell could go either way, a second grid would exist.' },
  ]);
}

function paintBoard(state, row, changed, variables = false) {
  board.update({ ...state, locked: true });
  const { highlight } = state;
  const markedCells = changed ?? highlight.cells;
  const line = row === undefined ? highlight.line : { kind: 'row', index: row };
  for (const cell of cells) {
    const r = Number(cell.dataset.r);
    const c = Number(cell.dataset.c);
    const value = state.grid[r][c];
    const forced = Boolean(state.forced[r][c]);
    const label = `x${r * n + c + 1}`;
    const marked = markedCells.some(([markedRow, markedCol]) => r === markedRow && c === markedCol);
    cell.classList.toggle('unset', value === null);
    cell.classList.toggle('decided-white', value === 0);
    cell.classList.toggle('forced', forced);
    cell.classList.toggle('lesson-variable', variables);
    if (variables) cell.textContent = label;
    cell.classList.toggle('in-line', Boolean(line && (line.kind === 'row' ? r : c) === line.index));
    for (const role of ['assign', 'prune', 'conflict', 'backtrack', 'probe']) {
      cell.classList.toggle(`hl-${role}`, marked && highlight.role === role);
    }
    const description = value === null ? 'undecided' : value === 0 ? 'empty' : 'shaded';
    cell.setAttribute('aria-label', `Row ${r + 1}, column ${c + 1}, ${variables ? label : description}${forced ? ', forced' : ''}`);
  }
}

function paintPatterns(patterns, evidenceColumn) {
  $('lesson-patterns').hidden = !patterns;
  if (!patterns) return;
  $('lesson-pattern-label').textContent = 'Row 1 patterns';
  const items = rowOnePatterns.map(({ shaded, sum }, index) => {
    const li = document.createElement('li');
    const tiles = document.createElement('span');
    tiles.className = 'lesson-tiles';
    tiles.setAttribute('aria-hidden', 'true');
    for (let column = 1; column <= n; column++) {
      const tile = document.createElement('span');
      tile.className = shaded.includes(column) ? 'lesson-tile on' : 'lesson-tile';
      tile.classList.toggle('evidence', column === evidenceColumn);
      tile.textContent = column;
      tiles.append(tile);
    }
    const label = document.createElement('span');
    label.className = 'lesson-pattern-sum';
    label.textContent = sum;
    li.append(tiles, label);
    if (patterns[index] !== true) {
      li.className = 'lesson-pattern-ruled-out';
      const reason = document.createElement('span');
      reason.className = 'lesson-pattern-reason';
      reason.textContent = patterns[index];
      li.append(reason);
    }
    return li;
  });
  $('lesson-pattern-list').replaceChildren(...items);
}

function paintFormula(formula) {
  $('lesson-formula').hidden = !formula;
  if (!formula) return;
  $('lesson-formula-label').textContent = formula.title;
  $('lesson-equation').hidden = !formula.equation;
  $('lesson-equation').textContent = formula.equation ?? '';
  const items = formula.rows.map(([expression, description]) => {
    const item = document.createElement('li');
    const code = document.createElement('code');
    code.textContent = expression;
    item.append(code, description);
    return item;
  });
  $('lesson-formula-rows').replaceChildren(...items);
}

let chapters;
let chapter = 0;
let step = 0;

function paint() {
  const steps = chapters[chapter];
  const stop = steps[step];
  const { state, row, changed, title, copy, patterns, detail, evidenceColumn, model, variables, formula, explainCdcl } = stop;
  const boardState = model ? { ...state, grid: model } : state;
  paintBoard(boardState, row, changed, variables);
  $('lesson-count').textContent = `Step ${step + 1} of ${steps.length}`;
  $('lesson-title').textContent = title;
  $('lesson-copy').textContent = copy;
  paintPatterns(patterns, evidenceColumn);
  paintFormula(formula);
  $('lesson-detail').hidden = !detail;
  $('lesson-detail').textContent = detail ?? '';
  $('lesson-cdcl').hidden = !explainCdcl;
  $('lesson-cdcl-stats').textContent = explainCdcl
    ? `This run reported ${state.stats.decisions} decisions and ${state.stats.conflicts} conflicts.`
    : '';
  $('lesson-backtracking-config').hidden = chapter !== 0;
  $('lesson-sat-note').hidden = !explainCdcl;
  chapterButtons.forEach((button, index) => {
    if (index === chapter) button.setAttribute('aria-current', 'step');
    else button.removeAttribute('aria-current');
  });
  previous.disabled = chapter === 0 && step === 0;
  const atChapterEnd = step === steps.length - 1;
  next.disabled = atChapterEnd && chapter === chapters.length - 1;
  next.hidden = next.disabled;
  next.textContent = atChapterEnd ? 'Continue to SAT →' : 'Next step →';
}

function move(direction) {
  const focusedControl = document.activeElement;
  const target = step + direction;
  if (target < 0) {
    chapter--;
    step = chapters[chapter].length - 1;
  } else if (target >= chapters[chapter].length) {
    chapter++;
    step = 0;
  } else {
    step = target;
  }
  paint();
  if (next.disabled && focusedControl === next) previous.focus();
  else if (previous.disabled && focusedControl === previous) next.focus();
}

async function load() {
  const options = { forward_check: true, propagate: false, white_first: false, fewest_first: false };
  const [backtracking, sat] = await Promise.all([
    api('/api/solve/backtracking', { clues, options, trace: true }),
    api('/api/solve/sat', { clues, trace: true }),
  ]);
  for (const run of [backtracking, sat]) {
    if (!run.solution || run.trace.truncated) throw new Error('Incomplete walkthrough trace');
  }
  chapters = [backtrackingSteps(backtracking.trace.events), satSteps(sat.trace.events, sat.solution)];
  chapterButtons.forEach((button, index) => {
    button.disabled = false;
    button.addEventListener('click', () => {
      chapter = index;
      step = 0;
      paint();
    });
  });
  previous.addEventListener('click', () => move(-1));
  next.addEventListener('click', () => move(1));
  paint();
  $('lesson').hidden = false;
  $('lesson-status').hidden = true;
}

load().catch((error) => {
  console.error(error);
  $('lesson-status').textContent = 'Could not load the solver walkthrough. Refresh the page to try again.';
});
