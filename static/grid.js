// Pure helpers (lineSums, clueStatus) plus the DOM renderer for the board.
// No top-level DOM access, so this module imports cleanly under node --test.

/** Weighted sums of a 0/1 grid; weights are 1-indexed positions. */
export function lineSums(grid) {
  const n = grid.length;
  const rows = new Array(n).fill(0);
  const cols = new Array(n).fill(0);
  for (let r = 0; r < n; r++) {
    for (let c = 0; c < n; c++) {
      if (grid[r][c]) {
        rows[r] += c + 1;
        cols[c] += r + 1;
      }
    }
  }
  return { rows, cols };
}

/** true where a line's live sum equals its clue. */
export function clueStatus(sums, clues) {
  return sums.map((s, i) => s === clues[i]);
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

/**
 * Build the board inside `container` and return { update(state), focusCell }.
 * state: { grid: 0/1 n x n, clues: {rows, cols}, locked?: bool }
 * handlers: { onToggle(r, c) }   (0-indexed; labels shown are 1-indexed)
 * Shared by Play mode and (later) Solver mode: pass locked:true for read-only.
 */
export function renderGrid(container, n, state, handlers) {
  container.textContent = '';
  const board = el('div', 'board');
  board.classList.toggle('board-large', n >= 6);
  board.style.setProperty('--n', n);
  board.setAttribute('role', 'group');
  board.setAttribute('aria-label', `${n} by ${n} Kakurasu grid`);

  const cells = [];
  const rowClueEls = [];
  const colClueEls = [];
  let active = [0, 0];

  const clueEl = (cls) => {
    const e = el('div', 'clue ' + cls);
    const live = el('span', 'clue-live');
    live.append(el('span', 'clue-prefix', 'now '), el('span', 'clue-sum'));
    e.append(el('span', 'clue-val'), live, el('span', 'clue-mark'));
    return e;
  };

  for (let r = 0; r < n; r++) {
    board.append(el('div', 'axis axis-row', String(r + 1)));
    cells.push([]);
    for (let c = 0; c < n; c++) {
      const b = el('button', 'cell');
      b.type = 'button';
      b.tabIndex = r === 0 && c === 0 ? 0 : -1;
      b.dataset.r = r;
      b.dataset.c = c;
      b.addEventListener('click', () => {
        if (state.locked) return;
        handlers.onToggle(r, c);
      });
      b.addEventListener('keydown', (ev) => {
        const d = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] }[ev.key];
        if (!d) return;
        ev.preventDefault();
        const nr = Math.min(n - 1, Math.max(0, r + d[0]));
        const nc = Math.min(n - 1, Math.max(0, c + d[1]));
        focusCell(nr, nc);
      });
      cells[r].push(b);
      board.append(b);
    }
    const rc = clueEl('clue-row');
    rowClueEls.push(rc);
    board.append(rc);
  }
  board.append(el('div', 'axis corner'));
  for (let c = 0; c < n; c++) board.append(el('div', 'axis axis-col', String(c + 1)));
  board.append(el('div', 'axis corner'));
  board.append(el('div', 'axis corner'));
  for (let c = 0; c < n; c++) {
    const cc = clueEl('clue-col');
    colClueEls.push(cc);
    board.append(cc);
  }
  board.append(el('div', 'axis corner'));

  function focusCell(r, c) {
    cells[active[0]][active[1]].tabIndex = -1;
    active = [r, c];
    cells[r][c].tabIndex = 0;
    cells[r][c].focus();
  }

  function paintClue(e, value, live, ok, label) {
    e.querySelector('.clue-val').textContent = value;
    e.querySelector('.clue-sum').textContent = live;
    e.querySelector('.clue-mark').textContent = ok ? '✓' : '';
    e.classList.toggle('ok', ok);
    e.setAttribute('aria-label', `${label} ${value}, currently ${live}${ok ? ', satisfied' : ''}`);
  }

  function update(st) {
    state = st;
    const sums = lineSums(st.grid);
    const rowOk = clueStatus(sums.rows, st.clues.rows);
    const colOk = clueStatus(sums.cols, st.clues.cols);
    for (let r = 0; r < n; r++) {
      for (let c = 0; c < n; c++) {
        const on = !!st.grid[r][c];
        const b = cells[r][c];
        b.classList.toggle('on', on);
        // A shaded cell is worth two different numbers: its column position
        // (c+1) to its ROW clue, and its row position (r+1) to its COLUMN
        // clue. Showing only the first invites reading it as the column
        // contribution too, so print both -- big for the row, small for the
        // column.
        b.textContent = on ? String(c + 1) : '';
        if (on) b.append(el('span', 'cell-colw', String(r + 1)));
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
        b.setAttribute('aria-label',
          `Row ${r + 1}, column ${c + 1}, ${on
            ? `shaded, worth ${c + 1} to its row and ${r + 1} to its column`
            : 'empty'}`);
        b.disabled = !!st.locked;
      }
      paintClue(rowClueEls[r], st.clues.rows[r], sums.rows[r], rowOk[r], `Row ${r + 1} target`);
    }
    for (let c = 0; c < n; c++) {
      paintClue(colClueEls[c], st.clues.cols[c], sums.cols[c], colOk[c], `Column ${c + 1} target`);
    }
  }

  container.append(board);
  update(state);
  return { update, focusCell };
}
