import { test } from 'node:test';
import assert from 'node:assert/strict';
import { exampleArithmetic, EXAMPLE_GRID } from '../static/rules.js';

// Expected strings are worked out by hand from EXAMPLE_GRID, not via lineSums.
test('worked example arithmetic matches hand computation', () => {
  const { rowText, colText, clues } = exampleArithmetic();
  assert.deepEqual(rowText, ['1 + 4 = 5', '2 = 2', '2 + 3 = 5', '1 = 1']);
  assert.deepEqual(colText, ['1 + 4 = 5', '2 + 3 = 5', '3 = 3', '1 = 1']);
  assert.deepEqual(clues, { rows: [5, 2, 5, 1], cols: [5, 5, 3, 1] });
  assert.equal(EXAMPLE_GRID.length, 4);
});
