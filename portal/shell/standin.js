// The stand-in for the editor's server. The editor's page talks to its own server with fetch('/api/...'); on the hosted site there is no such server, so this file puts
// a fetch of its own in front of the page's, and answers those calls from a data source that the portal supplies. It loads before every editor script.
//
//   - A GET of a same-origin /api/... path is answered from the data source: source.get(pathname, searchParams) returns the answer (an object or an array), or undefined for
//     a path it does not know. An unknown path answers 200 with an empty object, never an error (a page that asks for something the portal does not carry shows it as empty).
//   - Every request that is not a GET, to any address, is refused and counted: 409, code read_only, the answer of a read-only server. The refusal is also the editor's own
//     in read-only mode (its api() never sends a write); this is the second lock, for a handler that is reached some other way.
//   - A request to another origin is refused too (the page's policy would block it anyway) and counted.
//   - Any other same-origin GET (the pictures' map files and so on) goes to the browser's own fetch.
//   - Nothing is written to cookies or browser storage, and nothing here reads them.
//   - The identity ids never leave this file: whatever the source returns, the keys that name an account (platform, Funcom, FLS, database, account and controller ids)
//     are removed from the answer before the page sees it.
(function (win) {
  'use strict';
  if (win.PortalStandin) return;
  const real = win.fetch.bind(win); // the browser's own fetch, kept here for the pass-through of a static file
  const stats = { get: 0, paths: [], refused: 0, refusedPaths: [], unknown: [], blocked: [], failed: [] };
  const REFUSAL = { error: 'This viewer is read-only: nothing can be changed here.', code: 'read_only' };
  // keys compared in lower case with "_" and "-" taken out: platformId, platform_id, FuncomId ...
  const IDENTITY = new Set(['platformid', 'funcomid', 'flsid', 'accountid', 'controllerid', 'playerstateid', 'pawnid', 'dbid', 'ids', 'identity']);
  const keyOf = (k) => String(k).toLowerCase().replace(/[_-]/g, '');

  // A copy of the answer without the identity keys, at every depth. Only plain data is copied (the answer is JSON in the end).
  function scrub(v) {
    if (Array.isArray(v)) return v.map(scrub);
    if (v && typeof v === 'object') {
      const o = {};
      for (const k of Object.keys(v)) if (!IDENTITY.has(keyOf(k))) o[k] = scrub(v[k]);
      return o;
    }
    return v;
  }
  const answer = (body, status) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' } });
  const note = (list, v) => { if (list.length < 200) list.push(v); };

  let installed = false;
  function install(source) {
    if (!source || typeof source.get !== 'function') throw new TypeError('the stand-in needs a data source with a get(pathname, params) function');
    if (installed) throw new Error('the stand-in is installed already');
    installed = true;
    win.fetch = async function standinFetch(input, init) {
      const req = typeof Request !== 'undefined' && input instanceof Request ? input : null;
      const method = String((init && init.method) || (req && req.method) || 'GET').toUpperCase();
      let u;
      try { u = new URL(req ? req.url : String(input), win.location.href); } catch (e) { return Promise.reject(new TypeError('Failed to fetch')); }
      if (method !== 'GET') { stats.refused++; note(stats.refusedPaths, method + ' ' + u.pathname); return answer(REFUSAL, 409); }
      if (u.origin !== win.location.origin) { note(stats.blocked, u.origin + u.pathname); return Promise.reject(new TypeError('Failed to fetch')); }
      if (!u.pathname.startsWith('/api/')) return real(input, init);
      stats.get++; note(stats.paths, u.pathname);
      let body;
      try { body = await source.get(u.pathname, u.searchParams); } catch (e) { note(stats.failed, u.pathname); return answer({ error: 'The portal data could not be read.', code: 'unavailable' }, 503); }
      if (body === undefined || body === null) { note(stats.unknown, u.pathname); return answer({}, 200); }
      return answer(scrub(body), 200);
    };
  }
  win.PortalStandin = Object.freeze({ install, scrub, stats: () => JSON.parse(JSON.stringify(stats)) });
})(window);
