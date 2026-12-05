// The portal's data source for the stand-in: reads the portal's own data from this same server (the profile, then the first dataset it names) with the browser's fetch
// as it was before the stand-in took its place, shapes it with the adapter, and answers the page's reads from that. These are the only requests the shell makes beyond
// its own files. The folder is named by <meta name="portal-data"> in the page (a plain path under this server); a profile entry is taken only if it is a plain file name.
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
    return win.PortalAdapter.build(await read(entry.file));
  }
  win.PortalStandin.install({
    async get(pathname) {
      if (!pending) pending = load().catch((e) => { pending = null; throw e; }); // a failed read is tried again at the next call
      const routes = await pending;
      return Object.prototype.hasOwnProperty.call(routes, pathname) ? routes[pathname] : undefined;
    },
  });
})(window);
