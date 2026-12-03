// Rules tab: teaches the game, with a worked 4x4 example.
// The example's numbers are computed with lineSums() from grid.js, the same
// function the live board uses, so this page cannot disagree with the solver.
import { renderGrid, lineSums } from './grid.js';

export const EXAMPLE_GRID = [
  [1, 0, 0, 1],
  [0, 1, 0, 0],
  [0, 1, 1, 0],
  [1, 0, 0, 0],
];

/** "1 + 4 = 5" style strings for every line of the example, from lineSums. */
export function exampleArithmetic(grid = EXAMPLE_GRID) {
  const { rows, cols } = lineSums(grid);
  const n = grid.length;
  const fmt = (parts, total) => (parts.length ? `${parts.join(' + ')} = ${total}` : `nothing shaded = ${total}`);
  const rowText = [];
  const colText = [];
  for (let r = 0; r < n; r++) {
    rowText.push(fmt(grid[r].map((v, c) => (v ? c + 1 : 0)).filter(Boolean), rows[r]));
  }
  for (let c = 0; c < n; c++) {
    colText.push(fmt(grid.map((row, r) => (row[c] ? r + 1 : 0)).filter(Boolean), cols[c]));
  }
  return { rowText, colText, clues: { rows, cols } };
}

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}

function list(items) {
  const ul = el('ul', undefined, 'rules-list');
  items.forEach(([label, text]) => {
    const li = el('li');
    li.append(el('strong', label), document.createTextNode(` ${text}`));
    ul.append(li);
  });
  return ul;
}

export function initRules(panel) {
  const { rowText, colText, clues } = exampleArithmetic();
  const frag = document.createDocumentFragment();

  frag.append(el('h2', 'How Kakurasu works', 'section-title'));
  frag.append(el('p', 'You are given a square grid with a number beside every row and under every column. '
    + 'Your job is to shade some cells so that every one of those numbers is matched exactly.'));

  frag.append(el('h3', 'The three rules'));
  const ol = el('ol', undefined, 'rules-list');
  [
    'A shaded cell is worth its position in its line, counting from 1. The first cell is worth 1, '
    + 'the second 2, and so on up to the size of the grid.',
    'The number to the right of a row is the total of the column positions of the shaded cells in that row. '
    + 'Shading columns 1 and 4 gives that row 1 + 4 = 5.',
    'The number under a column is the total of the row positions of the shaded cells in that column. '
    + 'A shaded cell in row 3 adds 3 to its column.',
  ].forEach((t) => ol.append(el('li', t)));
  frag.append(ol);
  frag.append(el('p', 'Unshaded cells add nothing. A line with a target of 0 has no shaded cells.'));

  frag.append(el('h3', 'One cell, two different numbers'));
  frag.append(el('p', 'This is the part people most often get wrong. A shaded cell counts towards two clues, '
    + 'and it is worth a different amount to each: its column position is added to its row’s clue, '
    + 'and its row position is added to its column’s clue.'));

  frag.append(el('h3', 'Worked example on a 4×4 grid'));
  frag.append(el('p', 'Six cells are shaded below. Each shaded cell shows its column position. '
    + 'Row clues are on the right; column clues are along the bottom.'));

  const wrap = el('div', undefined, 'grid-wrap rules-grid');
  frag.append(wrap);

  frag.append(el('h4', 'Rows (left to right, using column positions)'));
  frag.append(list(rowText.map((t, i) => [`Row ${i + 1}:`, t])));
  frag.append(el('h4', 'Columns (top to bottom, using row positions)'));
  frag.append(list(colText.map((t, i) => [`Column ${i + 1}:`, t])));

  const callout = el('p', undefined, 'callout');
  callout.append(
    el('strong', 'Look at the shaded cell in row 1, column 4. '),
    document.createTextNode('It adds 4 to row 1 (its column position) but only 1 to column 4 '
      + '(its row position). Same cell, two different numbers.'),
  );
  frag.append(callout);

  frag.append(el('h3', 'Playing'));
  frag.append(el('p', 'In Play Mode a clue shows a ✓ and turns green when its line matches. '
    + 'Every puzzle has a solution, and the Solver Mode tab shows two different programs finding one.'));

  panel.textContent = '';
  panel.append(frag);
  renderGrid(wrap, EXAMPLE_GRID.length, { grid: EXAMPLE_GRID, clues, locked: true }, { onToggle() {} });
}
