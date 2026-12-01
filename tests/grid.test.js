import test from 'node:test';
import assert from 'node:assert/strict';
import { lineSums, clueStatus } from '../static/grid.js';

test('lineSums uses one-indexed weights', () => {
  const { rows, cols } = lineSums([[0, 1], [1, 0]]);
  assert.deepEqual(rows, [2, 1]);
  assert.deepEqual(cols, [2, 1]);
});

test('clueStatus marks only matching lines', () => {
  assert.deepEqual(clueStatus([2, 1], [2, 5]), [true, false]);
});

test('lineSums handles an empty grid without dividing by zero', () => {
  assert.deepEqual(lineSums([]), { rows: [], cols: [] });
});

test('lineSums distinguishes rows from cols on an asymmetric grid', () => {
  // row 0 shades columns 1 and 3 -> 1+3 = 4; row 1 shades column 2 -> 2
  const { rows, cols } = lineSums([[1, 0, 1], [0, 1, 0], [0, 0, 0]]);
  assert.deepEqual(rows, [4, 2, 0]);
  assert.deepEqual(cols, [1, 2, 1]);
});
