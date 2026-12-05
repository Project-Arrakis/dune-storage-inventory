// Saved map tab (the key stays "livemap"): the save's own view of a map (Hagga Basin, Deep Desert): the character, your vehicles, your base, its storage
// containers and the game's own map markers. It shows the save as of its last write, not the running game. The picture and the
// world-to-picture conversion are the Dune Docker console's (see the notices); everything text comes from the save and is
// escaped by the html template or set as text.

(function () {
  // Self-contained: html and setHTML come from window.TabrHTML (app.js's own constants are not shared between scripts), and only
  // liveMapView is published. api(), tbl() and render() are app.js functions, looked up when the tab is opened.
  const { html, setHTML } = window.TabrHTML;
  const $ = (s) => document.querySelector(s);

  // One colour per group; the same palette is in app.css (lm-c-*) for the legend swatches, because inline styles are blocked.
  const LM_GROUPS = [
    { id: 'character', label: 'Character', color: '#ffd24a' },
    { id: 'vehicles', label: 'Your vehicles', color: '#4ec9ff' },
    { id: 'bases', label: 'Your base', color: '#ff7a45' },
    { id: 'storage', label: 'Storage containers', color: '#d6a45a' },
    { id: 'spice', label: 'Spice fields', color: '#e8871e' },
    { id: 'flour', label: 'Flour sand', color: '#e8d9a8' },
    { id: 'ore', label: 'Ore and minerals', color: '#c58bff' },
    { id: 'salvage', label: 'Salvage', color: '#9aa4b2' },
    { id: 'flora', label: 'Plants', color: '#6fd36f' },
    { id: 'enemy', label: 'Enemy camps', color: '#ff4d4d' },
    { id: 'places', label: 'Places', color: '#f5e6a8' },
    { id: 'npcs', label: 'Trainers and House representatives', color: '#ffb3de' },
    { id: 'hazard', label: 'Hazards', color: '#ff9f1a' },
    { id: 'helper', label: 'Helper points (hidden by the game)', color: '#4a5560' },
    { id: 'other', label: 'Other', color: '#7f8c8d' },
  ];
  const LM_COLOR = Object.fromEntries(LM_GROUPS.map((g) => [g.id, g.color]));

  // Marker pictures: the console's, by marker subtype (lower case). A type with no picture keeps its coloured dot. The files are
  // the ones in maps/icons (see the notices); the names below are fixed here, never taken from the save.
  const LM_ICONS = {
    assaultornithopter: 'assaultornivehicle.webp',
    atreidesfortress: 'atreidesfortress.webp',
    azuriteore: 'azuriteore.webp',
    azuritepickup: 'azuriteore.webp',
    basaltore: 'basaltore.webp',
    basaltpickup: 'basaltore.webp',
    bauxiteore: 'bauxiteore.webp',
    bauxitepickup: 'bauxiteore.webp',
    brittlebush: 'plantfiber.webp',
    buggy: 'buggyvehicle.webp',
    cave: 'cave.webp',
    containervehicle: 'cargocontainervehicle.webp',
    controlpointhousetseida: 'controlpointhousetseida.webp',
    dolomitepickup: 'dolomiterock.webp',
    dolomiterock: 'dolomiterock.webp',
    ecolab: 'ecolab.webp',
    enemycamp: 'enemycamp.webp',
    enemylaboroutpost: 'enemylaboroutpost.webp',
    enemyoutpost: 'enemyoutpost.webp',
    erythriteore: 'erythriteore.webp',
    erythritepickup: 'erythriteore.webp',
    explorationpointofinterest: 'explorationpointofinterest.webp',
    fuelcellpart: 'fuelcellwreckage.webp',
    fuelcellwreckage: 'fuelcellwreckage.webp',
    harkonnenfortress: 'harkonnenfortress.webp',
    hazard_radiation: 'hazard_radiation.webp',
    homebase: 'homebase.webp',
    houserepresentativeargosaz: 'houserepresentativeargosaz.webp',
    houserepresentativedyvetz: 'houserepresentativedyvetz.webp',
    houserepresentativeecaz: 'houserepresentativeecaz.webp',
    houserepresentativehagal: 'houserepresentativehagal.webp',
    houserepresentativehurata: 'houserepresentativehurata.webp',
    houserepresentativeimota: 'houserepresentativeimota.webp',
    houserepresentativekenola: 'houserepresentativekenola.webp',
    houserepresentativelindaren: 'houserepresentativelindaren.webp',
    houserepresentativemaros: 'houserepresentativemaros.webp',
    houserepresentativemikarrol: 'houserepresentativemikarrol.webp',
    houserepresentativemoritani: 'houserepresentativemoritani.webp',
    houserepresentativenovebruns: 'houserepresentativenovebruns.webp',
    houserepresentativerichese: 'houserepresentativerichese.webp',
    houserepresentativesor: 'houserepresentativesor.webp',
    houserepresentativetaligari: 'houserepresentativetaligari.webp',
    houserepresentativethorvald: 'houserepresentativethorvald.webp',
    houserepresentativevernius: 'houserepresentativevernius.webp',
    houserepresentativewayku: 'houserepresentativewayku.webp',
    houserepresentativewydras: 'houserepresentativewydras.webp',
    jasmiumore: 'jasmiumore.webp',
    jasmiumpickup: 'jasmiumore.webp',
    lightornithopter: 'ornithoptervehicle.webp',
    magnetiteore: 'magnetiteore.webp',
    magnetitepickup: 'magnetiteore.webp',
    mediumornithopter: 'ornithoptervehicle.webp',
    ornithopter: 'ornithoptervehicle.webp',
    primrosefield: 'PrimroseField.png',
    rhyoliteore: 'rhyoliteore.webp',
    rhyolitepickup: 'rhyoliteore.webp',
    saguaroseed: 'resourcesaguarorawr.webp',
    sandbike: 'sandbikevehicle.webp',
    sandcrawler: 'sandcrawlervehicle.webp',
    scrapmetalpart: 'scrapmetalwreckage.webp',
    scrapmetalwreckage: 'scrapmetalwreckage.webp',
    shipwreck: 'shipwreck.webp',
    sietch: 'sietch.webp',
    stravidiumore: 'stravidiumore.webp',
    stravidiumpickup: 'stravidiumore.webp',
    taxiservice: 'taxiservice.webp',
    titaniumore: 'titaniumore.webp',
    titaniumpickup: 'titaniumore.webp',
    tradingpost: 'tradingpost.webp',
    trainerbenegesserit: 'trainerbenegesserit.webp',
    trainermentat: 'trainermentat.webp',
    trainerplanetologist: 'trainerplanetologist.webp',
    trainerswordmaster: 'trainerswordmaster.webp',
    trainertrooper: 'trainertrooper.webp',
    transportornithopter: 'ornithoptervehicle.webp',
    treadwheel: 'treadwheelvehicle.webp',
    // the Arrakeen and Harko Village maps (#1314): one picture per marker type of the game's own marker table
    landsraadvendor: 'landsraadvendor.webp',
    barkeepvendor: 'barkeepvendor.webp',
    weaponsvendor: 'weaponsvendor.webp',
    vehiclevendor: 'vehiclevendor.webp',
    survivalvendor: 'survivalvendor.webp',
    structurevendor: 'structurevendor.webp',
    spicevendor: 'spicevendor.webp',
    resourcevendor: 'resourcevendor.webp',
    bank: 'bank.webp',
    arrakeenrecustomization: 'arrakeenrecustomization.webp',
    harkorecustomization: 'arrakeenrecustomization.webp',
    imperialconsulate: 'imperialconsulate.webp',
    choamexchange: 'choamexchange.webp',
    hannivars: 'hannivars.webp',
    thewarrens: 'thewarrens.webp',
    salusanbull: 'salusanbull.webp',
    duncansdojo: 'duncansdojo.webp',
    centralplaza: 'centralplaza.webp',
    residencycourtyard: 'residencycourtyard.webp',
    discoverable: 'discoverable.webp',
    thebaronseye: 'thebaronseye.webp',
    spirekeep: 'spirekeep.webp',
    newcourtway: 'newcourtway.webp',
    neocarthagoutskirts: 'neocarthagoutskirts.webp',
    beastsbend: 'beastsbend.webp',
    levelexit: 'levelexit.webp',
    atreidesvendor: 'atreidesvendor.webp',
    harkonnenvendor: 'harkonnenvendor.webp',
    houserepresentativewallach: 'houserepresentativewallach.webp',
    houserepresentativevarota: 'houserepresentativevarota.webp',
    houserepresentativemutelli: 'houserepresentativemutelli.webp',
    houserepresentativespinette: 'houserepresentativespinette.webp',
    houserepresentativealexin: 'houserepresentativealexin.webp',
  };
  const LM_GROUP_ICON = { character: 'Characters.webp', bases: 'Base.webp', storage: 'storage.png', spice: 'spicefieldlarge.webp', flour: 'floursand.webp' };
  const LM_ICON_SIZE = { character: 36, bases: 36, vehicles: 32, storage: 20, flour: 24 };
  const LM_SPICE_SIZE = { Large: 48, Medium: 34, Small: 24 }; // spice by the size of the field, as the console sizes them // screen pixels, as the console sizes them; other markers 22
  // A picture by marker type. The type comes from the save, so it is looked up as an own key only ("__proto__" or "constructor" must
  // not find anything).
  function lmIconByType(type) {
    const k = String(type || '').toLowerCase();
    return Object.hasOwn(LM_ICONS, k) ? LM_ICONS[k] : '';
  }
  const lmImgs = new Map();
  function lmImage(file) {
    let i = lmImgs.get(file);
    if (!i) { i = new Image(); i.onload = lmDraw; i.src = '/maps/icons/' + file; lmImgs.set(file, i); }
    return i.complete && i.naturalWidth ? i : null;
  }
  // Which picture a point gets, or '' for none. A vehicle's picture follows the kind key the server sends (never a blueprint name); a kind it does not know gets the Sandbike.
  function lmIconFile(p) {
    if (LM_GROUP_ICON[p.g]) return LM_GROUP_ICON[p.g];
    if (p.g === 'vehicles') {
      return lmIconByType(p.kind) || LM_ICONS.sandbike;
    }
    return lmIconByType(p.type);
  }

  // Helper points the game itself does not draw on its map (NoIcon, SurveyPoint, #1313) are off until the person turns their layer on; their rows and counts stay in the table.
  const lm = { map: 'HaggaBasin', data: null, points: [], hidden: new Set(['helper']), showUndiscovered: true, scale: 1, ox: 0, oy: 0, img: null, hover: null,
    w: 900, h: 560, dpr: 1, fitScale: 1, view: null, follow: true }; // w and h: the canvas in screen pixels; dpr: device pixels per screen pixel; view: where the person looked (kept across redraws)

  // A marker type as words: "HouseRepresentativeArgosaz" is "House Representative Argosaz", "Hazard_Radiation" is "Hazard Radiation". The raw id stays in the tooltip.
  // A few types are named by what they are, not by splitting the id (#1307, #1313); the raw id stays in the tooltip.
  const LM_TYPE_NAMES = {
    NoIcon: 'Unmarked point (helper)',
    SaguaroSeed: 'Agave Seed',
    BrittleBush: 'Brittle Bush (Plant Fiber)',
    HomeBase: 'Base totem (any player)',
    SurveyPoint: 'Survey Point (hidden by the game)',
  };
  function lmTypeName(t) {
    const raw = String(t == null ? '' : t);
    if (Object.hasOwn(LM_TYPE_NAMES, raw)) return LM_TYPE_NAMES[raw];
    const s = raw.replace(/_+/g, ' ').replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2').replace(/\s+/g, ' ').trim();
    if (Object.hasOwn(LM_HUB_NAMES, raw)) return LM_HUB_NAMES[raw];
    return s || raw;
  }
  // The names the game gives the hub's marker types where they are not the id split into words (#1314; the table is DT_Base_FullscreenMapMarkers); the raw id stays in the tooltip.
  const LM_HUB_NAMES = {
    ArrakeenRecustomization: "Shaffat's Clinic",
    BarkeepVendor: 'Barkeep',
    Bank: 'Guild Bank',
    BeastsBend: "Beast's Bend",
    DuncansDojo: "Duncan's Dojo",
    Hannivars: "Hannivar's",
    HarkoRecustomization: "Phrakk's Clinic",
    LevelExit: 'Exit',
    NeoCarthagOutskirts: 'Neo-Carthag Outskirts',
    ResidencyCourtyard: 'Residency Approach',
    ResourceVendor: 'Scrap Trader',
    SalusanBull: 'The Salusan Bull',
    SpiceVendor: 'Spice Merchant',
    StructureVendor: 'Base Vendor',
    SurvivalVendor: 'Water Seller',
    TheBaronsEye: "The Baron's Eye",
    WeaponsVendor: 'Weapons Merchant',
  };

  // Marker type (as the game names it) to a group.
  function lmGroupOf(type) {
    const t = String(type || '');
    if (/^(Hazard_)/.test(t)) return 'hazard';
    if (/^(Enemy)/.test(t)) return 'enemy';
    if (/^(HouseRepresentative|Trainer)/.test(t)) return 'npcs';
    if (/(Ore|Pickup|Rock)$/.test(t) && !/^(ScrapMetal|FuelCell)/.test(t)) return 'ore';
    if (/^(ScrapMetal|FuelCell|Shipwreck)/.test(t)) return 'salvage';
    if (/^(PrimroseField|BrittleBush|SaguaroSeed)/.test(t)) return 'flora';
    if (/^(NoIcon|SurveyPoint)$/.test(t)) return 'helper';
    if (/^(Cave|Ecolab|Sietch|TradingPost|HomeBase|AtreidesFortress|HarkonnenFortress|ControlPoint|ExplorationPointOfInterest)/.test(t)) return 'places';
    return 'other';
  }

  function lmBuildPoints(d) {
    const pts = [];
    const add = (g, x, y, label, extra) => {
      const px = Number(x), py = Number(y);
      if (Number.isFinite(px) && Number.isFinite(py)) pts.push({ g, x: px, y: py, label: String(label ?? ''), d: 3, ...extra });
    };
    if (d.character) add('character', d.character.x, d.character.y, d.character.name || 'Character');
    for (const v of d.vehicles || []) add('vehicles', v.x, v.y, v.name, { kind: String(v.kind ?? '') });
    for (const b of d.bases || []) add('bases', b.x, b.y, 'Your base');
    for (const s of d.storage || []) add('storage', s.x, s.y, s.name);
    // Spice and flour sand fields: their positions are decoded from their ids (see the tooltip of their layer buttons).
    for (const f of d.resourceFields || []) {
      const left = Number(f.left).toLocaleString();
      add(f.kind === 'spice' ? 'spice' : 'flour', f.x, f.y, f.kind === 'spice' ? `Spice field, ${String(f.size)} (${left} left)` : `Flour sand (${left} left)`, { size: String(f.size || '') });
    }
    for (const m of d.markers || []) add(lmGroupOf(m.t), m.x, m.y, lmTypeName(m.t), { d: Number(m.d) || 0, type: String(m.t ?? '') });
    return pts;
  }

  // World to picture pixels (the console's liveMapGeometry): linear, no flip.
  function lmToPixel(cfg, x, y) {
    return { px: ((x - cfg.minX) / (cfg.maxX - cfg.minX)) * cfg.width, py: ((y - cfg.minY) / (cfg.maxY - cfg.minY)) * cfg.height };
  }
  function lmVisible(p) { return !lm.hidden.has(p.g) && (lm.showUndiscovered || p.d > 0); }

  const LM_SAND_NOTE = 'Spice and flour sand fields are placed by decoding their ids, because the save keeps no coordinates for them; the positions have not been checked against the game for this map.';
  const LM_HINT = 'Hover a marker for details. Drag to move, scroll or press + and - to zoom, 0 to fit.';
  function lmCanvas() { return document.querySelector('#lmc'); }
  // The bitmap follows the size the canvas has on screen and the screen's pixel ratio, so it is sharp on a dense screen and not stretched when the window changes.
  function lmSize(c) {
    const b = c.getBoundingClientRect();
    lm.w = Math.max(300, Math.round(b.width || (c.parentElement && c.parentElement.clientWidth) || 900));
    lm.h = Math.max(200, Math.round(b.height || 560));
    lm.dpr = Math.max(1, Math.min(3, window.devicePixelRatio || 1));
    c.width = Math.round(lm.w * lm.dpr);
    c.height = Math.round(lm.h * lm.dpr);
  }
  function lmFit() {
    const cfg = lm.data.config;
    lm.scale = Math.min(lm.w / cfg.width, lm.h / cfg.height);
    lm.fitScale = lm.scale;
    lm.ox = (lm.w - cfg.width * lm.scale) / 2;
    lm.oy = (lm.h - cfg.height * lm.scale) / 2;
  }
  // The view is kept as a zoom relative to the whole map and the map point at the middle of the canvas, so it survives a redraw of the page and a resize.
  function lmRemember() { lm.view = { z: lm.scale / lm.fitScale, cx: (lm.w / 2 - lm.ox) / lm.scale, cy: (lm.h / 2 - lm.oy) / lm.scale }; }
  function lmApplyView() {
    lmFit();
    if (!lm.view) return;
    lm.scale = lm.view.z * lm.fitScale;
    lm.ox = lm.w / 2 - lm.view.cx * lm.scale;
    lm.oy = lm.h / 2 - lm.view.cy * lm.scale;
  }
  function lmZoom(k, mx = lm.w / 2, my = lm.h / 2) {
    const next = Math.min(Math.max(lm.scale * k, 0.05), 6);
    const f = next / lm.scale;
    lm.ox = mx - (mx - lm.ox) * f;
    lm.oy = my - (my - lm.oy) * f;
    lm.scale = next;
    lmRemember();
    lmDraw();
  }
  function lmPan(dx, dy) { lm.ox += dx; lm.oy += dy; lmRemember(); lmDraw(); }
  function lmReset() { lm.view = null; lmFit(); lmDraw(); }
  let lmResizeAdded = false;
  function lmResize() {
    const c = lmCanvas();
    if (!c || !lm.data) return;
    lmSize(c);
    lmApplyView();
    lmDraw();
  }

  // The squares of the plain grid of a map with no picture: the first of these sizes (a world unit is a centimetre) that gives at most 16 squares across the map; 0 when the frame is not usable.
  function lmGridStep(cfg) {
    const span = cfg.maxX - cfg.minX;
    if (!(span > 0)) return 0;
    return [100000, 250000, 500000, 1000000, 2500000, 5000000].find((s) => span / s <= 16) || 5000000;
  }
  // The squares are named only when the frame is wider than one square (the server never builds a frame under 2 km, so this is for a frame a later change might give): a frame no wider than the smallest step gets no inner line, and the page then says nothing of squares.
  function lmGridText(cfg) { const g = lmGridStep(cfg); return g && cfg.maxX - cfg.minX > g ? ` (squares of ${g / 100000} km)` : ''; }

  function lmDraw() {
    const c = lmCanvas();
    if (!c || !lm.data) return;
    let ctx = null;
    try { ctx = c.getContext('2d'); } catch (e) { ctx = null; }
    if (!ctx) return; // no canvas (a test engine): the legend and tables still work
    const cfg = lm.data.config;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = '#0d0f12';
    ctx.fillRect(0, 0, c.width, c.height);
    ctx.setTransform(lm.dpr * lm.scale, 0, 0, lm.dpr * lm.scale, lm.dpr * lm.ox, lm.dpr * lm.oy);
    if (lm.img && lm.img.complete && lm.img.naturalWidth) ctx.drawImage(lm.img, 0, 0, cfg.width, cfg.height);
    else {
      ctx.fillStyle = '#14181d'; ctx.fillRect(0, 0, cfg.width, cfg.height); // a map with no picture: a plain ground with a grid, so a marker can be read against something (#1489)
      const g = lmGridStep(cfg);
      if (g) {
        ctx.strokeStyle = '#242a31'; ctx.lineWidth = 1 / lm.scale; ctx.beginPath();
        for (let x = Math.ceil(cfg.minX / g) * g; x <= cfg.maxX; x += g) { const px = (x - cfg.minX) / (cfg.maxX - cfg.minX) * cfg.width; ctx.moveTo(px, 0); ctx.lineTo(px, cfg.height); }
        for (let y = Math.ceil(cfg.minY / g) * g; y <= cfg.maxY; y += g) { const py = (y - cfg.minY) / (cfg.maxY - cfg.minY) * cfg.height; ctx.moveTo(0, py); ctx.lineTo(cfg.width, py); }
        ctx.stroke();
      }
      ctx.strokeStyle = '#3a414a'; ctx.lineWidth = 2 / lm.scale; ctx.strokeRect(0, 0, cfg.width, cfg.height);
    }
    const r = Math.max(2.5, 4 / lm.scale * 1.0);
    // Your own things are drawn last so the thousands of markers never cover them.
    const MINE = { bases: 1, storage: 2, vehicles: 3, character: 4 }; // draw order among your own things; the big base ring is the bottom layer, its storage sits on it
    const isMine = (p) => p.g in MINE;
    for (const p of [...lm.points.filter((q) => !isMine(q)), ...lm.points.filter(isMine).sort((a, b) => MINE[a.g] - MINE[b.g])]) {
      if (!lmVisible(p)) continue;
      const { px, py } = lmToPixel(cfg, p.x, p.y);
      const file = lmIconFile(p);
      const img = file ? lmImage(file) : null;
      if (img) { // a picture, drawn at a fixed size on screen whatever the zoom
        // your own things keep their size; the thousands of map markers shrink when the whole map is in view, so they do not hide it
        const size = p.g === 'spice' ? (LM_SPICE_SIZE[p.size] || 24) : LM_ICON_SIZE[p.g] || Math.min(22, Math.max(10, 60 * lm.scale + 6));
        ctx.save();
        ctx.setTransform(lm.dpr, 0, 0, lm.dpr, 0, 0);
        ctx.globalAlpha = p.d > 0 ? 1 : 0.4;
        ctx.drawImage(img, px * lm.scale + lm.ox - size / 2, py * lm.scale + lm.oy - size / 2, size, size);
        ctx.restore();
        continue;
      }
      ctx.beginPath();
      const big = isMine(p);
      ctx.arc(px, py, big ? r * (p.g === 'bases' ? 2.4 : 1.8) : r, 0, Math.PI * 2);
      ctx.fillStyle = LM_COLOR[p.g] || '#7f8c8d';
      ctx.globalAlpha = p.d > 0 ? 1 : 0.35;
      ctx.fill();
      ctx.globalAlpha = 1;
      if (big) { ctx.lineWidth = 1.5 / lm.scale; ctx.strokeStyle = '#000'; ctx.stroke(); }
    }
    if (lm.focus && lm.focus.key === lm.map) { // the place chosen on the Landsraad board: a ring that keeps its size on screen
      ctx.beginPath(); ctx.arc(lm.focus.fx * cfg.width, lm.focus.fy * cfg.height, 14 / lm.scale, 0, Math.PI * 2);
      ctx.lineWidth = 3 / lm.scale; ctx.strokeStyle = '#ffd54a'; ctx.stroke();
      ctx.beginPath(); ctx.arc(lm.focus.fx * cfg.width, lm.focus.fy * cfg.height, 3.5 / lm.scale, 0, Math.PI * 2); ctx.fillStyle = '#ffd54a'; ctx.fill();
      // the House's name beside the ring, in screen pixels so it keeps its size at any zoom
      ctx.save(); ctx.setTransform(lm.dpr, 0, 0, lm.dpr, 0, 0);
      const flabel = 'House ' + lm.focus.label, lx = lm.focus.fx * cfg.width * lm.scale + lm.ox + 20, ly = lm.focus.fy * cfg.height * lm.scale + lm.oy;
      ctx.font = '600 13px system-ui, sans-serif'; ctx.textBaseline = 'middle';
      const tw = ctx.measureText(flabel).width; ctx.fillStyle = 'rgba(13,15,18,0.85)'; ctx.fillRect(lx - 4, ly - 10, tw + 8, 20); ctx.fillStyle = '#ffd54a'; ctx.fillText(flabel, lx, ly);
      ctx.restore();
    }
  }

  function lmNearest(c, mx, my) {
    const cfg = lm.data.config;
    let best = null, bd = 10 * 10;
    for (const p of lm.points) {
      if (!lmVisible(p)) continue;
      const { px, py } = lmToPixel(cfg, p.x, p.y);
      const sx = px * lm.scale + lm.ox, sy = py * lm.scale + lm.oy;
      const d2 = (sx - mx) ** 2 + (sy - my) ** 2;
      if (d2 < bd) { bd = d2; best = p; }
    }
    return best;
  }

  let lmMouseUpAdded = false;
  function lmMount() {
    const c = lmCanvas();
    if (!c) return;
    lmSize(c);
    lmApplyView();
    const cfg = lm.data.config;
    lm.img = new Image();
    lm.img.onload = lmDraw;
    if (cfg.image) lm.img.src = cfg.image; // a hub the editor has no picture of yet has none: its frame is drawn as a plain outline (#758)
    const rect = (e) => { const b = c.getBoundingClientRect(); return { x: (e.clientX - b.left) * (lm.w / (b.width || lm.w)), y: (e.clientY - b.top) * (lm.h / (b.height || lm.h)) }; };
    let drag = null;
    c.addEventListener('mousedown', (e) => { drag = { x: e.clientX, y: e.clientY, ox: lm.ox, oy: lm.oy }; });
    // The window listener is added once for the page, not on every render (each render builds a new canvas and would pile up another
    // listener that keeps the old canvas's drag alive); it ends the drag of whichever canvas is current.
    lm.endDrag = () => { drag = null; };
    if (!lmMouseUpAdded) { lmMouseUpAdded = true; window.addEventListener('mouseup', () => { if (lm.endDrag) lm.endDrag(); }); }
    if (!lmResizeAdded) { lmResizeAdded = true; window.addEventListener('resize', lmResize); }
    c.addEventListener('mousemove', (e) => {
      if (drag) { lm.ox = drag.ox + (e.clientX - drag.x); lm.oy = drag.oy + (e.clientY - drag.y); lmRemember(); lmDraw(); return; }
      const m = rect(e);
      const p = lmNearest(c, m.x, m.y);
      lm.hover = p;
      const info = document.querySelector('#lminfo');
      if (info) {
        info.textContent = p ? `${p.label}: x ${Math.round(p.x)}, y ${Math.round(p.y)}${p.d > 0 ? '' : ' (not discovered yet)'}` : '';
        if (p && p.type) info.title = p.type; else info.removeAttribute('title'); // the game's own name for the marker
      }
    });
    // The keyboard: + and - zoom, 0 shows the whole map, the arrow keys move it.
    c.addEventListener('keydown', (e) => {
      const step = 0.1;
      if (e.key === '+' || e.key === '=') lmZoom(1.2);
      else if (e.key === '-' || e.key === '_') lmZoom(1 / 1.2);
      else if (e.key === '0') lmReset();
      else if (e.key === 'ArrowLeft') lmPan(lm.w * step, 0);
      else if (e.key === 'ArrowRight') lmPan(-lm.w * step, 0);
      else if (e.key === 'ArrowUp') lmPan(0, lm.h * step);
      else if (e.key === 'ArrowDown') lmPan(0, -lm.h * step);
      else return;
      e.preventDefault();
    });
    c.addEventListener('wheel', (e) => {
      e.preventDefault();
      const m = rect(e);
      lmZoom(e.deltaY < 0 ? 1.2 : 1 / 1.2, m.x, m.y);
    }, { passive: false });
    lmDraw();
  }

  // Region names (the Hagga Basin only): where the character, your vehicles and your bases are, by the region of the nearest map marker, and which
  // regions the character has discovered. The game does not store the region of a vehicle or a base, so "near" is a guess from the markers.
  function lmRegionsCard(d) {
    const a = d.areas;
    if (!a || !a.named) return '';
    const rows = [];
    if (d.character && d.character.region) rows.push({ what: d.character.name || 'Character', region: d.character.region });
    for (const v of d.vehicles || []) if (v.region) rows.push({ what: v.name, region: v.region });
    for (const b of d.bases || []) if (b.region) rows.push({ what: 'Your base', region: b.region });
    const found = a.discovered || [];
    return html`<div class="card d-panel"><h3>Regions of ${d.config.label} (${found.length} of ${a.total} discovered)</h3>
      <p>${found.length ? found.map((n) => html`<span class="tag">${n}</span> `) : html`<span class="mut">No region of this map is marked as discovered in the save.</span>`}${a.other ? html` <span class="mut">and ${a.other} more without a name.</span>` : ''}</p>
      ${rows.length ? tbl([{ k: 'what', label: 'What' }, { k: 'region', label: 'Near the region' }], rows) : ''}
      ${about('livemap.regions', 'Regions', html`<p class="mut">The save keeps the region of a map marker, not of a vehicle or a base. A place is shown near the region of the nearest marker; close to the edge of two regions this can be the neighbour. The names are the game's own, for the Hagga Basin (see the notices); the Deep Desert has none.</p>`)}</div>`;
  }

  async function liveMapView() {
    // Opened afresh (the tab was not showing, and the Landsraad board is not the way in): it opens on the map the character is on when the list has it, else on the last choice (#1489). A redraw
    // of the open tab (the person chose a map, a layer, a refresh) keeps the map shown.
    // lm.follow is set at the start and whenever the person leaves the tab (liveMapLeft) and cleared by the first answer, so a failed read and its Try again, and every redraw of the open tab, ask the same question and keep the map chosen.
    const follow = lm.follow && !(lm.focus && lm.focus.fresh);
    const d = await api('/api/livemap?map=' + encodeURIComponent(lm.map) + (follow ? '&follow=1' : ''));
    lm.follow = false;
    if (d.config && d.config.key && d.config.key !== lm.map) { lm.map = d.config.key; lm.view = null; }
    lm.data = d;
    const fromBoard = !!(lm.focus && lm.focus.fresh), boardHouse = lm.focus ? lm.focus.label : '';
    if (lm.focus && lm.focus.fresh) { lm.focus.fresh = false; lm.view = { z: 4, cx: lm.focus.fx * d.config.width, cy: lm.focus.fy * d.config.height }; } // opened from the Landsraad board: centred on the house
    lm.points = lmBuildPoints(d);
    const counts = {};
    for (const p of lm.points) counts[p.g] = (counts[p.g] || 0) + 1;
    const byType = new Map(); // a Map: the type comes from the save, and a plain object would lose a type named "__proto__"
    for (const p of lm.points) if (p.type) { let t = byType.get(p.type); if (!t) { t = { type: p.type, group: p.g, n: 0, found: 0 }; byType.set(p.type, t); } t.n++; if (p.d > 0) t.found++; }
    const types = [...byType.values()].sort((a, b) => b.n - a.n);
    const groups = LM_GROUPS.filter((g) => counts[g.id]);
    setHTML($('#main'), html`
      <div class="card d-panel" id="lmcard"><h3>Saved map</h3>
        <div class="row"><label>Map <select id="lmmapsel" data-lmsel="1">${(d.maps || []).map((m) => html`<option value="${m.key}" ${m.key == d.config.key ? 'selected' : ''}>${m.label}</option>`)}</select></label>
          ${tip('lmundtip', 'Markers you have not discovered yet are shown faded.', html`<button class="b sec d-btn" data-lmund="1" aria-describedby="lmundtip">${lm.showUndiscovered ? 'Hide' : 'Show'} undiscovered markers</button>`)}
          <button class="b sec d-btn" data-lmz="in" aria-label="Zoom in">+</button><button class="b sec d-btn" data-lmz="out" aria-label="Zoom out">&minus;</button><button class="b sec d-btn" data-lmz="fit">Fit</button></div>
        <p class="mut">The save as of its last write, not the running game.</p>
        ${d.here && !d.here.listed ? html`<p class="info" id="lmhere">The character is on ${d.here.label}, which the Saved map has no map of. This shows ${d.config.label}.</p>` : ''}
        ${d.config.image ? '' : html`<p class="mut" id="lmnopic">The editor has no picture of ${d.config.label} yet, so its markers are drawn on a plain grid${lmGridText(d.config)}.</p>`}
        ${d.storedVehicles ? html`<p class="mut">${d.storedVehicles} of your ${d.storedVehicles == 1 ? 'vehicles is' : 'vehicles are'} stored (in the vehicle backup or waiting for recovery) and not shown.</p>` : ''}
        ${boardHouse && lm.focus.key === lm.map ? html`<p class="lm-house" id="lmhouse" title="The yellow ring on the map marks its place."><b>Showing House ${boardHouse}</b> on ${d.config.label}. ${Number.isInteger(lm.focus.id) ? html`<button class="b sec d-btn" data-lmback="${lm.focus.id}">Back to House ${boardHouse}</button> ` : ''}<button class="b sec d-btn" data-lmclear="1">Stop showing it</button></p>` : ''}
        <div class="lm-wrap"><canvas id="lmc" class="lm" tabindex="0" role="img" aria-label="${'Saved map of ' + d.config.label + (boardHouse && lm.focus.key === lm.map ? ', centred on House ' + boardHouse : '') + '. Press plus and minus to zoom, 0 to show the whole map, the arrow keys to move.'}"></canvas></div>
        <p class="mut" id="lminfo"></p>
        <div class="row">${groups.map((g) => (g.id == 'spice' || g.id == 'flour' ? (b) => tip('lmtip-' + g.id, LM_SAND_NOTE, b) : (b) => b)(html`<button class="lm-layer ${lm.hidden.has(g.id) ? 'off' : 'on'}" data-lmg="${g.id}" ${g.id == 'spice' || g.id == 'flour' ? html`aria-describedby="lmtip-${g.id}"` : ''} aria-pressed="${lm.hidden.has(g.id) ? 'false' : 'true'}">${LM_GROUP_ICON[g.id] ? html`<span class="lm-ic lm-i-${LM_GROUP_ICON[g.id].replace(/\.[a-z]+$/, '').toLowerCase()}"></span>` : html`<span class="lm-sw lm-c-${g.id}"></span>`}${g.label} (${counts[g.id]})</button>`))}</div>
        ${about('livemap.card', 'Saved map', html`<p class="mut">${LM_HINT}</p>${d.storedVehicles ? html`<p class="mut">The game keeps only the place a stored vehicle was last in the world.</p>` : ''}`)}</div>
      ${lmRegionsCard(d)}
      <div class="card d-panel"><h3>Markers on this map (${types.length} types)</h3>${tbl([{ k: 'type', label: 'Marker', f: (r) => { const f = lmIconByType(r.type); const name = html`<span title="${r.type}">${lmTypeName(r.type)}</span>`; return f ? html`<span class="lm-ic lm-i-${f.replace(/\.[a-z]+$/, '').toLowerCase()}"></span>${name}` : name; } }, { k: 'group', label: 'Group', f: (r) => (LM_GROUPS.find((g) => g.id == r.group) || {}).label || r.group }, { k: 'n', label: 'Markers' }, { k: 'found', label: 'Discovered' }], types)}</div>`);
    lmMount();
    if (fromBoard) { // opened from the Landsraad board (#1025): the map is brought into view, clear of the sticky header (the page's scroll-padding), and the keyboard lands on the map, not on the page body
      const card = $('#lmcard'), c = $('#lmc'), line = $('#lmhouse');
      if (card && card.scrollIntoView) card.scrollIntoView({ block: 'start' });
      if (c && line && line.scrollIntoView && c.getBoundingClientRect().bottom > window.innerHeight) line.scrollIntoView({ block: 'start' }); // the whole card does not fit: start at the line that names the House, so the map under it is whole
      if (c) c.focus({ preventScroll: true });
    }
  }

  document.addEventListener('change', (e) => { // the map chooser: a drop-down, so the keyboard picks a map the usual way (display only: no request but the read of that map)
    const m = e.target && e.target.closest ? e.target.closest('[data-lmsel]') : null;
    if (m) { lm.map = m.value; lm.view = null; lm.focus = null; render(); }
  });

  document.addEventListener('click', (e) => {
    const z = e.target.closest('[data-lmz]');
    if (z) { if (z.dataset.lmz === 'in') lmZoom(1.2); else if (z.dataset.lmz === 'out') lmZoom(1 / 1.2); else lmReset(); return; }
    const g = e.target.closest('[data-lmg]');
    if (g) { const id = g.dataset.lmg; if (lm.hidden.has(id)) lm.hidden.delete(id); else lm.hidden.add(id); g.classList.toggle('off'); g.classList.toggle('on'); g.setAttribute('aria-pressed', lm.hidden.has(id) ? 'false' : 'true'); lmDraw(); return; }
    const bk = e.target.closest('[data-lmback]');
    if (bk) { if (typeof lbOpenHouseHere === 'function') lbOpenHouseHere(Number(bk.dataset.lmback)); return; } // the way back to the House on the Landsraad tab (#1060)
    if (e.target.closest('[data-lmclear]')) { lm.focus = null; render('scroll'); return; } // stops marking the House (display only); the view stays where it is
    const u = e.target.closest('[data-lmund]'); // only a redraw: the data is not fetched again and the view stays
    if (u) { lm.showUndiscovered = !lm.showUndiscovered; u.textContent = (lm.showUndiscovered ? 'Hide' : 'Show') + ' undiscovered markers'; lmDraw(); }
  });

  window.liveMapView = liveMapView;
  window.liveMapLeft = () => { lm.follow = true; }; // app.js calls it when another tab is drawn after this one: the next visit opens on the map the character is on (#1489)
  window.liveMapShow = (key, fx, fy, label, id) => { lm.map = key; lm.view = null; lm.focus = { key, fx, fy, label, id: Number.isInteger(id) ? id : null, fresh: true }; }; // the Landsraad board opens the Saved map at a house
  window.liveMapPixel = (cfg, x, y) => lmToPixel(cfg, x, y); // read-only, for the tests: where a world position is on a map's picture
  window.liveMapState = () => ({ scale: lm.scale, ox: lm.ox, oy: lm.oy, w: lm.w, h: lm.h, dpr: lm.dpr, map: lm.map, view: lm.view && { ...lm.view }, focus: lm.focus && { key: lm.focus.key, fx: lm.focus.fx, fy: lm.focus.fy, label: lm.focus.label } }); // read-only, for the tests
})();
