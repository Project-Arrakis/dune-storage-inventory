// The portal's data source for the stand-in: reads the portal's own data from this server (the profile, then the dataset the address asks for), shapes it with the adapter and answers the page's reads from that.
// Those reads (and the editor's skill and item picture tables, asked for once) are the only requests the shell makes beyond its own files. It also shows the adapter's one-line note above each tab (/api/portal/notes)
// and draws the player's chrome (issue 185): the bar under the header (#chrome: character switch, sync banner, Hide names, link home) and the snapshot's time (#synced). Nothing is stored.
(function (win) {
  'use strict';
  const real = win.fetch.bind(win);
  const meta = win.document.querySelector('meta[name="portal-data"]');
  const base = meta && /^\/[A-Za-z0-9/_-]*\/$/.test(meta.content) ? meta.content : '/portal/data/';
  const FILE = /^[A-Za-z0-9]{1,16}\.json$/;
  let pending = null;
  async function read(name) {
    const r = await real(base + name, { cache: 'no-store', credentials: 'same-origin' });
    if (!r.ok) { const e = new Error('portal data ' + r.status); e.status = r.status; e.retryAfter = Number(r.headers.get('Retry-After')) || 0; throw e; }
    return r.json();
  }
  // ---- the player's chrome (issue 185)
  const MAX_DATASETS = 50;
  const HOME = '/'; // the signed-in home page of this server: Sign out, Sign out everywhere and "Unlink and delete my data" are there
  const text = (v) => (typeof v === 'string' && v.trim() ? v.trim() : '');
  const obj = (v) => (v && typeof v === 'object' && !Array.isArray(v) ? v : {});
  const list = (v) => (Array.isArray(v) ? v : []);
  const query = new win.URLSearchParams(win.location.search);
  const wantPos = /^[1-9][0-9]?$/.test(query.get('c') || '') ? Number(query.get('c')) : 1;
  const hidden = query.get('h') === '1'; // Hide names, kept in the address only (nothing is stored): a reload keeps it, a link without it shows the names
  const iso = (v) => (typeof v === 'string' && Number.isFinite(Date.parse(v)) ? v : null);

  // Time words, the same as the classic page's (portal/js/format.js): "06:32" for today, "28 Nov 06:32" for an earlier day, "2 min ago".
  const clock = (t) => new Date(t).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
  function stamp(t, now = Date.now()) {
    const d = new Date(t);
    return d.toDateString() === new Date(now).toDateString() ? clock(t) : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) + ' ' + clock(t);
  }
  function ago(t, now = Date.now()) {
    const min = Math.max(0, Math.floor((now - new Date(t).getTime()) / 60000));
    if (min < 1) return 'just now';
    if (min < 60) return min + ' min ago';
    const hours = Math.floor(min / 60);
    return hours < 24 ? hours + ' h ago' : Math.floor(hours / 24) + ' d ago';
  }
  const isOld = (t, now = Date.now()) => now - new Date(t).getTime() > 24 * 3600 * 1000;

  // The update banner's words and rules, as the classic page has them (portal/js/sync.js): the profile's `sync` is a state and the time of the snapshot.
  const SYNC_STATES = ['current', 'updating', 'delayed'];
  function parseSync(v) {
    const s = obj(v);
    return SYNC_STATES.includes(s.state) ? { state: s.state, snapshotAt: iso(s.snapshotAt) } : null;
  }
  const when = (t) => (t ? stamp(t) : 'a time that is not reported');
  function syncWords(sync) {
    if (!sync) return null;
    if (sync.state === 'updating') return 'Updating your data. You are looking at the snapshot from ' + when(sync.snapshotAt) + '. This takes a few minutes.';
    if (sync.state === 'delayed') return 'Your update is taking longer than expected. You are looking at the snapshot from ' + when(sync.snapshotAt) + '.';
    return null;
  }
  // What a reading of the profile means for a page that shows snapshot `shown`: a banner (an update is being made or is late), "updated" (newer than `shown`) or nothing.
  function syncDecide(shown, now) {
    if (!now) return { kind: 'none' };
    if (now.state === 'updating' || now.state === 'delayed') return { kind: 'banner', sync: now };
    const a = shown ? Date.parse(shown) : NaN, b = now.snapshotAt ? Date.parse(now.snapshotAt) : NaN;
    return Number.isFinite(b) && (!Number.isFinite(a) || b > a) ? { kind: 'updated' } : { kind: 'none' };
  }
  const syncDelay = (sync) => (sync && sync.state === 'updating' ? 20000 : sync && sync.state === 'delayed' ? 60000 : null); // the collector's reads are rate limited: a moderate pace, slower when late

  // Hide names: the datasets' names as { lower-case name: alias }, the first sight of a name deciding its alias. A name that is one of the page's own words (a base called "Base") is not hidden.
  const KINDS = { person: 'Person', character: 'Character', guild: 'Guild', member: 'Member', sietch: 'Sietch', base: 'Base', container: 'Container', vehicle: 'Vehicle', server: 'Server' };
  const GENERIC = new Set(['base', 'container', 'vehicle', 'you', 'server', 'character', 'guild', 'member', 'sietch', 'person']);
  const lower = (c) => c.toLowerCase().replace('\u03c2', '\u03c3'); // a letter at a time, final sigma as plain
  const fold = (t) => [...t].map(lower).join('');
  function collect(datasets) {
    const aliases = new Map(), counts = {};
    const add = (kind, value, own) => {
      const name = text(value), key = fold(name);
      if (!name || GENERIC.has(key) || key === own || aliases.has(key)) return;
      let alias;
      do { counts[kind] = (counts[kind] || 0) + 1; alias = KINDS[kind] + ' #' + counts[kind]; } while (aliases.has(alias.toLowerCase()));
      aliases.set(key, alias);
      aliases.set(alias.toLowerCase(), alias); // text that is hidden already is left as it is
    };
    for (const d of datasets) { add('person', obj(d).person); add('character', obj(obj(obj(d).player).overview).characterName); } // every character first, so one who is also in a guild roster stays a character
    for (const d of datasets) {
      const p = obj(obj(d).player), o = obj(p.overview), g = obj(p.guild);
      add('server', obj(obj(d).server).name); add('server', obj(p.serverInfo).name);
      add('guild', typeof o.guild === 'string' ? o.guild : null); add('guild', g.name);
      for (const m of list(g.members)) add('member', obj(m).name);
      for (const m of list(g.onlineMembers)) add('member', m);
      add('sietch', obj(o.homeSietch).name);
      for (const b of list(p.bases)) add('base', obj(b).name);
      for (const b of list(obj(p.storage).bases)) {
        add('base', obj(b).name); add('sietch', obj(b).sietch);
        for (const c of list(obj(b).containers)) add('container', obj(c).name, fold(text(obj(c).type)));
      }
      for (const v of list(p.vehicles)) add('vehicle', obj(v).name, fold(text(obj(v).type)));
    }
    return aliases;
  }
  // Swaps each whole-word occurrence of a name for its alias: longest name first, case ignored a letter at a time (the dotted capital I is two letters in lower case), no pattern built from a name.
  const WORD = /[\p{L}\p{N}_]/u;
  function masker(aliases) {
    const byFirst = new Map();
    for (const k of [...aliases.keys()].sort((a, b) => b.length - a.length)) { if (!byFirst.has(k[0])) byFirst.set(k[0], []); byFirst.get(k[0]).push(k); }
    const eat = (cs, i, k) => { let p = 0; for (; p < k.length && i < cs.length; i++) { const l = lower(cs[i]); if (!k.startsWith(l, p)) return -1; p += l.length; } return p === k.length ? i : -1; }; // where the name ends in the letters, or -1
    return (input) => {
      const cs = [...String(input)];
      let out = '', i = 0;
      while (i < cs.length) {
        let hit = null, end = 0;
        if (i === 0 || !WORD.test(cs[i - 1])) {
          for (const k of byFirst.get(lower(cs[i])[0]) || []) {
            const e = eat(cs, i, k);
            if (e >= 0 && !(e < cs.length && WORD.test(cs[e]))) { hit = k; end = e; break; }
          }
        }
        if (hit) { out += aliases.get(hit); i = end; } else { out += cs[i]; i += 1; }
      }
      return out;
    };
  }
  const MASKED_ATTRIBUTES = ['title', 'alt', 'placeholder', 'aria-label', 'aria-description', 'aria-valuetext'];
  // Hides the names in the whole page, now and as the page draws more. The page never puts the real names back: to show them, load it without the switch.
  function hideNames(aliases) {
    const mask = masker(aliases);
    const attributes = (el) => { for (const name of MASKED_ATTRIBUTES) { const v = el.getAttribute(name); if (v !== null) { const next = mask(v); if (next !== v) el.setAttribute(name, next); } } };
    const visit = (n) => {
      if (n.nodeType === 3) { const next = mask(n.nodeValue); if (next !== n.nodeValue) n.nodeValue = next; return; }
      if (n.nodeType !== 1) return;
      attributes(n);
      for (const c of n.childNodes) visit(c);
    };
    const root = win.document.documentElement;
    visit(root);
    new win.MutationObserver((records) => {
      for (const m of records) {
        if (m.type === 'childList') m.addedNodes.forEach(visit);
        else if (m.type === 'characterData') visit(m.target);
        else attributes(m.target);
      }
    }).observe(root, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: MASKED_ATTRIBUTES });
  }
  // A read that fails is asked for again slowly (issues 255 and 256): the wait doubles from `base` to 5 min, longer if the server says Retry-After (up to 10 min).
  const OUT = 'out', LOST = 'The portal could not be reached to look for new data. It tries again.';
  const wait = (base, n, e) => Math.max(Math.min(300000, base * 2 ** n), Math.min(600000, ((e && e.retryAfter) || 0) * 1000));
  win.PortalChrome = Object.freeze({ collect, masker, parseSync, syncWords, syncDecide, syncDelay, stamp, ago, wait, said, sayNotReported, nameTables, realWords, reachSummary });

  // The tab and the history say "Player Portal", not the editor's name, which its code writes into the title on every tab change (issue 253); the page part ("Player - Skills") is kept.
  const tabTitle = win.document.querySelector('title');
  const rename = () => { const t = win.document.title; if (t.includes('Tabr Tau')) win.document.title = t.replace(/Tabr Tau/g, 'Player Portal'); };
  if (tabTitle && win.MutationObserver) { new win.MutationObserver(rename).observe(tabTitle, { childList: true, characterData: true, subtree: true }); rename(); }

  // What this page has read, for the chrome: the file names the profile lists, the position and dataset shown, the profile's sync, and the label of each dataset read so far.
  let state = null;
  const link = (pos, hide) => {
    const q = new win.URLSearchParams();
    if (pos > 1) q.set('c', String(pos));
    if (hide) q.set('h', '1');
    const s = q.toString();
    return win.location.pathname + (s ? '?' + s : '');
  };
  // This page's own address again (new-data button, Try again, a first read that works after it failed); a word as `mark` goes into the address first (issue 259, below).
  const reload = (mark) => { if (typeof mark === 'string') win.history.replaceState(null, '', win.location.pathname + win.location.search + '#' + mark); win.location.reload(); };
  const go = (url) => win.location.assign(url); // the one place this script leaves the page: a GET of this page's own address, with another character or the switch for the names in its query
  function el(tag, attrs, ...kids) {
    const e = win.document.createElement(tag);
    for (const k of Object.keys(attrs || {})) e.setAttribute(k, attrs[k]);
    for (const kid of kids) e.append(kid);
    return e;
  }
  // The label of a character in the switch: the character's name, then the server's.
  function label(dataset, pos) {
    const p = obj(dataset.player), name = text(obj(p.overview).characterName) || 'Character ' + pos, server = text(obj(dataset.server).name) || text(obj(p.serverInfo).name);
    return { pos, text: server ? name + ' · ' + server : name };
  }

  // The snapshot's time, in the header: one short pill (its title has the long form). Past a day it is called old in words with its age ("Old 6 d ago"), not only in colour.
  function drawSynced() {
    const pill = win.document.getElementById('synced'), at = iso(state.dataset.observedAt);
    if (!pill) return;
    if (!at) { pill.textContent = 'No snapshot time'; pill.setAttribute('title', 'Snapshot time not reported'); pill.hidden = false; return; }
    pill.textContent = isOld(at) ? 'Old ' + ago(at) : 'Synced ' + stamp(at); // short: on a phone the header is two rows, with the theme buttons
    pill.setAttribute('datetime', at);
    pill.setAttribute('title', (isOld(at) ? 'Old snapshot ' : 'Snapshot ') + new Date(at).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' }) + ', ' + ago(at));
    pill.hidden = false;
  }

  // The update banner: shown while the profile says a newer snapshot is being made (or is late); the profile is asked again at a moderate pace (not while hidden); one button loads the page again when it is ready.
  let watching = false;
  function watchSync() {
    const host = win.document.getElementById('sync');
    if (!host || watching) return;
    watching = true;
    const shown = state.sync ? state.sync.snapshotAt : null;
    let said = '', timer = null, delay = syncDelay(state.sync), fails = 0, out = '', last = null;
    // Three failed polls in a row (issue 256) say so in the bar: the session ended (404, 401, 403) or the portal cannot be reached. Polls back off (doubling to 5 min), stop after eight; one that works clears the line.
    const paint = (d) => {
      last = d;
      const message = out || (d.kind === 'banner' ? syncWords(d.sync) : d.kind === 'updated' ? 'Updated. A newer snapshot of your data is ready.' : '');
      if (message === said) return;
      said = message;
      if (!message) { host.replaceChildren(); return; }
      if (out) {
        const gone = out === OUT;
        host.replaceChildren(el('div', { class: 'd-alert bad', id: 'sync-out' }, el('span', { class: 'd-pill' }, gone ? 'Signed out' : 'No contact'),
          gone ? el('span', null, 'You were signed out. ', el('a', { id: 'sync-signin', href: HOME }, 'Sign in again'), ' to see new data.') : el('span', null, out)));
        return;
      }
      const parts = [el('span', { class: 'd-pill' }, 'Update'), el('span', null, message)];
      if (d.kind === 'updated') {
        const button = el('button', { type: 'button', class: 'd-btn sm', id: 'sync-show' }, 'Show the new data');
        button.addEventListener('click', () => reload('new'));
        parts.push(button);
      }
      host.replaceChildren(el('div', { class: 'd-alert info' }, ...parts));
    };
    const arm = (ms) => { if (ms !== null && timer === null) timer = win.setTimeout(tick, ms); };
    async function tick() {
      timer = null;
      if (win.document.hidden) return arm(delay);
      let got = null, bad = null;
      try { got = parseSync((await read('profile.json')).sync); } catch (e) { bad = e || {}; }
      if (bad) {
        fails += 1;
        if (fails >= 3) { out = [401, 403, 404].includes(bad.status) ? OUT : LOST; paint(last); }
        return fails >= 8 ? undefined : arm(wait(delay, fails, bad));
      }
      if (fails) { fails = 0; if (out) { out = ''; paint(last); } }
      if (!got) return arm(delay); // a profile with no state in it changes nothing: the banner stays and the next poll tries again
      const d = syncDecide(shown, got);
      paint(d);
      if (d.kind === 'banner') { delay = syncDelay(got); arm(delay); } // an answer ends the polling
    }
    const first = syncDecide(shown, state.sync);
    win.setTimeout(() => paint(first), 100); // the status region is there, empty, before it is filled, so a screen reader says the first banner too (issue 259)
    if (first.kind === 'banner') arm(delay);
  }

  // The bar under the header: the sync banner, then the character switch (links; only with more than one character), Hide names, and the link to the signed-in home.
  function drawChrome() {
    const bar = win.document.getElementById('chrome');
    if (!bar || !state) return;
    drawSynced();
    if (!bar.querySelector('#sync')) { bar.replaceChildren(el('div', { id: 'sync', role: 'status' }), el('div', { class: 'row', id: 'chrome-row' })); bar.hidden = false; }
    const parts = [];
    if (state.labels.length > 1) {
      const group = el('div', { class: 'd-seg', role: 'group', 'aria-label': 'Character' });
      // Issue 259: the switch is a row of links (each one a real address of this page, so it opens in a new tab too), the character shown marked with aria-current, not buttons that navigate.
      for (const n of state.labels) {
        const here = n.pos === state.pos, a = el('a', { href: link(n.pos, hidden) + '#shown', 'data-pos': String(n.pos) }, n.text);
        if (here) { a.setAttribute('aria-current', 'true'); a.addEventListener('click', (e) => e.preventDefault()); } // the character already shown: nothing to load
        group.append(a);
      }
      parts.push(group);
    }
    const hide = el('button', { type: 'button', class: 'd-btn sm', id: 'hide-names', 'aria-pressed': String(hidden) }, 'Hide names');
    hide.addEventListener('click', () => go(link(state.pos, !hidden) + '#names'));
    parts.push(hide, el('a', { class: 'd-btn sm quiet', id: 'home-link', href: HOME, title: 'Opens the Imperium home page, where Sign out, Sign out everywhere and Unlink and delete my data are' }, 'Account page: sign out or delete data'));
    bar.querySelector('#chrome-row').replaceChildren(...parts);
    watchSync();
  }

  // Issue 259: a character, Hide names or "Show the new data" loads the page again with a fragment (not stored); the page that loads with one focuses the work area, says what changed and clears it.
  function said(kind, label, hide) { const t = { shown: 'Showing ' + (label || 'the character'), names: hide ? 'Names hidden' : 'Names shown', new: 'Showing the new data' }; return Object.hasOwn(t, kind) ? t[kind] : ''; }
  function announce() {
    const m = /^#(shown|names|new)$/.exec(win.location.hash), main = win.document.getElementById('main'), line = win.document.getElementById('sr'), mine = state.labels.find((n) => n.pos === state.pos);
    if (!m) return;
    win.history.replaceState(null, '', win.location.pathname + win.location.search);
    if (main) main.focus({ preventScroll: true });
    if (line) win.setTimeout(() => { line.textContent = said(m[1], mine && mine.text, hidden); }, 100);
  }
  async function load() {
    const profile = await read('profile.json');
    const files = [];
    for (const d of list(profile.datasets)) if (d && typeof d.file === 'string' && FILE.test(d.file) && d.file !== 'profile.json' && !files.includes(d.file)) files.push(d.file);
    if (!files.length) throw new Error('no dataset');
    const names = files.slice(0, MAX_DATASETS), pos = wantPos <= names.length ? wantPos : 1;
    const dataset = await read(names[pos - 1]);
    const mine = { pos, dataset, sync: parseSync(profile.sync), labels: [label(dataset, pos)] };
    state = mine;
    // The other datasets are read one after the other, for the switch and the aliases; they are waited for only when the names are to be hidden.
    const all = []; // by position, so the aliases do not depend on which character is shown
    all[pos - 1] = dataset;
    const rest = (async () => {
      for (let n = 1; n <= names.length; n++) {
        if (n === pos) continue;
        try { const other = await read(names[n - 1]); all[n - 1] = other; mine.labels.push(label(other, n)); } catch (e) { /* a dataset that cannot be read now is left out of the switch */ }
      }
      mine.labels.sort((a, b) => a.pos - b.pos);
    })();
    if (hidden) { await rest; hideNames(collect(all.filter(Boolean))); }
    drawChrome();
    announce();
    rest.then(() => { if (state === mine) drawChrome(); });
    return win.PortalAdapter.build(dataset, { skillIds: await skillIds() });
  }
  // The ids of the editor's skills, from its fixed picture table (asked for once): the adapter uses them only to tell which skill a name and type is; if unread no skill has a picture.
  async function skillIds() {
    try {
      const r = await real('/skill-pictures/map.json', { credentials: 'same-origin' });
      const map = r.ok ? await r.json() : null;
      return map && map.skills && typeof map.skills === 'object' ? Object.keys(map.skills).slice(0, 2000) : [];
    } catch (e) { return []; }
  }
  // The first read fails (a new link with no snapshot yet, a stopped link, a server that is behind): the page says so in the portal's words with a link home, not with the editor's "did not answer" card. The reads the
  // page's own 5 s status poll causes are cut to one at 15 s, 30 s, 60 s, 2 min and 4 min, then none. A read that works after a failure loads the page again.
  const RETRY_MAX = 5;
  let miss = null; // { n, until, error }: failures in a row, when the next read may be made, and the error to give till then
  function showEmpty(e) {
    const main = win.document.getElementById('main'), warn = win.document.getElementById('gamewarn');
    if (!main || main.querySelector('#portal-empty')) return;
    const none = [404, 401, 403].includes(e && e.status), retry = el('button', { type: 'button', class: 'd-btn', id: 'empty-retry' }, 'Try again');
    retry.addEventListener('click', () => reload());
    main.replaceChildren(el('section', { id: 'portal-empty', class: 'card d-panel', role: 'status' },
      el('h2', { class: 'd-head' }, none ? 'Your data is not here yet' : 'Your data could not be read'),
      el('p', null, none ? 'There is no data to show for you right now. Your account may not be linked yet, your link may be on hold, or the first snapshot may still be on its way (it can take a few minutes after you link). Go to the home page to check your link, or try again later.' : 'Something went wrong while it was read. Try again in a moment, or come back later.'),
      el('div', { class: 'row mt12' }, el('a', { class: 'd-btn primary', id: 'empty-home', href: HOME }, 'Back to the home page'), retry)));
    if (warn) new win.MutationObserver(() => { if (!state && warn.className !== 'hide') warn.className = 'hide'; }).observe(warn, { attributes: true, attributeFilter: ['class'] });
  }
  win.PortalStandin.install({
    async get(pathname, params) {
      if (miss && (miss.n >= RETRY_MAX || Date.now() < miss.until)) throw miss.error;
      if (!pending) {
        pending = load().catch((e) => { // a failed read is tried again, later
          pending = null;
          const n = (miss ? miss.n : 0) + 1;
          miss = { n, until: Date.now() + wait(15000, n - 1, e), error: e };
          if (!state) showEmpty(e);
          throw e;
        });
      }
      const routes = await pending;
      if (miss) { miss = null; reload(); }
      const key = win.PortalAdapter.routeKey(pathname, params); // four routes take one number in their query (the base, the container)
      return Object.prototype.hasOwnProperty.call(routes, key) ? routes[key] : undefined;
    },
  });

  // The note above a tab (first in its body), set as text and put back each time the tab is drawn: a lead and, after the first line break, the rest behind a More / Less button. An opened note stays open when the tab is drawn again; another tab starts closed.
  function showNotes() {
    const main = win.document.getElementById('main');
    if (!main || typeof win.MutationObserver !== 'function') return;
    let notes = null, drawn = '', drawnKey = '', open = false, held = false; // held: the More button had the focus when the page drew the tab again (issue 262: it is given back)
    win.document.addEventListener('focusin', (e) => { held = e.target.id === 'portal-note-btn'; });
    const make = (tag, text) => { const e = win.document.createElement(tag); if (text) e.textContent = text; return e; };
    const build = (text) => {
      const line = make('div'), cut = text.indexOf('\n'), lead = cut < 0 ? text : text.slice(0, cut), more = cut < 0 ? '' : text.slice(cut + 1).trim();
      line.id = 'portal-note'; line.className = 'mut'; line.setAttribute('role', 'note'); line.setAttribute('aria-label', 'About this tab');
      line.appendChild(make('p', lead));
      if (!more) return line;
      const button = make('button'), rest = make('p', more);
      const say = () => { button.textContent = open ? 'Less' : 'More'; button.setAttribute('aria-label', button.textContent + ' about this tab'); button.setAttribute('aria-expanded', String(open)); rest.hidden = !open; };
      button.type = 'button'; button.className = 'd-btn sm'; button.id = 'portal-note-btn'; rest.id = 'portal-note-more'; button.setAttribute('aria-controls', 'portal-note-more');
      say();
      button.addEventListener('click', () => { open = !open; say(); });
      line.appendChild(button); line.appendChild(rest);
      return line;
    };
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
      if (line && drawn === text && drawnKey === key && line.parentNode === body && body.firstChild === line) return;
      if (key !== drawnKey) open = false;
      if (line) line.remove();
      line = build(text);
      drawn = text; drawnKey = key;
      body.insertBefore(line, body.firstChild);
      const more = line.querySelector('button');
      if (held && more) more.focus();
    };
    new win.MutationObserver(draw).observe(main, { childList: true, subtree: true });
    win.fetch('/api/portal/notes').then((r) => r.json()).then((n) => { notes = n && typeof n === 'object' ? n : null; draw(); }, () => {});
  }

  // The category rail of Research and Crafting asks for a picture per category, which the portal does not serve, so the page writes the name on each button. Once no picture is left in a rail, the box that repeats the
  // chosen name is taken out and the rail is marked as text (its count attribute is then no number, so the wide layout, which keys on it, does not apply). A rail with a picture still to load is left as drawn.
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
    // Issue 257: any other cell or summary tile with nothing in it or a bare dash keeps what the eye sees and says "Not reported" to a screen reader.
    for (const cell of main.querySelectorAll('td, .kv > span')) {
      const t = cell.textContent.trim();
      if (!/^[-–—]?$/.test(t) || cell.querySelector('.sr, img, svg, button, a, input, select')) continue;
      cell.textContent = '';
      cell.append(...(t ? [el('span', { 'aria-hidden': 'true' }, t)] : []), el('span', { class: 'sr' }, 'Not reported'));
    }
  }
  // Issue 262: a header cell names its column (scope), and a table with no name takes the one of its card's heading.
  function nameTables(main) {
    for (const th of main.querySelectorAll('thead th:not([scope])')) th.setAttribute('scope', 'col');
    for (const t of main.querySelectorAll('table:not([aria-label])')) {
      const h = t.closest('.card'), n = h && h.querySelector('h2, h3'), name = n ? n.textContent.trim() : '';
      if (name) t.setAttribute('aria-label', name);
    }
  }
  // Issue 261: real text for what the style sheet drew over a hidden dash or "?": "Names not shown", the tier number of a box earned with no delivery record, the board's key.
  function realWords(main) {
    for (const p of main.querySelectorAll('.lcc-standard-none')) if (p.textContent === '—') p.textContent = 'Names not shown';
    for (const b of main.querySelectorAll('.lcc-hc-t.uncertain')) { const n = /, tier (\d+),/.exec(b.getAttribute('aria-label') || ''); if (n && b.textContent === '?') b.textContent = n[1]; }
    const key = main.querySelector('.lcc-bd-headlines');
    if (key && !key.querySelector('.tier-key')) key.append(el('span', { class: 'tier-key' }, 'Filled number = tier earned, delivery not recorded'));
  }
  // Issue 260: on a phone the Player summary scrolls sideways with no scrollbar: it is a named region the keyboard can enter (arrow keys scroll it) while the window is that narrow.
  function reachSummary(main) {
    const narrow = !!win.matchMedia && win.matchMedia('(max-width: 720px)').matches;
    for (const grid of main.querySelectorAll('#sumcard .grid')) {
      if (narrow) { grid.setAttribute('tabindex', '0'); grid.setAttribute('role', 'region'); grid.setAttribute('aria-label', 'Player summary tiles'); }
      else for (const a of ['tabindex', 'role', 'aria-label']) grid.removeAttribute(a);
    }
  }
  // Three Player pages of the editor are not part of the portal (issue 206): Building sets, Customizations and Journey. Their buttons are taken out of the row each time it is drawn; a view kept on one is moved to Character.
  const DROPPED_PAGES = ['buildingsets', 'customizations', 'journey'];
  function dropPages(main) {
    let left = false;
    for (const button of main.querySelectorAll('.sub button[data-sub^="player:"]')) {
      if (!DROPPED_PAGES.includes(String(button.getAttribute('data-sub')).slice('player:'.length))) continue;
      if (button.getAttribute('aria-current') === 'true') left = true;
      button.remove();
    }
    const first = left ? main.querySelector('.sub button[data-sub="player:character"]') : null;
    if (first) first.click();
  }
  // Pictures for the containers of Bases > Inventory (issue 212). The editor's table has no picture slot and its Type is the building's name, not an item id. A row whose Type is on the list below gets the editor's
  // row-picture plate with the picture of the building's item from the editor's item picture table (read once). A Type not on the list gets nothing. Only classes and attributes are set. Each item is the Patent whose
  // unlock set holds that building in the game's data; the two sub-fief totems share one picture.
  const BOX_ITEMS = new Map(Object.entries({
    'Storage Container': 'StorageContainer_Patent', 'Medium Storage Container': 'MediumStorageContainer_Patent', 'Chest': 'BasicContainer_Patent', 'Small Storage Container': 'SpiceSilo_Patent',
    'Small Ore Refinery': 'SmallOreRefinery_Patent', 'Medium Ore Refinery': 'MediumOreRefinery_Patent', 'Large Ore Refinery': 'LargeOreRefinery_Patent',
    'Small Chemical Refinery': 'SmallChemicalRefinery', 'Medium Chemical Refinery': 'MediumChemicalRefinery_Patent', 'Spice Refinery': 'SmallSpiceRefinery',
    'Medium Spice Refinery': 'MediumSpiceRefinery_Patent', 'Large Spice Refinery': 'LargeSpiceRefinery_Patent', 'Fabricator': 'BasicFabricator_Patent',
    'Survival Fabricator': 'SurvivalFabricator_Patent', 'Vehicles Fabricator': 'VehicleFabricator_Patent', 'Weapons Fabricator': 'WeaponsFabricator_Patent',
    'Garment Fabricator': 'WearablesFabricator_Patent', 'Advanced Survival Fabricator': 'AdvancedSurvivalFabricator_Patent', 'Advanced Vehicles Fabricator': 'AdvancedVehiclesFabricator_Patent',
    'Advanced Weapons Fabricator': 'AdvancedWeaponsFabricator_Patent', 'Advanced Garment Fabricator': 'AdvancedWearablesFabricator_Patent',
    'Sub-Fief Console': 'Totem_Small_Patent', 'Advanced Sub-Fief': 'Totem_Patent',
  }));
  const BOX_HEAD = ['container', 'type', 'items', 'slots used'];
  let boxFiles = null, boxAsked = false; // type -> picture address, once the item picture table has been read (empty when it cannot be)
  async function readBoxFiles() {
    const files = new Map();
    try {
      const r = await real('/item-pictures/map.json', { credentials: 'same-origin' }), m = r.ok ? await r.json() : null, names = new Map();
      for (const [t, n] of Object.entries(m.textures)) names.set(n, names.has(n) ? null : t); // two textures for one index: none
      for (const [type, id] of BOX_ITEMS) {
        if (!Object.prototype.hasOwnProperty.call(m.ids, id)) continue;
        const n = m.ids[id], t = names.get(n);
        if (typeof t === 'string' && /^[0-9a-f]{12}$/.test(t) && !(Array.isArray(m.generic) && m.generic.includes(n))) files.set(type, '/item-pictures/' + t + '.png');
      }
    } catch (e) { files.clear(); }
    return files;
  }
  function fillBox(slot) {
    const file = boxFiles.get(slot.getAttribute('data-box'));
    if (!file) { slot.remove(); return; }
    slot.classList.remove('rowpic-wait');
    slot.appendChild(el('img', { class: 'rowimg', src: file, alt: '', width: '36', height: '36', loading: 'lazy', decoding: 'async' }));
  }
  function boxPictures(main) {
    for (const table of main.querySelectorAll('table')) {
      const head = [...table.querySelectorAll('thead th')].map((th) => th.textContent.trim().toLowerCase());
      if (head.length !== 5 || !BOX_HEAD.every((h, i) => head[i] === h)) continue;
      for (const row of table.querySelectorAll('tbody tr')) {
        const first = row.children[0], second = row.children[1];
        if (!first || !second || first.querySelector('.boxpic')) continue;
        const type = second.textContent.trim();
        if (!BOX_ITEMS.has(type) || (boxFiles && !boxFiles.has(type))) continue;
        const slot = el('span', { class: 'rowpic boxpic' + (boxFiles ? '' : ' rowpic-wait'), 'aria-hidden': 'true', 'data-box': type });
        first.insertBefore(slot, first.firstChild);
        if (boxFiles) fillBox(slot);
      }
    }
    if (!boxFiles && !boxAsked && main.querySelector('.boxpic')) {
      boxAsked = true;
      readBoxFiles().then((files) => { boxFiles = files; for (const slot of main.querySelectorAll('.boxpic.rowpic-wait')) fillBox(slot); });
    }
  }
  function tidy() {
    const main = win.document.getElementById('main');
    if (!main || typeof win.MutationObserver !== 'function') return;
    const run = () => { dropPages(main); fitRails(main); sayNotReported(main); nameTables(main); realWords(main); reachSummary(main); boxPictures(main); boxMarks(main); boxReveal(main); skillPlates(main); };
    new win.MutationObserver(run).observe(main, { childList: true, subtree: true });
    boxClicks(main);
    if (win.matchMedia) win.matchMedia('(max-width: 720px)').addEventListener('change', run); // the window crosses the phone width
    run();
  }
  // Issue 209: a press on a container row (not on a control) presses the row's own Open button; after either press the card under the table (#inv) is brought into view and its heading takes the focus. The open row is marked.
  let boxWant = null; // the container just asked for, until the card for it is drawn (or five seconds)
  const boxTable = (t) => { const h = [...t.querySelectorAll('thead th')].map((th) => th.textContent.trim().toLowerCase()); return h.length === 5 && BOX_HEAD.every((x, i) => h[i] === x); };
  function boxReveal(main) {
    const card = boxWant && main.querySelector('#inv h3[title="Inventory number ' + boxWant.id + '"]');
    if (boxWant && Date.now() > boxWant.until) boxWant = null;
    if (!card || !boxWant) return;
    boxWant = null;
    card.setAttribute('tabindex', '-1');
    card.scrollIntoView({ block: 'start', behavior: win.matchMedia && win.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
    card.focus({ preventScroll: true });
  }
  function boxMarks(main) {
    const card = main.querySelector('#inv h3[title^="Inventory number "]'), id = card ? card.getAttribute('title').slice(17) : '';
    for (const b of main.querySelectorAll('button[data-act="openInv"]')) {
      const row = b.closest('tr');
      if (row && boxTable(row.closest('table'))) { row.classList.add('boxrow'); row.classList.toggle('boxrow-on', b.getAttribute('data-id') === id); }
    }
  }
  function boxClicks(main) {
    main.addEventListener('click', (e) => {
      const t = e.target instanceof win.Element ? e.target : null, row = t && t.closest('tbody tr'), button = row && row.querySelector('button[data-act="openInv"]');
      if (!button || !boxTable(row.closest('table')) || String(win.getSelection()).length) return;
      const own = t.closest('button');
      if (own ? own !== button : t.closest('a, input, select, textarea')) return;
      boxWant = { id: button.getAttribute('data-id'), until: Date.now() + 5000 };
      if (!own) button.click();
      boxReveal(main);
    });
  }
  // Issue 205: a skill, or a school, with no picture is a plain plate with initials in place of the editor's hatched square (a school the data does not give: "?"). The data has no cost of a rank, so "0 pts to max" is taken out.
  function skillPlates(main) {
    for (const plate of main.querySelectorAll('.sk-ic.sk-ph:not([data-mono])')) {
      const at = plate.closest('.sk-row, .sk-tab, .sk-shead'), name = at && at.querySelector('.sk-nm, .sk-tt b, .sk-sname'), words = (name ? name.textContent : '').match(/[A-Za-z0-9]+/g) || [];
      plate.setAttribute('data-mono', '');
      plate.textContent = /not reported/i.test(name ? name.textContent : '') || !words.length ? '?' : (words.length > 1 ? words[0][0] + words[1][0] : words[0].slice(0, 2)).toUpperCase();
    }
    for (const sub of main.querySelectorAll('.sk-sub')) if (/ · \d+ pts? to max/.test(sub.textContent)) sub.textContent = sub.textContent.replace(/ · \d+ pts? to max/, '');
  }
  // the page's body does not exist yet while this script runs in the head
  if (win.document.readyState === 'loading') win.document.addEventListener('DOMContentLoaded', () => { showNotes(); tidy(); }, { once: true });
  else { showNotes(); tidy(); }
})(window);
