// The portal's data source for the stand-in: reads the portal's own data from this same server (the profile, then the first dataset it names) with the browser's fetch
// as it was before the stand-in took its place, shapes it with the adapter, and answers the page's reads from that. These (and the editor's skill picture table, asked for once) are the only requests the shell makes beyond
// its own files. A route that takes a number in its query (/api/bases/power?base=2) is answered from the adapter's answer for that number.
// After the stand-in is installed it also asks it once for /api/portal/notes (the adapter's own answer, not a route of the editor's page) and shows, above each tab
// that lists only what the character has (and above the Landsraad board), one line saying what that tab does not show. The folder is named by <meta name="portal-data"> in the page (a plain path under this server); a profile entry is taken only if it is a plain file name.
(function (win) {
  'use strict';
  const real = win.fetch.bind(win);
  const meta = win.document.querySelector('meta[name="portal-data"]');
  const base = meta && /^\/[A-Za-z0-9/_-]*\/$/.test(meta.content) ? meta.content : '/portal/data/';
  const FILE = /^[A-Za-z0-9]{1,16}\.json$/;
  let pending = null;
  async function read(name) {
    const r = await real(base + name, { cache: 'no-store', credentials: 'same-origin' });
    if (!r.ok) throw new Error('portal data ' + r.status);
    return r.json();
  }
  async function load() {
    const profile = await read('profile.json');
    const entry = (Array.isArray(profile.datasets) ? profile.datasets : []).find((d) => d && typeof d.file === 'string' && FILE.test(d.file) && d.file !== 'profile.json');
    if (!entry) throw new Error('no dataset');
    const dataset = await read(entry.file);
    return win.PortalAdapter.build(dataset, { skillIds: await skillIds() });
  }
  // The ids of the editor's skills, from its fixed picture table (the editor's own file, served by this same server and asked for once, as the page itself asks for it). The adapter uses them
  // only to tell which skill a name and type in the portal's data is; a table that cannot be read leaves every skill without a picture, as before.
  async function skillIds() {
    try {
      const r = await real('/skill-pictures/map.json', { credentials: 'same-origin' });
      const map = r.ok ? await r.json() : null;
      return map && map.skills && typeof map.skills === 'object' ? Object.keys(map.skills).slice(0, 2000) : [];
    } catch (e) { return []; }
  }
  win.PortalStandin.install({
    async get(pathname, params) {
      if (!pending) pending = load().catch((e) => { pending = null; throw e; }); // a failed read is tried again at the next call
      const routes = await pending, key = win.PortalAdapter.routeKey(pathname, params); // four routes take one number in their query (the base, the container)
      return Object.prototype.hasOwnProperty.call(routes, key) ? routes[key] : undefined;
    },
  });

  // One line above a tab (the first thing in the tab's body), set as text. The page draws the tab again whenever it reads its data, so the line is put back each time.
  function showNotes() {
    const main = win.document.getElementById('main');
    if (!main || typeof win.MutationObserver !== 'function') return;
    let notes = null;
    const draw = () => {
      if (!notes) return;
      const on = main.querySelector('button[data-sub^="player:"].on');
      const top = win.document.querySelector('#nav button[data-tab].on'); // a tab of the top row that is not a Player page (the Landsraad) has its line at the head of the work area
      const lone = top && top.getAttribute('data-tab') === 'landsraad';
      const key = lone ? 'landsraad' : on ? String(on.getAttribute('data-sub')).slice('player:'.length) : '';
      const text = Object.prototype.hasOwnProperty.call(notes, key) && typeof notes[key] === 'string' ? notes[key] : '';
      let line = main.querySelector('#portal-note');
      const body = lone ? main : main.querySelector('#pbody');
      if (!text) { if (line) line.remove(); return; }
      if (!body) return;
      if (line && line.textContent === text && line.parentNode === body && body.firstChild === line) return;
      if (!line) { line = win.document.createElement('p'); line.id = 'portal-note'; line.className = 'mut'; line.setAttribute('role', 'note'); }
      line.textContent = text;
      body.insertBefore(line, body.firstChild);
    };
    new win.MutationObserver(draw).observe(main, { childList: true, subtree: true });
    win.fetch('/api/portal/notes').then((r) => r.json()).then((n) => { notes = n && typeof n === 'object' ? n : null; draw(); }, () => {});
  }

  // Two places where the page's own layout assumed something the portal does not have (nothing is styled from here: only an attribute, an element and the words of a cell).
  // The category rail of Research and Crafting asks for a picture per category, which the portal does not serve, so the page writes the name on each button instead. Two things in the rail were laid out
  // for pictures: the box after the last button that repeats the chosen name (the button shows its own name now, so the box is a second "All categories", and in the wide layout its column is squeezed to
  // one letter per line), and the wide layout itself, which counts pictures of 76 px and not boxes of text. Once no picture is left in a rail the repeat box is taken out (only where the chosen button
  // shows its own name) and the rail is marked as text (its count attribute is then no number, so the page's wide layout, which keys on that number, does not apply and the buttons wrap and centre at any
  // width). A rail that still has a picture to load is left as the page drew it. The Reputation table leaves a faction the data has no number for empty: it says so.
  function fitRails(main) {
    for (const rail of main.querySelectorAll('.catrail')) {
      const buttons = [...rail.querySelectorAll('button.catbtn')];
      if (!buttons.length || rail.querySelector('img.catic')) continue;
      const label = rail.querySelector('.catrail-label'), on = buttons.find((b) => b.getAttribute('aria-pressed') === 'true');
      if (label && on && on.classList.contains('cattext') && label.textContent.trim() === (on.getAttribute('data-catname') || '').trim()) label.remove();
      if (rail.getAttribute('data-n') !== 'text') rail.setAttribute('data-n', 'text');
    }
  }
  function sayNotReported(main) {
    for (const table of main.querySelectorAll('table')) {
      const head = [...table.querySelectorAll('thead th')].map((th) => th.textContent.trim().toLowerCase());
      if (head.length !== 2 || head[0] !== 'faction' || head[1] !== 'reputation') continue;
      for (const cell of table.querySelectorAll('tbody td:nth-child(2) .ro-val')) {
        if (cell.textContent.trim() !== '') continue;
        cell.textContent = 'Not reported';
        cell.classList.add('mut');
      }
    }
  }
  function tidy() {
    const main = win.document.getElementById('main');
    if (!main || typeof win.MutationObserver !== 'function') return;
    const run = () => { fitRails(main); sayNotReported(main); };
    new win.MutationObserver(run).observe(main, { childList: true, subtree: true });
    run();
  }
  // the page's body does not exist yet while this script runs in the head
  if (win.document.readyState === 'loading') win.document.addEventListener('DOMContentLoaded', () => { showNotes(); tidy(); }, { once: true });
  else { showNotes(); tidy(); }
})(window);
