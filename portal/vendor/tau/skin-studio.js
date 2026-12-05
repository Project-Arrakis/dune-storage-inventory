// The Skin studio dialog (#1472, slice 1): the control for the skin that skin-boot.js reads, checks and applies. It is opened from the "Skin studio..." item of the Theme menu (theme-menu.js) and holds
// no rule about what a skin may contain: every skin that is applied, saved, imported or exported goes through TauSkin (skin-boot.js), whose reader is the only gate.
// What it does, as the approved mock does (docs/design/mock/skin-studio):
//   Skin presets    the standard look and six presets as cards with Apply; the saved profiles (at most 12, kept in this browser only) with Apply and Delete (asks first)
//   Colours         use custom colours, appearance, four colours and five fine-tune colours, a live preview, and the contrast checks; a skin that fails cannot be applied or saved, and the reason is shown in words
//   Type and shapes body and heading font, text size (100 to 125 %), heading letter spacing and capitals, corner roundness, row height and spacing, shadow; the same preview
//   Later slices    Shell structure, Navigation builder and Widget layout are marked and hold no control yet
//   Actions         Apply to the page, Save profile, Duplicate, Export JSON, Import JSON (a text box: pasted text is checked first, a good file becomes a draft, a bad one is listed and changes nothing),
//                   Reset to the standard look; before something throws away changes that are not applied, a question under the state box asks (focus on Keep editing; Escape means Keep editing)
// Built with createElement, textContent and fixed attribute names only (no markup from a string, no style attribute: the preview and the swatches get their colours through the style object, from checked values).
(function (root) {
  'use strict';
  const doc = root.document;
  const T = root.TauSkin;
  if (!doc || !T || root.TauSkinStudio) return;

  const MAX_NAME = 40;
  const HEXV = /^#[0-9a-f]{6}$/;
  const TABS = ['presets', 'colours', 'type', 'shell', 'nav', 'widgets'];
  const TAB_NAMES = { presets: 'Skin presets', colours: 'Colours', type: 'Type and shapes', shell: 'Shell structure', nav: 'Navigation builder', widgets: 'Widget layout' };
  const LATER = {
    shell: ['Where the tab bar sits and how wide the page is. Today the editor has one shell: a header with the tab bar under it.', 'It changes how every page is laid out, so it comes after colours and shapes and is built and tested on its own.'],
    nav: ['Reorder, hide and rename the six top tabs (and later the sub-tabs of Player). Help always stays, so there is a way back.', 'Not planned: custom pages or menu entries of your own; the editor’s pages are fixed.'],
    widgets: ['Choose which cards a page shows and in what order, on the pages that are a stack of cards, with up and down buttons so that it works from the keyboard.', 'It needs every card on a page to have a fixed name first. The Command Center board, the maps and the tables keep their own layout.'],
  };
  const OVR = T.OVR;

  const S = {
    tab: 'presets', theme: 'dark', applied: null, draft: null, draftId: null, origin: null, saved: [], json: null, jsonOpener: null, opener: null, confirmId: null, msg: '',
  };
  let loaded = false;
  let stale = false;
  let dlg = null;
  let built = false;
  let gateState = { ok: true, checks: [], notes: [] };
  let pending = null;
  let listBlocked = false; // the browser did not keep the last list: what this dialog holds is then the only copy
  const LISTMSG = 'The list of saved profiles was changed in another window, so it was read again.';

  const clone = (v) => JSON.parse(JSON.stringify(v));
  const find = (id) => { const p = T.PRESETS.find((x) => x.id === id); if (p) return { id: p.id, skin: clone(p.skin) }; if (id === 'std') return { id: 'std', skin: T.standard(S.theme) }; const s = S.saved.find((x) => x.id === id); return s ? { id: s.id, skin: clone(s.skin) } : null; };
  const same = (a, b) => T.same(a, b);

  /* ---- small builders (createElement and textContent only; attribute names are fixed here, never from a skin) ---- */
  const h = (tag, attrs, kids) => {
    const e = doc.createElement(tag);
    Object.keys(attrs || {}).forEach((k) => {
      const v = attrs[k];
      if (v === false || v === null || v === undefined) return;
      if (k === 'style' || /^on/i.test(k)) throw new Error('not allowed: ' + k);
      if (k === 'text') e.textContent = v; else e.setAttribute(k, v === true ? '' : String(v));
    });
    (kids || []).forEach((c) => { if (c) e.appendChild(typeof c === 'string' ? doc.createTextNode(c) : c); });
    return e;
  };
  const $ = (id) => doc.getElementById('ss-' + id);
  const $$ = (sel, r) => Array.prototype.slice.call((r || dlg).querySelectorAll(sel));
  const safeHex = (v) => (typeof v === 'string' && HEXV.test(v.toLowerCase()) ? v.toLowerCase() : '#000000');
  const isDark = () => S.theme !== 'light';
  const themeWord = (t) => (t === 'light' ? 'Dayside' : 'Dark');
  const densityWord = (s) => T.DENSITY[s.shape.density][0];
  const hexIn = (v) => { let x = v.trim(); if (x && x[0] !== '#') x = '#' + x; return HEXV.test(x.toLowerCase()) ? x.toLowerCase() : null; };
  const say = (m) => { S.msg = m; $('msg').textContent = ''; root.setTimeout(() => { if ($('msg')) $('msg').textContent = S.msg; }, 20); };
  const isDirty = () => !same(S.draft, S.applied.skin) || S.draftId !== S.applied.id;

  const swatches = (skin) => {
    const c = skin.colours.custom ? skin.colours : T.standard(S.theme).colours;
    const w = h('span', { class: 'ss-sw', 'aria-hidden': 'true' });
    [c.background, c.panel, c.accent, c.secondary].forEach((col) => { const i = h('i'); i.style.setProperty('--ss-sw', safeHex(col)); w.appendChild(i); });
    return w;
  };

  /* ---- the dialog ---- */
  function field(id, label, extra) {
    return h('div', { class: 'ss-fld' }, [h('label', { for: 'ss-' + id, text: label }), extra]);
  }
  function build() {
    if (built) return;
    built = true;
    const btn = (id, text, cls, attrs) => h('button', Object.assign({ type: 'button', id: 'ss-' + id, class: 'd-btn' + (cls ? ' ' + cls : '') }, attrs || {}), [text]);
    const closeIcon = doc.createElementNS('http://www.w3.org/2000/svg', 'svg');
    closeIcon.setAttribute('class', 'd-i'); closeIcon.setAttribute('viewBox', '0 0 24 24'); closeIcon.setAttribute('aria-hidden', 'true');
    const cp = doc.createElementNS('http://www.w3.org/2000/svg', 'path'); cp.setAttribute('d', 'M6 6l12 12M18 6L6 18'); cp.setAttribute('fill', 'none'); cp.setAttribute('stroke', 'currentColor'); cp.setAttribute('stroke-width', '2'); cp.setAttribute('stroke-linecap', 'round');
    closeIcon.appendChild(cp);
    const close = h('button', { type: 'button', id: 'ss-close', class: 'd-btn icon quiet', 'aria-label': 'Close the skin studio' }, [closeIcon]);

    dlg = h('dialog', { id: 'ss-dialog', class: 'ss-dlg', 'aria-labelledby': 'ss-title' });
    dlg.appendChild(h('div', { class: 'ss-head' }, [
      h('div', {}, [h('h2', { id: 'ss-title', text: 'Skin studio' }), h('p', { text: 'A skin is a small file of colours, type and shape. It is kept in this browser only; the standard look is always one button away.' })]),
      close,
    ]));
    dlg.appendChild(h('div', { class: 'ss-meta' }, [
      field('name', 'Skin name', h('input', { class: 'd-input', id: 'ss-name', maxlength: String(MAX_NAME), autocomplete: 'off' })),
      field('author', 'Author', h('input', { class: 'd-input', id: 'ss-author', maxlength: String(MAX_NAME), autocomplete: 'off' })),
    ]));
    dlg.appendChild(h('div', { class: 'ss-acts', role: 'group', 'aria-label': 'Skin actions' }, [
      btn('apply', 'Apply to the page', 'primary'), btn('save', 'Save profile'), btn('dup', 'Duplicate'),
      btn('export', 'Export JSON', '', { 'aria-expanded': 'false', 'aria-controls': 'ss-jx' }), btn('import', 'Import JSON', '', { 'aria-expanded': 'false', 'aria-controls': 'ss-jx' }),
      btn('reset', 'Reset to the standard look', 'quiet'),
    ]));
    dlg.appendChild(h('div', { class: 'ss-state', id: 'ss-state' }, [
      h('p', { id: 'ss-applied' }),
      h('p', { id: 'ss-block', class: 'ss-why', hidden: true, 'aria-live': 'polite' }, [h('span', { id: 'ss-block-t' }), ' ', btn('goto', 'Show the checks', 'sm quiet')]),
      h('p', { id: 'ss-savewhy', class: 'ss-info', hidden: true }),
      h('p', { id: 'ss-msg', class: 'ss-ok', role: 'status', 'aria-live': 'polite' }),
    ]));
    dlg.appendChild(h('div', { class: 'ss-ask', id: 'ss-ask', role: 'group', 'aria-labelledby': 'ss-ask-msg', hidden: true }, [
      h('p', { id: 'ss-ask-msg', role: 'alert' }),
      h('div', { class: 'ss-row' }, [btn('ask-go', 'Discard', 'primary'), btn('ask-keep', 'Keep editing')]),
    ]));
    dlg.appendChild(h('section', { class: 'ss-jx', id: 'ss-jx', 'aria-labelledby': 'ss-jx-h', hidden: true }, [
      h('h3', { id: 'ss-jx-h', text: 'Skin JSON' }), h('p', { id: 'ss-jx-help' }),
      h('label', { class: 'sr', for: 'ss-jx-text', text: 'Skin JSON text' }),
      h('textarea', { class: 'd-input', id: 'ss-jx-text', rows: '9', spellcheck: 'false', autocomplete: 'off', 'aria-describedby': 'ss-jx-help' }),
      h('div', { class: 'ss-row' }, [btn('jx-run', 'Check and import', 'primary'), btn('jx-copy', 'Copy'), btn('jx-close', 'Close', 'quiet')]),
      h('div', { id: 'ss-jx-out', role: 'alert' }),
    ]));
    dlg.appendChild(h('div', { class: 'ss-tabs', role: 'tablist', 'aria-label': 'Skin studio sections', id: 'ss-tabs' }, TABS.map((t, i) => h('button', { type: 'button', role: 'tab', id: 'ss-tab-' + t, 'aria-controls': 'ss-pan-' + t, 'aria-selected': i === 0 ? 'true' : 'false', tabindex: i === 0 ? false : '-1' },
      [TAB_NAMES[t]].concat(LATER[t] ? [' ', h('span', { class: 'ss-later', text: 'Later slice' })] : [])))));
    const body = h('div', { class: 'ss-body', id: 'ss-body' });
    dlg.appendChild(body);
    const panel = (t, kids) => { const p = h('section', { role: 'tabpanel', id: 'ss-pan-' + t, 'aria-labelledby': 'ss-tab-' + t, tabindex: '-1', hidden: t !== 'presets' }, kids); body.appendChild(p); return p; };

    panel('presets', [
      h('h3', { text: 'Skin presets' }),
      h('p', { class: 'ss-lead', text: 'Each preset bundles colours, type and shape. Apply puts it on the page at once. To make it your own, change it on the Colours or Type and shapes tab (the preview is there), then give it a name and press Save profile.' }),
      h('p', { class: 'ss-info', id: 'ss-showline', role: 'status' }),
      h('ul', { class: 'ss-grid', id: 'ss-presets', 'aria-label': 'Skin presets' }),
      h('h4', { id: 'ss-saved-h', tabindex: '-1' }, ['Your saved profiles ', h('span', { class: 'ss-flag', id: 'ss-saved-count' })]),
      h('ul', { class: 'ss-saved', id: 'ss-saved', 'aria-labelledby': 'ss-saved-h' }),
      h('p', { class: 'ss-empty', id: 'ss-saved-empty', hidden: true, text: 'No saved profiles yet. Change a preset, give it a name and press Save profile.' }),
      h('p', { class: 'ss-note', text: 'Profiles are kept in this browser only. Export JSON to keep a copy, or to move a profile to another browser.' }),
    ]);

    const cf = h('div', { class: 'ss-cgrid', id: 'ss-c-fields' });
    [['background', 'Background'], ['panel', 'Panel'], ['accent', 'Accent'], ['secondary', 'Secondary (headings)']].forEach((x) => {
      cf.appendChild(h('div', { class: 'ss-f' }, [h('label', { for: 'ss-c-' + x[0] + '-hex', text: x[1] }),
        h('div', { class: 'ss-crow' }, [h('input', { type: 'color', id: 'ss-c-' + x[0] + '-pick', 'aria-label': x[1] + ', colour picker' }), h('input', { class: 'd-input', id: 'ss-c-' + x[0] + '-hex', maxlength: '7', spellcheck: 'false', autocomplete: 'off', 'aria-describedby': 'ss-c-' + x[0] + '-err' })]),
        h('p', { class: 'ss-err', id: 'ss-c-' + x[0] + '-err' })]));
    });
    const of = h('div', { class: 'ss-cgrid', id: 'ss-o-fields' });
    OVR.forEach((x) => of.appendChild(h('div', { class: 'ss-f' }, [h('label', { for: 'ss-o-' + x[0], text: x[1] }), h('input', { class: 'd-input', id: 'ss-o-' + x[0], maxlength: '7', placeholder: 'Auto', spellcheck: 'false', autocomplete: 'off', 'aria-describedby': 'ss-o-hint ss-o-' + x[0] + '-err' }), h('p', { class: 'ss-err', id: 'ss-o-' + x[0] + '-err' })])));
    of.appendChild(h('p', { class: 'ss-hint', id: 'ss-o-hint', text: 'Empty means Auto. A colour you type must pass its contrast check, or the skin cannot be applied.' }));
    panel('colours', [
      h('h3', { text: 'Colours' }),
      h('p', { class: 'ss-lead', text: 'Four colours and a light or dark appearance; the studio works out the other colours and checks that every text is readable. Nothing that fails the checks can be applied or saved, and the reason is shown next to the buttons at the top.' }),
      h('div', { class: 'ss-split' }, [
        h('div', { class: 'ss-ctl' }, [
          h('label', { class: 'ss-chk' }, [h('input', { type: 'checkbox', id: 'ss-c-custom' }), ' Use custom colours ', h('span', { class: 'ss-mut', text: '(off: the look’s own colours or the palette you chose)' })]),
          h('fieldset', {}, [h('legend', { text: 'Appearance of these colours' }),
            h('div', { class: 'ss-rads' }, [h('label', { class: 'ss-rad' }, [h('input', { type: 'radio', name: 'ss-c-app', value: 'dark' }), ' Dark']), h('label', { class: 'ss-rad' }, [h('input', { type: 'radio', name: 'ss-c-app', value: 'light' }), ' Dayside'])]),
            h('p', { class: 'ss-hint', text: 'A skin’s colours show in their own appearance only, as palettes do.' })]),
          cf,
          h('details', { class: 'ss-fine', id: 'ss-c-fine' }, [h('summary', { text: 'Fine-tune five colours (optional)' }), of]),
        ]),
        h('div', { class: 'ss-pvcol' }, [h('p', { class: 'ss-pvh', id: 'ss-pv1-h', text: 'Preview' }), h('div', { class: 'ss-pv', id: 'ss-pv-c', 'aria-hidden': 'true', inert: true })]),
      ]),
      h('div', { class: 'ss-gate', id: 'ss-gate' }, [h('h4', { id: 'ss-gate-h', text: 'Contrast checks' }), h('p', { class: 'ss-sum', id: 'ss-gate-sum', role: 'status', 'aria-live': 'polite' }),
        h('details', { class: 'ss-all' }, [h('summary', { text: 'Show every check' }), h('table', {}, [h('thead', {}, [h('tr', {}, ['Check', 'Result', 'Needs', 'Status'].map((x) => h('th', { scope: 'col', text: x })))]), h('tbody', { id: 'ss-gate-rows' })])]),
        h('ul', { id: 'ss-gate-notes' })]),
    ]);

    const opt = (sel, map) => Object.keys(map).forEach((k) => sel.appendChild(h('option', { value: k, text: map[k][0] })));
    const selBody = h('select', { class: 'd-select', id: 'ss-t-body' }); opt(selBody, T.BODY_FONTS);
    const selHead = h('select', { class: 'd-select', id: 'ss-t-head' }); opt(selHead, T.HEAD_FONTS);
    const selShadow = h('select', { class: 'd-select', id: 'ss-s-shadow' }); opt(selShadow, T.SHADOW);
    const dens = h('div', { class: 'ss-rads', id: 'ss-s-density' });
    Object.keys(T.DENSITY).forEach((k) => dens.appendChild(h('label', { class: 'ss-rad' }, [h('input', { type: 'radio', name: 'ss-s-den', value: k }), ' ' + T.DENSITY[k][0] + ' (rows ' + T.DENSITY[k][1] + ' px)'])));
    const range = (id, label, min, max, step, hint) => h('div', { class: 'ss-f' }, [h('label', { for: 'ss-' + id, text: label }),
      h('div', { class: 'ss-rng' }, [h('input', { type: 'range', id: 'ss-' + id, min: String(min), max: String(max), step: String(step) }), h('output', { id: 'ss-' + id + '-o', for: 'ss-' + id })]), hint ? h('p', { class: 'ss-hint', text: hint }) : false]);
    panel('type', [
      h('h3', { text: 'Type and shapes' }),
      h('p', { class: 'ss-lead', text: 'Text, corners, row height and shadow. Text never goes below the editor’s own size: 12 px for names and 11 px for small print.' }),
      h('div', { class: 'ss-split' }, [
        h('div', { class: 'ss-ctl' }, [
          h('div', { class: 'ss-cgrid' }, [
            h('div', { class: 'ss-f' }, [h('label', { for: 'ss-t-body', text: 'Body font' }), selBody, h('p', { class: 'ss-hint', text: 'Fonts already on the computer only; nothing is downloaded.' })]),
            h('div', { class: 'ss-f' }, [h('label', { for: 'ss-t-head', text: 'Heading font' }), selHead, h('p', { class: 'ss-hint', text: 'Dune Rise is shown while Font in the Theme menu is Dune Rise (the default); the skin only chooses it as its heading font.' })]),
          ]),
          range('t-scale', 'Text size', 100, 125, 5, '100% is the standard size. Smaller is not offered.'),
          range('t-track', 'Heading letter spacing', 0, 20, 1),
          h('label', { class: 'ss-chk' }, [h('input', { type: 'checkbox', id: 'ss-t-upper' }), ' Capital letters in headings']),
          range('s-radius', 'Corner roundness', 0, 12, 1),
          h('fieldset', {}, [h('legend', { text: 'Row height and spacing' }), dens]),
          h('div', { class: 'ss-f' }, [h('label', { for: 'ss-s-shadow', text: 'Shadow' }), selShadow]),
        ]),
        h('div', { class: 'ss-pvcol' }, [h('p', { class: 'ss-pvh', id: 'ss-pv2-h', text: 'Preview' }), h('div', { class: 'ss-pv', id: 'ss-pv-t', 'aria-hidden': 'true', inert: true })]),
      ]),
      h('p', { class: 'ss-note', text: 'Not offered, on purpose: a page background picture or any link, a different product name, and border thickness (the editor has no such setting to change).' }),
    ]);

    ['shell', 'nav', 'widgets'].forEach((t) => panel(t, [
      h('h3', { text: TAB_NAMES[t] }),
      h('div', { class: 'ss-later-box' }, [h('b', { text: 'Later slice.' }), ' Nothing here works yet. It changes how every page is built, so it is made and tested on its own.']),
      h('p', { class: 'ss-lead', text: LATER[t][0] }),
      h('p', { class: 'ss-note', text: LATER[t][1] }),
    ]));

    doc.body.appendChild(dlg);
    [$('pv-c'), $('pv-t')].forEach(pvFill);
    wire();
  }

  // the preview: a small copy of the editor page; every token is set on it, so it shows the skin being edited and never the skin on the page behind
  function pvFill(el) {
    const b = (cls, t) => h('span', { class: 'd-btn ' + cls, text: t });
    el.appendChild(h('div', { class: 'ss-pv-bar' }, [h('b', { class: 'ss-pvh2', text: 'Tabr Tau' }), h('span', { class: 'ss-chip ok', text: 'Saved' })]));
    el.appendChild(h('div', { class: 'ss-pv-tabs' }, [h('span', { class: 'ss-on', text: 'Player' }), h('span', { text: 'Saved map' }), h('span', { text: 'Landsraad' })]));
    el.appendChild(h('div', { class: 'ss-pv-in' }, [
      h('div', { class: 'ss-pv-card' }, [h('h3', { class: 'ss-pvh2', text: 'Water and spice' }), h('p', { text: 'Water 83% of the capacity. Quiet text sits under the figures.' }),
        h('div', { class: 'ss-bar' }, [h('i')]),
        h('div', { class: 'ss-chips' }, [h('span', { class: 'ss-chip ok', text: 'OK' }), h('span', { class: 'ss-chip warn', text: 'Warning' }), h('span', { class: 'ss-chip bad', text: 'Error' }), h('span', { class: 'ss-chip info', text: 'Info' })])]),
      h('div', { class: 'ss-pv-row' }, [b('primary', 'Write'), b('', 'Discard'), h('span', { class: 'ss-fake', text: 'Filter items' })]),
    ]));
  }

  /* ---- rendering ---- */
  function renderPresets() {
    const ul = $('presets'); ul.textContent = '';
    [{ id: 'std', skin: T.standard(S.theme) }].concat(T.PRESETS.map((p) => ({ id: p.id, skin: clone(p.skin) }))).forEach((p) => {
      const on = S.applied.id === p.id;
      const btn = h('button', { type: 'button', class: 'd-btn' + (on ? '' : ' primary'), 'data-apply': p.id, 'aria-disabled': on ? 'true' : false }, [on ? 'Applied' : 'Apply', h('span', { class: 'sr', text: (on ? ': ' : ' ') + p.skin.name })]);
      ul.appendChild(h('li', {}, [h('article', { class: 'ss-pcard', 'data-applied': on ? 'true' : 'false', 'data-id': p.id }, [
        h('div', { class: 'ss-top' }, [h('div', {}, [h('h4', { text: p.skin.name }), h('small', { text: 'by ' + p.skin.author + ' · Shell: Top tabs · Density: ' + densityWord(p.skin) })]), swatches(p.skin)]),
        h('p', { text: p.skin.description }),
        h('div', { class: 'ss-pacts' }, [btn]),
      ])]));
    });
  }
  function updateCards() {
    $$('#ss-presets .ss-pcard').forEach((card) => {
      const id = card.getAttribute('data-id'); const on = S.applied.id === id; const b = card.querySelector('button');
      card.setAttribute('data-applied', on ? 'true' : 'false');
      b.className = 'd-btn' + (on ? '' : ' primary');
      if (on) b.setAttribute('aria-disabled', 'true'); else b.removeAttribute('aria-disabled');
      b.textContent = on ? 'Applied' : 'Apply';
      const rec = find(id);
      b.appendChild(h('span', { class: 'sr', text: (on ? ': ' : ' ') + (rec ? rec.skin.name : '') }));
    });
  }
  function renderSaved(focusSel) {
    const ul = $('saved'); ul.textContent = '';
    $('saved-count').textContent = '(' + S.saved.length + ' of ' + T.MAX_PROFILES + (S.saved.length >= T.MAX_PROFILES ? ', full' : '') + ')';
    $('saved-empty').hidden = S.saved.length > 0; ul.hidden = S.saved.length === 0;
    S.saved.forEach((p) => {
      const on = S.applied.id === p.id;
      const li = h('li', { 'data-applied': on ? 'true' : 'false', 'data-id': p.id }, [
        h('span', { class: 'ss-nm' }, [p.skin.name, h('small', { text: 'by ' + p.skin.author + ' · Density: ' + densityWord(p.skin) })]),
        swatches(p.skin),
        on ? h('span', { class: 'ss-tag', text: 'Applied' }) : false,
        h('button', { type: 'button', class: 'd-btn sm', 'data-load': p.id, 'aria-disabled': on ? 'true' : false }, [on ? 'Applied' : 'Apply', h('span', { class: 'sr', text: ' ' + p.skin.name })]),
        h('button', { type: 'button', class: 'd-btn sm quiet', 'data-del': p.id }, ['Delete', h('span', { class: 'sr', text: ' ' + p.skin.name })]),
      ]);
      if (S.confirmId === p.id) {
        li.appendChild(h('div', { class: 'ss-confirm', role: 'group', 'aria-label': 'Delete ' + p.skin.name + '?' }, [h('span', { text: 'Delete "' + p.skin.name + '"? This cannot be undone.' }),
          h('button', { type: 'button', class: 'd-btn sm', 'data-del-yes': p.id, text: 'Yes, delete' }), h('button', { type: 'button', class: 'd-btn sm quiet', 'data-del-no': p.id, text: 'Keep' })]));
      }
      ul.appendChild(li);
    });
    if (focusSel) { const t = dlg.querySelector(focusSel); if (t) t.focus(); }
  }
  function updateShowLine() {
    const a = S.applied.skin;
    let line = 'On the page: ' + a.name + (T.isStd(a) ? ' (the standard look).' : '.');
    if (a.colours.custom && a.colours.appearance !== S.theme) line += ' Its colours are for ' + themeWord(a.colours.appearance) + ' and do not show in ' + themeWord(S.theme) + '; the look’s own colours show. Type and shape still apply.';
    $('showline').textContent = line;
  }
  function syncMeta() { $('name').value = S.draft.name; $('author').value = S.draft.author; }
  function syncColours() {
    const c = S.draft.colours;
    $('c-custom').checked = c.custom;
    $$('input[name="ss-c-app"]').forEach((r) => { r.checked = r.value === c.appearance; r.disabled = !c.custom; });
    ['background', 'panel', 'accent', 'secondary'].forEach((k) => {
      const f = $('c-' + k + '-hex');
      if (doc.activeElement !== f) { f.value = c[k]; f.removeAttribute('aria-invalid'); $('c-' + k + '-err').textContent = ''; }
      $('c-' + k + '-pick').value = c[k]; f.disabled = !c.custom; $('c-' + k + '-pick').disabled = !c.custom;
    });
    OVR.forEach((x) => { const f = $('o-' + x[0]); if (doc.activeElement !== f) { f.value = c.overrides[x[0]] || ''; f.removeAttribute('aria-invalid'); $('o-' + x[0] + '-err').textContent = ''; } f.disabled = !c.custom; });
  }
  function syncType() {
    const t = S.draft.type; const s = S.draft.shape;
    const pct = Math.round(t.textScale * 100); const trk = Math.round(t.headingTracking * 100);
    $('t-body').value = t.bodyFont; $('t-head').value = t.headingFont;
    $('t-scale').value = pct; $('t-scale-o').textContent = pct + '%'; $('t-scale').setAttribute('aria-valuetext', pct + ' percent');
    $('t-track').value = trk; $('t-track-o').textContent = (trk / 100) + ' em'; $('t-track').setAttribute('aria-valuetext', (trk / 100) + ' em');
    $('t-upper').checked = t.headingUppercase;
    $('s-radius').value = s.radius; $('s-radius-o').textContent = s.radius + ' px'; $('s-radius').setAttribute('aria-valuetext', s.radius + ' pixels');
    $$('input[name="ss-s-den"]').forEach((r) => { r.checked = r.value === s.density; });
    $('s-shadow').value = s.shadow;
  }
  function updatePreview() { [$('pv-c'), $('pv-t')].forEach((p) => T.paint(p, S.draft, { theme: S.theme, always: true })); }
  function updateGate() {
    const sk = S.draft; const d = sk.colours.custom ? T.derive(sk) : null;
    gateState = d || { ok: true, checks: [], notes: [] };
    const sum = $('gate-sum'); const rows = $('gate-rows'); const notes = $('gate-notes');
    rows.textContent = ''; notes.textContent = '';
    OVR.forEach((x) => { const er = $('o-' + x[0] + '-err'); const f = $('o-' + x[0]); if (f.getAttribute('data-fail') === 'true') { f.removeAttribute('data-fail'); f.removeAttribute('aria-invalid'); er.textContent = ''; } });
    if (!d) { sum.className = 'ss-sum'; sum.textContent = 'Custom colours are off, so the look’s own colours show and nothing needs checking.'; return; }
    const bad = d.checks.filter((k) => !k.pass);
    sum.className = 'ss-sum ' + (bad.length ? 'ss-bad' : 'ss-good');
    sum.textContent = bad.length ? bad.length + ' of ' + d.checks.length + ' checks fail. Fix them to apply or save: ' + bad.map((k) => k.label).join('; ') + '.' : 'All ' + d.checks.length + ' checks pass.' + (d.notes.length ? ' ' + d.notes.length + (d.notes.length === 1 ? ' colour was' : ' colours were') + ' adjusted to get there.' : '');
    d.checks.forEach((k) => rows.appendChild(h('tr', {}, [h('td', { text: k.label }), h('td', { text: k.value === null ? '' : k.value + ':1' }), h('td', { text: k.need === null ? '' : k.need + ':1' }), h('td', { text: k.pass ? 'Pass' : 'Fail' })])));
    d.notes.forEach((n) => notes.appendChild(h('li', { text: n })));
    OVR.forEach((x) => {
      const f = $('o-' + x[0]); const er = $('o-' + x[0] + '-err'); const v = sk.colours.overrides[x[0]]; const chk = bad.find((k) => (k.ovr || k.id) === x[0]);
      if (v && chk) { f.setAttribute('aria-invalid', 'true'); f.setAttribute('data-fail', 'true'); er.textContent = 'This colour fails its check (' + chk.value + ':1, needs ' + chk.need + ':1). Pick another or clear the box for Auto.'; }
    });
  }
  // why Save is off for a reason other than the colour checks (shown in words under the buttons)
  function saveReason() {
    const name = S.draft.name.trim();
    if (!name) return 'Give the skin a name.';
    if (T.builtinName(name)) return '"' + name + '" is a built-in skin. Change it and type your own name to save your version.';
    const tid = saveTarget();
    if (S.saved.some((p) => p.id !== tid && T.nameKey(p.skin.name) === T.nameKey(name))) return 'Another saved profile is called "' + name + '". Pick another name, or open that profile and save over it.';
    if (!tid && S.saved.length >= T.MAX_PROFILES) return 'Your list is full (' + T.MAX_PROFILES + ' of ' + T.MAX_PROFILES + '). Delete a profile on the Skin presets tab, or open one of them and save over it.';
    return '';
  }
  const aria = (b) => b.getAttribute('aria-disabled') === 'true';
  // a name, author or other field the reader would refuse (the colour checks are shown on their own)
  const fieldProblem = () => { const r = T.validateValue(S.draft); const e = r.errors.find((x) => x.path !== 'colours'); return e ? e.msg : ''; };
  function updateButtons() {
    const dirty = isDirty(); const blocked = !gateState.ok; const fp = blocked ? '' : fieldProblem(); const sr = blocked ? '' : (saveReason() || fp); const ap = $('apply'); const sv = $('save');
    ap.setAttribute('aria-disabled', (!dirty || blocked || fp) ? 'true' : 'false');
    sv.setAttribute('aria-disabled', (blocked || sr) ? 'true' : 'false');
    const why = $('block');
    why.hidden = !blocked; $('block-t').textContent = blocked ? 'These colours fail the contrast checks, so this skin cannot be applied or saved yet.' : ''; $('goto').hidden = S.tab === 'colours';
    const sw = $('savewhy'); sw.hidden = !sr; sw.textContent = sr;
    const link = (b, id) => { if (id) b.setAttribute('aria-describedby', id); else b.removeAttribute('aria-describedby'); };
    link(ap, blocked ? 'ss-block' : fp ? 'ss-savewhy' : !dirty ? 'ss-applied' : ''); link(sv, blocked ? 'ss-block' : sr ? 'ss-savewhy' : '');
    $('applied').textContent = 'On the page: ' + S.applied.skin.name + (S.applied.id === null && !T.isStd(S.applied.skin) ? ' (not saved)' : '') + (dirty && !blocked ? '. You have changes that are not applied yet.' : dirty ? '.' : '. Nothing to apply.');
  }
  function refresh() { updatePreview(); updateGate(); updateButtons(); }
  // the saved profile a draft was opened from, as it was then ({ id, skin }): kept when the draft is applied without Save (which makes it an unsaved variant), so that Save can write it back to its profile, and so that a
  // change made to that profile in another window since is noticed before it is written over
  // origin is { id, fp }: the id of the saved profile and a fingerprint of it as it was then (see TauSkin.fingerprint); it also lives with the skin on the page, so that it survives closing the studio and a reload
  const isSavedId = (id) => typeof id === 'string' && id !== 'std' && T.PRESET_IDS.indexOf(id) < 0;
  const originOf = (id) => { const r = isSavedId(id) ? S.saved.find((x) => x.id === id) : null; return r ? { id, fp: T.fingerprint(r.skin) } : null; };
  // the saved profile a Save writes to: the draft's own id, or the one it was opened from; null means a new profile
  const saveTarget = () => { const id = S.draftId !== null ? S.draftId : (S.origin ? S.origin.id : null); return id !== null && S.saved.some((x) => x.id === id) ? id : null; };
  function loadDraft(skin, id) { S.origin = originOf(id); S.draft = clone(skin); S.draftId = id; syncMeta(); syncColours(); syncType(); refresh(); }
  function renderAll() { renderPresets(); renderSaved(); updateShowLine(); syncMeta(); syncColours(); syncType(); refresh(); }

  // a question inside the dialog before something throws changes away (focus goes to Keep editing; Escape means Keep editing)
  function ask(msg, goLabel, go, back) {
    pending = { go, back };
    $('ask').hidden = false; $('ask-msg').textContent = msg; $('ask-go').textContent = goLabel; $('ask-keep').focus();
  }
  function endAsk(refocus) {
    const b = pending && pending.back; pending = null; if ($('ask')) $('ask').hidden = true;
    if (refocus && b) { const el = dlg.querySelector(b); if (el) el.focus(); }
  }
  const guardDirty = (msg, label, fn, back) => { if (isDirty()) ask(msg, label, fn, back); else fn(); };

  /* ---- actions ---- */
  function takeActive() { S.applied = T.active(); }
  // read the saved list again from the browser; true when it differs from what this dialog showed (another window changed it). What is written is always built from this fresh list, never from a stale one
  function syncList() {
    if (listBlocked) return false;
    const fresh = T.loadProfiles();
    if (fresh.length === S.saved.length && fresh.every((r, i) => r.id === S.saved[i].id && same(r.skin, S.saved[i].skin))) return false;
    S.saved = fresh; loaded = true; stale = false;
    if (S.confirmId && !S.saved.some((x) => x.id === S.confirmId)) S.confirmId = null;
    renderSaved(); updateButtons();
    return true;
  }
  function applyDraft() {
    // a built-in skin that has been changed is no longer that skin: it is an unsaved variant, not "Applied" on the card
    // and so is a saved profile that has been changed and applied without Save: it is an unsaved variant, the saved profile stays as it was saved
    const base = S.draftId === 'std' ? { skin: T.standard(S.theme) } : (T.PRESETS.find((p) => p.id === S.draftId) || S.saved.find((p) => p.id === S.draftId));
    if (base && !same(S.draft, base.skin)) S.draftId = null;
    const r = T.setActive(S.draft, S.draftId, S.origin);
    if (!r.ok) { say('Not applied: ' + r.errors[0].msg); return false; }
    takeActive();
    if (!same(S.draft, S.applied.skin)) { S.draft = clone(S.applied.skin); syncMeta(); } // the reader writes a name in its normal form
    updateShowLine(); updateCards(); renderSaved(); updateButtons();
    return r;
  }
  function doApply(source) {
    // said of the draft that was applied (read after it is loaded), and only when the accent was moved where it fills a button or a switch: the usual lift of the accent as text is not news
    const movedText = () => { const m = S.draft.colours.custom ? T.derive(S.draft).moves : []; return m.length ? ' The accent was moved from ' + m[0].from + ' to ' + m[0].to + ' where it fills a button or a switch, for contrast; the Colours tab lists it.' : ''; };
    const kept = (r, extra) => (r.stored ? S.draft.name + ' is on the page.' + extra + movedText() : S.draft.name + ' is on the page for this page view only: this browser does not allow it to be kept.' + movedText());
    if (source) { loadDraft(source.skin, source.id); const r = applyDraft(); if (r) say(kept(r, ' To change it, use the Colours or Type and shapes tab, then Save profile under your own name.')); return; }
    if (aria($('apply'))) { say(!gateState.ok ? 'Fix the failed contrast checks first.' : fieldProblem() || 'There is nothing new to apply.'); return; }
    const r = applyDraft();
    if (r) say(kept(r, ''));
  }
  function doSave() {
    const nt = syncList() ? ' ' + LISTMSG : ''; // the list is read again first, so that nothing another window kept is lost
    if (!gateState.ok) { say('Not saved: the colours fail the contrast checks.' + nt); return; }
    const name = S.draft.name.trim();
    if (!name) { say('Not saved: give the skin a name first.' + nt); $('name').focus(); return; }
    const why = saveReason();
    if (why) { say('Not saved: ' + why + nt); $('name').focus(); return; }
    const read = T.validateValue(Object.assign(clone(S.draft), { name }));
    if (!read.ok) { say('Not saved: ' + read.errors[0].msg + nt); return; }
    const skin = read.skin;
    const tid = saveTarget();
    const cur = tid ? S.saved.find((p) => p.id === tid) : null;
    if (cur && S.origin && S.origin.id === tid && T.fingerprint(cur.skin) !== S.origin.fp) { // another window changed this profile since it was opened here: do not write over that
      say('Not saved: "' + cur.skin.name + '" was changed in another window after you opened it here, and saving would write over that change. Use Duplicate to keep your version under a new name, or open the profile again.' + nt);
      return;
    }
    const gone = !tid && S.origin !== null ? ' The profile you opened was deleted in another window, so this is saved as a new profile.' : '';
    const own = tid ? S.saved.findIndex((p) => p.id === tid) : -1;
    const next = S.saved.slice();
    let id = tid;
    if (own >= 0) next[own] = { id, skin }; else { id = T.nextId(next); next.push({ id, skin }); }
    const r = T.saveProfiles(next);
    if (!r.ok && !r.blocked) { say('Not saved: ' + r.error + nt); return; }
    listBlocked = !!r.blocked;
    S.saved = next; S.draftId = id; S.draft = clone(skin); S.origin = { id, fp: T.fingerprint(skin) };
    if (S.applied.id === id || (S.applied.id === null && same(skin, S.applied.skin))) T.setActive(skin, id); // the skin on the page becomes this profile
    takeActive(); renderSaved(); updateShowLine(); updateCards(); syncMeta(); updateButtons();
    say((r.blocked ? 'Saved "' + skin.name + '" for this page view only: this browser does not allow profiles to be kept. Use Export JSON to keep a copy.' : own >= 0 ? 'Saved "' + skin.name + '"' + (cur && cur.skin.name !== skin.name ? ', replacing "' + cur.skin.name + '"' : '') + '.' : 'Saved "' + skin.name + '" as a new profile. It is listed on the Skin presets tab.') + gone + nt);
  }
  // "X (copy)" within the length of a name, cut by whole characters (a pair of code units is one character) and never the same as X
  const cut = (n, room) => { let out = ''; for (const ch of n) { if ((out + ch).length > room) break; out += ch; } return out; };
  const copyName = (n) => {
    const a = cut(n, MAX_NAME - ' (copy)'.length) + ' (copy)';
    return a !== n ? a : cut(n, MAX_NAME - ' (copy 2)'.length) + ' (copy 2)';
  };
  function doDuplicate() {
    const nt = syncList() ? ' ' + LISTMSG : '';
    S.draft = clone(S.draft); S.draft.name = copyName(S.draft.name); S.draftId = null; S.origin = null; syncMeta(); refresh();
    say('Duplicated as a new draft. Name it, then Save profile.' + nt); $('name').focus(); $('name').select();
  }
  function doReset() {
    T.reset(); takeActive(); loadDraft(S.applied.skin, 'std'); updateShowLine(); updateCards(); renderSaved(); say('The standard look is back. Your saved profiles are kept.');
  }
  function doResetAsk() {
    if (isDirty()) ask('You have changes that are not applied or saved. Resetting throws them away.', 'Reset anyway', doReset, '#ss-reset');
    else if (S.applied.id === null && !T.isStd(S.applied.skin)) ask('The skin on the page is not saved as a profile. Resetting removes it.', 'Reset anyway', doReset, '#ss-reset');
    else doReset();
  }
  function deleteProfile(id) {
    const nt = syncList() ? ' ' + LISTMSG : '';
    const i = S.saved.findIndex((p) => p.id === id);
    if (i < 0) { S.confirmId = null; renderSaved(); say('That profile is not in the list any more.' + nt); return; }
    const nm = S.saved[i].skin.name;
    const next = S.saved.slice(); next.splice(i, 1);
    listBlocked = !!T.saveProfiles(next).blocked; S.saved = next; S.confirmId = null;
    if (S.draftId === id) S.draftId = null;
    if (S.origin && S.origin.id === id) S.origin = null;
    if (S.applied.id === id) { T.detach(); takeActive(); }
    renderSaved(); $('saved-h').focus(); updateButtons(); updateCards(); say('Deleted "' + nm + '". The skin on the page stays until you change it.' + nt);
  }

  /* ---- Export JSON and Import JSON ---- */
  function openJson(mode, opener) {
    S.json = mode; S.jsonOpener = opener;
    $('jx').hidden = false; $('export').setAttribute('aria-expanded', mode === 'export' ? 'true' : 'false'); $('import').setAttribute('aria-expanded', mode === 'import' ? 'true' : 'false');
    $('jx-out').textContent = '';
    $('jx-h').textContent = mode === 'export' ? 'Export JSON' : 'Import JSON';
    $('jx-run').hidden = mode === 'export'; $('jx-copy').hidden = mode !== 'export';
    $('jx-help').textContent = mode === 'export'
      ? 'This is the skin file. Copy it into a file named like my-skin.skin.json to keep it or share it. Profiles are kept in this browser only, so this is also how you keep a copy.'
      : 'Paste a skin file here. It is checked first: known keys only, values in range, readable colours, up to ' + (T.MAX_BYTES / 1024) + ' KB. A good file is read as a draft; nothing is applied or saved until you say so.';
    $('jx-text').value = mode === 'export' ? T.exportText(S.draft) : '';
    $('jx-text').removeAttribute('aria-invalid');
    if (mode === 'export' && !gateState.ok) $('jx-out').appendChild(h('div', { class: 'ss-errs' }, [h('b', { text: 'Check before you share this.' }), ' These colours fail the contrast checks, so this file would be refused when it is imported. Fix the checks on the Colours tab first.']));
    $('jx-text').readOnly = mode === 'export';
    $('jx-text').focus();
  }
  function closeJson() {
    $('jx').hidden = true; const o = S.jsonOpener; S.json = null;
    $('export').setAttribute('aria-expanded', 'false'); $('import').setAttribute('aria-expanded', 'false');
    if (o) o.focus();
  }
  function runImport() {
    const out = $('jx-out'); out.textContent = ''; $('jx-text').removeAttribute('aria-invalid');
    const r = T.validate($('jx-text').value);
    if (!r.ok) {
      $('jx-text').setAttribute('aria-invalid', 'true'); $('jx-text').setAttribute('aria-describedby', 'ss-jx-help ss-jx-out');
      const total = r.errors.length + r.more; const shown = r.errors.slice(0, 8);
      const box = h('div', { class: 'ss-errs' }, [h('b', { text: 'Not imported. ' + total + (total === 1 ? ' problem' : ' problems') + ' found:' })]);
      const ul = h('ul'); shown.forEach((e) => ul.appendChild(h('li', {}, [h('code', { text: e.path }), ' ' + e.msg])));
      if (total > shown.length) ul.appendChild(h('li', { text: 'and ' + (total - shown.length) + ' more.' }));
      box.appendChild(ul); out.appendChild(box); return;
    }
    S.draft = r.skin; S.draftId = null; S.origin = null; syncMeta(); syncColours(); syncType(); refresh();
    out.appendChild(h('div', { class: 'ss-okmsg' }, [h('span', { text: '"' + r.skin.name + '" was read without problems and is a draft now. Nothing is applied or saved yet: look at it in the preview, then Apply to the page or Save profile.' }), ' ', h('button', { type: 'button', class: 'd-btn sm', id: 'ss-jx-see', text: 'See it in the preview' })]));
  }

  /* ---- tabs ---- */
  function showTab(name, focus) {
    S.tab = name;
    TABS.forEach((t) => { const tab = $('tab-' + t); const on = t === name; tab.setAttribute('aria-selected', on ? 'true' : 'false'); tab.tabIndex = on ? 0 : -1; $('pan-' + t).hidden = !on; });
    if (focus) $('tab-' + name).focus();
    $('body').scrollTop = 0;
    if (dlg.scrollTop > 0) { const pan = $('pan-' + name); if (pan.scrollIntoView) pan.scrollIntoView({ block: 'start' }); } // phone: the whole sheet scrolls
    updateButtons();
  }

  /* ---- events ---- */
  function wire() {
    dlg.addEventListener('click', (e) => {
      const t = e.target && e.target.closest ? e.target.closest('button') : null; if (!t) return;
      if (t.dataset.apply || t.dataset.load) {
        if (aria(t)) return;
        const id = t.dataset.apply || t.dataset.load; const src = find(id); if (!src) return;
        const sel = (t.dataset.apply ? '[data-apply="' : '[data-load="') + id + '"]';
        const go = () => { doApply(src); const nb = dlg.querySelector(sel); if (nb) nb.focus(); };
        if (same(src.skin, S.draft)) go(); // the draft is this very skin (a profile just saved): nothing is thrown away
        else guardDirty('You have changes that are not applied. Applying "' + src.skin.name + '" throws them away.', 'Apply ' + src.skin.name + ' anyway', go, sel);
        return;
      }
      if (t.dataset.del) { S.confirmId = t.dataset.del; renderSaved('[data-del-no="' + t.dataset.del + '"]'); return; }
      if (t.dataset.delNo) { S.confirmId = null; renderSaved('[data-del="' + t.dataset.delNo + '"]'); return; }
      if (t.dataset.delYes) { deleteProfile(t.dataset.delYes); return; }
      switch (t.id) {
        case 'ss-apply': doApply(); break;
        case 'ss-save': doSave(); break;
        case 'ss-dup': doDuplicate(); break;
        case 'ss-export': if (S.json === 'export') closeJson(); else openJson('export', t); break;
        case 'ss-import': if (S.json === 'import') closeJson(); else openJson('import', t); break;
        case 'ss-reset': doResetAsk(); break;
        case 'ss-ask-go': { const g = pending && pending.go; endAsk(false); if (g) g(); break; }
        case 'ss-ask-keep': endAsk(true); break;
        case 'ss-goto': case 'ss-jx-see': showTab('colours', true); break;
        case 'ss-jx-run': runImport(); break;
        case 'ss-jx-close': closeJson(); break;
        case 'ss-jx-copy': {
          const ta = $('jx-text'); ta.select(); let ok = false;
          try { ok = !!(root.navigator && root.navigator.clipboard && root.navigator.clipboard.writeText); if (ok) root.navigator.clipboard.writeText(ta.value).catch(() => {}); } catch (er) { ok = false; }
          say(ok ? 'Copied.' : 'Select the text and copy it (Ctrl+C).'); break;
        }
        case 'ss-close': requestClose(); break;
        default: if (t.getAttribute('role') === 'tab') showTab(t.id.slice(7), false);
      }
    });
    $('tabs').addEventListener('keydown', (e) => {
      const i = TABS.indexOf(S.tab); let n = -1;
      if (e.key === 'ArrowRight') n = (i + 1) % TABS.length; else if (e.key === 'ArrowLeft') n = (i + TABS.length - 1) % TABS.length; else if (e.key === 'Home') n = 0; else if (e.key === 'End') n = TABS.length - 1;
      if (n >= 0) { e.preventDefault(); showTab(TABS[n], true); }
    });
    $('name').addEventListener('input', (e) => { S.draft.name = e.target.value.slice(0, MAX_NAME); updateButtons(); });
    $('author').addEventListener('input', (e) => { S.draft.author = e.target.value.slice(0, MAX_NAME); updateButtons(); });
    $('c-custom').addEventListener('change', (e) => { S.draft.colours.custom = e.target.checked; syncColours(); refresh(); });
    $$('input[name="ss-c-app"]').forEach((r) => r.addEventListener('change', () => { if (r.checked) { S.draft.colours.appearance = r.value; refresh(); } }));
    ['background', 'panel', 'accent', 'secondary'].forEach((k) => {
      const f = $('c-' + k + '-hex'); const p = $('c-' + k + '-pick'); const er = $('c-' + k + '-err');
      f.addEventListener('input', () => {
        const v = hexIn(f.value);
        if (v) { f.removeAttribute('aria-invalid'); er.textContent = ''; S.draft.colours[k] = v; p.value = v; refresh(); } else { f.setAttribute('aria-invalid', 'true'); er.textContent = 'Not a colour yet: use six hex digits, like #c68b4a. The last good colour is still in use.'; }
      });
      f.addEventListener('blur', () => { if (hexIn(f.value)) f.value = S.draft.colours[k]; });
      p.addEventListener('input', () => { const v = hexIn(p.value); if (!v) return; S.draft.colours[k] = v; f.value = v; f.removeAttribute('aria-invalid'); er.textContent = ''; refresh(); });
    });
    OVR.forEach((x) => {
      const f = $('o-' + x[0]); const er = $('o-' + x[0] + '-err');
      f.addEventListener('input', () => {
        const raw = f.value.trim();
        if (!raw) { delete S.draft.colours.overrides[x[0]]; f.removeAttribute('aria-invalid'); er.textContent = ''; refresh(); return; }
        const v = hexIn(raw);
        if (v) { S.draft.colours.overrides[x[0]] = v; f.removeAttribute('aria-invalid'); er.textContent = ''; refresh(); } else { f.setAttribute('aria-invalid', 'true'); er.textContent = 'Not a colour: use six hex digits, like #c68b4a, or clear the box for Auto.'; }
      });
    });
    $('t-body').addEventListener('change', (e) => { S.draft.type.bodyFont = e.target.value; refresh(); });
    $('t-head').addEventListener('change', (e) => { S.draft.type.headingFont = e.target.value; refresh(); });
    $('t-scale').addEventListener('input', (e) => { S.draft.type.textScale = Number(e.target.value) / 100; syncType(); refresh(); });
    $('t-track').addEventListener('input', (e) => { S.draft.type.headingTracking = Number(e.target.value) / 100; syncType(); refresh(); });
    $('t-upper').addEventListener('change', (e) => { S.draft.type.headingUppercase = e.target.checked; refresh(); });
    $('s-radius').addEventListener('input', (e) => { S.draft.shape.radius = Number(e.target.value); syncType(); refresh(); });
    $$('input[name="ss-s-den"]').forEach((r) => r.addEventListener('change', () => { if (r.checked) { S.draft.shape.density = r.value; refresh(); } }));
    $('s-shadow').addEventListener('change', (e) => { S.draft.shape.shadow = e.target.value; refresh(); });
    $('jx').addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeJson(); } });
    // Escape, one layer at a time: the open question, then the JSON box, then the dialog (which asks first when there are changes)
    dlg.addEventListener('close', () => { endAsk(false); if (S.opener && S.opener.focus) S.opener.focus(); });
    dlg.addEventListener('cancel', (e) => { escape(e); });
    dlg.addEventListener('keydown', (e) => { if (e.key === 'Escape' && typeof dlg.showModal !== 'function' && !escape(e)) closeStudio(); });
    dlg.addEventListener('mousedown', (e) => { dlg.__down = e.target === dlg; });
    dlg.addEventListener('click', (e) => { if (e.target === dlg && dlg.__down) requestClose(); });
    // another window changed the saved profiles: the list is read again at once when the studio is open (and before every write), else the next time it opens
    root.addEventListener('storage', (e) => {
      if (e.key !== null && e.key !== T.KEYS.list) return;
      stale = true;
      if (dlg && (dlg.open || dlg.hasAttribute('open')) && syncList()) { updateCards(); say(LISTMSG); }
    });
    // the theme changed: the standard card, the swatches and the line that says whether the skin's colours show follow it
    doc.addEventListener('taulook', onLook);
    doc.addEventListener('tauskin', () => { if (dlg.open) { takeActive(); updateShowLine(); updateCards(); renderSaved(); updateButtons(); } });
  }
  function onLook() {
    if (!built) return;
    const before = S.theme;
    S.theme = T.theme();
    // the standard look follows the theme; a draft that was changed from it is the user's work and stays (the state line then says it has changes)
    const plain = S.draftId === 'std' && same(S.draft, T.standard(before));
    if (S.applied && S.applied.id === 'std') S.applied = { id: 'std', skin: T.standard(S.theme), from: null };
    if (plain) { S.draft = T.standard(S.theme); syncMeta(); syncColours(); } // the standard look of the new theme, whatever is on the page now
    renderPresets(); renderSaved(); updateShowLine(); updatePreview(); updateGate(); updateButtons();
  }
  function escape(e) {
    if (pending) { e.preventDefault(); endAsk(true); return true; }
    if (S.confirmId) { e.preventDefault(); const id = S.confirmId; S.confirmId = null; renderSaved('[data-del="' + id + '"]'); return true; } // the delete question closes alone
    if (S.json) { e.preventDefault(); closeJson(); return true; }
    if (isDirty()) { e.preventDefault(); requestClose(); return true; }
    return false;
  }
  const closeNow = () => { if (typeof dlg.close === 'function') dlg.close(); else closeStudio(); };
  function closeStudio() { dlg.removeAttribute('open'); if (S.opener && S.opener.focus) S.opener.focus(); }
  // closing with changes that are not applied asks first; Discard puts the draft back to what is on the page
  function requestClose() {
    guardDirty('You have changes that are not applied or saved. Closing the studio throws them away.', 'Discard and close', () => { loadDraft(S.applied.skin, S.applied.id); closeNow(); }, '#ss-close');
  }

  function open(from) {
    build();
    S.opener = from || null;
    S.theme = T.theme();
    if (!dlg.open) {
      if (!loaded || stale) { S.saved = T.loadProfiles(); loaded = true; stale = false; }
      takeActive();
      S.draft = clone(S.applied.skin); S.draftId = S.applied.id; S.origin = isSavedId(S.applied.id) ? { id: S.applied.id, fp: T.fingerprint(S.applied.skin) } : S.applied.from; S.confirmId = null; S.json = null;
      $('jx').hidden = true; $('export').setAttribute('aria-expanded', 'false'); $('import').setAttribute('aria-expanded', 'false'); $('ask').hidden = true; pending = null; $('msg').textContent = '';
      renderAll();
    }
    if (typeof dlg.showModal === 'function') { if (!dlg.open) dlg.showModal(); } else dlg.setAttribute('open', '');
    showTab(S.tab, false);
    $('name').focus();
  }

  root.TauSkinStudio = Object.freeze({ open, isOpen: () => !!dlg && dlg.hasAttribute('open') });
})(window);
