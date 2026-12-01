// Helpers shared by every mode. Kept out of app.js so a mode module can import
// them without importing app.js, which imports the mode modules back (cycle).
// No top-level DOM access, so this module imports cleanly under node --test.

/** GET when `body` is omitted, POST JSON otherwise. Throws on a non-2xx. */
export async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`Server error ${res.status} on ${path}`);
  return res.json();
}

/** Write a status line; kind is 'good' | 'bad' | undefined (neutral). */
export function setMessage(node, text, kind) {
  node.textContent = text;
  node.classList.toggle('good', kind === 'good');
  node.classList.toggle('bad', kind === 'bad');
}
