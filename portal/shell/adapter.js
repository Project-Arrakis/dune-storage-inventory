// The adapter: the portal's own data (one saved snapshot of a player, the shape of portal/sample/d1.json) shaped into the answers the editor's page reads.
// Pure functions: no DOM, no network. build(dataset) returns { '/api/...': answer }, one entry per route the adapter can answer; every other route is answered empty
// by the stand-in. The page's own reads are the contract: an answer carries the fields the page reads and no others.
//
// Rules that hold for every answer here:
//   - nothing that names an account is ever put in (platform, Funcom or FLS ids, database, account or controller ids), and the stand-in removes those keys again;
//   - nothing that says where a thing stands is put in: no x, y or z, ever. A map is a name only;
//   - a value the snapshot does not hold is absent or null, never made up as zero (a null shows as a dash on the page).
//
// Done so far (issue 133, first part): the player summary and the chrome the page reads at start-up, the Reputation tab and the Inventory tab (read-only mode opens on
// Inventory, so the page needs it to draw anything). Not yet: every other tab, and the item catalogue from the editor's game data (group f of issue 133): until then the
// catalogue answer holds only the items of this snapshot, named as the snapshot names them.
(function (win) {
  'use strict';
  const obj = (v) => (v && typeof v === 'object' && !Array.isArray(v) ? v : {});
  const num = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : null);
  const str = (v) => (typeof v === 'string' ? v : '');

  // The summary above the Player tabs: who, level, XP, skill points, Intel, vitals, faction and the currency balances. No identity block, no ids.
  function summary(player) {
    const o = obj(player.overview), c = obj(player.console), w = obj(player.wallet);
    const level = num(c.level) !== null ? c.level : num(o.level);
    const currency = [];
    const add = (label, v) => { if (num(v) !== null) currency.push({ label, balance: v }); };
    add('Solari in wallet', num(c.solarisWallet) !== null ? c.solarisWallet : w.solaris);
    add('Solari in backpack', c.solarisBackpack);
    add('Ice in backpack', c.iceBackpack);
    add('House credit in wallet', c.houseCredit);
    const body = {
      name: str(o.characterName),
      status: o.online === true ? 'Online' : o.online === false ? 'Offline' : '',
      map: str(o.map),
      faction: str(o.faction),
      level,
      xp: num(c.xp),
      currency,
      vitals: {
        health: num(c.health), healthMinMax: num(c.maxHealth),
        hydration: num(c.hydration), maxHydration: num(c.maxHydration),
        cold: num(c.coldLevel), coldStage: str(c.frostbiteStageName) || null, frostbiteStacks: num(c.frostbiteStacks),
        heatExhaustion: num(c.heatExhaustion), maxHeatExhaustion: num(c.maxHeatExhaustion),
        sunstroke: typeof c.sunstroke === 'boolean' ? c.sunstroke : null,
        spiceAddiction: num(c.spiceAddiction), maxSpiceAddiction: num(c.maxSpiceAddiction),
      },
    };
    if (num(c.totalSkillPoints) !== null && num(c.unspentSkillPoints) !== null) body.skillPoints = { total: c.totalSkillPoints, unspent: c.unspentSkillPoints };
    if (num(c.intel) !== null) body.intel = { points: c.intel, max: num(c.maxIntel) };
    return body;
  }

  // The character read the page makes at start-up: name, Solari in the backpack and the journey count. No position.
  function character(player) {
    const o = obj(player.overview), c = obj(player.console), j = obj(player.journeys);
    const done = Array.isArray(j.completed) ? j.completed.length : 0;
    const left = num(j.remaining) || 0;
    const now = Array.isArray(j.current) ? j.current.length : 0;
    return { name: str(o.characterName), solari: num(c.solarisBackpack) || 0, journey: { done, total: done + now + left } };
  }

  // Reputation: one row per faction, in the snapshot's order. A faction with no number in the snapshot has null, not 0.
  function factions(player) {
    return (Array.isArray(player.reputation) ? player.reputation : []).map((r) => ({ name: str(obj(r).faction), reputation: num(obj(r).reputation) }));
  }

  // Inventory: the snapshot's rows in the editor's shape. The editor files an item by the type of the inventory it is in: 0 the backpack, 1 the character's worn gear and loadout
  // (the snapshot keeps them as one group, "Gear"), 30 the unique schematics. The numbers that join an item to its inventory and one item to another are positions in this
  // answer (1, 2, 3 ...), never a number of the game's database. The capacity is the backpack's only, because that is all the snapshot holds.
  const TYPE = { Backpack: 0, Gear: 1, Schematics: 30 };
  function inventory(player) {
    const inv = obj(player.inventory);
    const rows = (Array.isArray(inv.rows) ? inv.rows : []).filter((r) => r && typeof r === 'object' && typeof r.item === 'string' && Object.prototype.hasOwnProperty.call(TYPE, r.kind));
    const groupId = (kind) => Object.keys(TYPE).indexOf(kind) + 1;
    const items = rows.map((r, i) => {
      const o = { id: i + 1, template_id: r.item, inventory_id: groupId(r.kind), inventory_type: TYPE[r.kind], stack_size: num(r.stacks) !== null ? r.stacks : 1, position_index: num(r.slot) !== null ? r.slot : 0 };
      if (num(r.quality) !== null) o.quality_level = r.quality;
      if (num(r.durability) !== null) o.durability = r.durability;
      if (num(r.maxDurability) !== null) o.max_durability = r.maxDurability;
      return o;
    });
    const inventories = num(inv.maxSlots) !== null ? [{ id: groupId('Backpack'), inventory_type: TYPE.Backpack, max_item_count: inv.maxSlots }] : [];
    return { items, inventories, templates: [] };
  }
  // The item catalogue: the page names an item from it. Here it is the items of this snapshot only, named as the snapshot names them (the whole catalogue is a later group).
  function catalog(player) {
    const seen = new Map();
    for (const r of Array.isArray(obj(player.inventory).rows) ? player.inventory.rows : []) {
      if (!r || typeof r.item !== 'string' || seen.has(r.item)) continue;
      seen.set(r.item, { id: r.item, name: str(r.name) || r.item, category: str(r.category).toLowerCase(), group: '' });
    }
    return [...seen.values()];
  }

  // The start-up answers that are chrome, not data: the editor's save state (here: nothing is queued, nothing can be written), the launch pass and the about line.
  const SAVE_STATE = () => ({ autoRefill: { waiting: false, why: '' }, blockDetail: '', blockReason: '', changedOnDisk: false, dirty: false, gameCheckError: '', gameMode: 'none', gameProcesses: null,
    held: null, journalOff: '', lastWrite: null, live: true, locationUnconfirmed: false, notesDropped: false, notesProblem: '', path: '', pending: [], readOnly: '', recordNotice: '',
    restored: null, saveBlocked: false, schemaNote: '', writeLogProblem: '' });
  const LAUNCH = () => ({ pending: false, running: false, seconds: 0, secondsLeft: 0 });
  const ABOUT = () => ({ arch: '', build: '', channel: 'hosted', commit: '', date: '', dev: false, label: 'Read-only', line: 'the read-only Player Portal', version: '' });
  // The fill counts of the start-up read serve only the fill buttons, which a read-only page does not draw; the snapshot has no such counts, so they are empty.
  const COUNTS = () => ({ holdingOther: 0, notFull: 0, total: 0, unknown: 0 });

  function build(dataset) {
    const player = obj(obj(dataset).player);
    return {
      '/api/save/state': SAVE_STATE(),
      '/api/autopass/launch': LAUNCH(),
      '/api/about': ABOUT(),
      '/api/player/summary': summary(player),
      '/api/player': character(player),
      '/api/player/liquids': { bloodSacks: COUNTS(), vehicles: COUNTS(), water: COUNTS() },
      '/api/player/blood-sacks': COUNTS(),
      '/api/player/factions': factions(player),
      '/api/player/inventory': inventory(player),
      '/api/catalog/items': catalog(player),
    };
  }
  win.PortalAdapter = Object.freeze({ build });
})(typeof window !== 'undefined' ? window : globalThis);
