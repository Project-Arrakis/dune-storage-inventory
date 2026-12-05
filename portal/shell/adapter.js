// The adapter: the portal's own data (one saved snapshot of a player, the shape of portal/sample/d1.json) shaped into the answers the editor's page reads.
// Pure functions: no DOM, no network. build(dataset) returns { '/api/...': answer }, one entry per route the adapter can answer; every other route is answered empty
// by the stand-in. The page's own reads are the contract: an answer carries the fields the page reads and no others.
//
// Rules that hold for every answer here:
//   - nothing that names an account is ever put in (platform, Funcom or FLS ids, database, account or controller ids), and the stand-in removes those keys again;
//   - nothing that says where a thing stands is put in: no x, y or z, ever. A map is a name only;
//   - a value the snapshot does not hold is absent or null, never made up as zero (a null shows as a dash on the page).
//
// Done so far (issue 133): the player summary and the chrome the page reads at start-up, the Reputation tab and the Inventory tab (read-only mode opens on Inventory, so the
// page needs it to draw anything); group (a), issue 139: Crafting, Research, Building sets and Journey. Not yet: the other tabs, and the item catalogue from the editor's game
// data (group f of issue 133): until then the catalogue answer holds only the items of this snapshot, named as the snapshot names them.
//
// What the snapshot does not hold stays out of the answer (never made up), and notes() says so in words for the page to show on the tab. The snapshot keeps only the rows the
// character has (its recipes, its research entries, the sets it owns, the steps it has started); the editor's own tables fill the rest of its lists (group f), so until then a
// list here is the character's own and nothing else.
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
  // ---- group (a): the answer shapes are the editor's own (the field names and types of its answers at the pinned commit; tests/fixtures/tau-answers.json lists them)
  const rowsOf = (v) => (Array.isArray(obj(v).rows) ? obj(v).rows : []).filter((r) => r && typeof r === 'object' && !Array.isArray(r));
  const flag = (v) => (typeof v === 'boolean' ? v : null);
  // The editor acts on a research entry only in the state it can buy or has bought; any other state is the game's lock. A group marker (no RCP_ or BLD_ key) unlocks nothing.
  const buyable = (state) => state === 'NotPurchased' || state === 'Purchased';
  const unlockKind = (key) => (key.startsWith('BLD_') ? 'building' : key.startsWith('RCP_') ? 'recipe' : 'group');

  // Research: one row per entry the character has. purchased comes from the state; unlocked is the console's own flag (purchased and the unlock in place), and where the snapshot
  // lacks it a purchase counts as in place, so a row is never shown as broken on no evidence. The tab entries and reset counts are the editor's own tables: empty here.
  function research(player) {
    const rows = [];
    for (const r of rowsOf(player.research)) {
      const key = str(r.key) || str(r.name);
      if (!key) continue;
      const state = str(r.state) || 'Unknown', kind = unlockKind(key), purchased = state === 'Purchased';
      const unlocked = flag(r.unlocked) !== null ? r.unlocked : purchased;
      rows.push({ itemKey: key, name: str(r.name) || key, category: str(r.category), productGroup: str(r.group), type: str(r.type), state, unlockKind: kind,
        purchased, unlocked, needsRepair: kind !== 'group' && purchased && !unlocked, locked: kind !== 'group' && !buyable(state), actionable: kind !== 'group' && buyable(state) });
    }
    rows.sort((a, b) => (a.itemKey < b.itemKey ? -1 : a.itemKey > b.itemKey ? 1 : 0));
    return { rows, tabEntries: [], resetCount: 0, resetRecipes: 0, resetSets: 0 };
  }

  // Crafting: the recipes the character knows, in the editor's order (name, then key). The recipes it could still learn come from the editor's research tree (group f).
  function crafting(player) {
    const rows = [];
    for (const r of rowsOf(player.crafting)) {
      const id = str(r.recipe) || str(r.name);
      if (!id) continue;
      rows.push({ recipeId: id, name: str(r.name) || id, category: str(r.category), source: str(r.source) || 'Known', known: true });
    }
    rows.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : a.recipeId < b.recipeId ? -1 : a.recipeId > b.recipeId ? 1 : 0));
    return { rows };
  }

  // Building sets: the sets the character owns (learned) and the ones it has waiting (the item is in an inventory, not learned yet). The sets it does not have come from the
  // editor's catalogue (group f). Whether a set is experimental is the editor's own sorting; the group name "Experimental" is the only sign the snapshot can give.
  function buildingSets(player) {
    const rows = [];
    for (const r of rowsOf(player.buildingSets)) {
      const id = str(r.item) || str(r.name);
      if (!id || (r.status !== 'Owned' && r.status !== 'Pending')) continue;
      const row = { id, name: str(r.name) || id, group: str(r.group), learned: r.status === 'Owned', inInventory: r.status === 'Pending', inCatalog: false };
      if (row.group === 'Experimental') row.experimental = true;
      rows.push(row);
    }
    rows.sort((a, b) => (a.group < b.group ? -1 : a.group > b.group ? 1 : a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
    return { rows, newPieces: [] };
  }

  // Journey: the steps the character has started or finished, by list. The id is the step's own game name (the snapshot's key), never a database number. A step the
  // character has not started comes from the editor's own list (group f).
  const JOURNEY = [['story', 'Story'], ['contract', 'Contract'], ['codex', 'Codex'], ['tutorial', 'Tutorial']];
  function journey(player) {
    const out = {}, j = obj(player.journey);
    for (const [group, category] of JOURNEY) {
      out[group] = rowsOf(j[group]).map((r) => {
        const id = str(r.key) || str(r.name), status = str(r.status);
        return { id, name: str(r.name) || id, category, depth: num(r.depth) !== null ? r.depth : 0, status, complete: status === 'Complete', revealed: status === 'Revealed', pendingReward: r.pendingReward === true, actionable: false };
      }).filter((r) => r.id);
    }
    return out;
  }

  // What each of these tabs does not show, in words for the page (shown above the tab by the shell). Counts come from the snapshot where it has them.
  const count = (v) => (num(v) !== null ? v : null);
  const of = (n, total) => (count(total) !== null && n <= total ? ' of ' + total.toLocaleString('en-US') : '');
  function notes(player) {
    const cr = obj(player.crafting), rs = obj(player.research), bs = obj(player.buildingSets), jn = obj(player.journey);
    const cut = (g) => (obj(g).truncated === true ? ' The snapshot was cut short, so this is not the whole list.' : '');
    const nCr = crafting(player).rows.length, nRs = research(player).rows.length, nBs = buildingSets(player).rows.length;
    const steps = JOURNEY.map(([g]) => journey(player)[g].length).reduce((a, b) => a + b, 0);
    return {
      crafting: 'Only the recipes this character knows are listed' + (nCr ? ' (' + nCr.toLocaleString('en-US') + of(nCr, cr.total) + ')' : '') + '. The recipes it could still learn, which recipes are limited-use and how often they were used are not in the portal\'s data yet.' + cut(cr),
      research: 'Only the research entries this character has are listed' + (nRs ? ' (' + nRs.toLocaleString('en-US') + of(nRs, rs.total) + ')' : '') + '. The Water Discipline tab and the entries the character has no record for are not in the portal\'s data yet.' + cut(rs),
      buildingsets: 'Only the building sets this character owns or has waiting are listed' + (nBs ? ' (' + nBs.toLocaleString('en-US') + of(nBs, bs.total) + ')' : '') + '. The sets it does not have, which sets are experimental and the new buildable pieces are not in the portal\'s data yet.' + cut(bs),
      journey: 'Only the steps this character has started or finished are listed' + (steps ? ' (' + steps.toLocaleString('en-US') + ')' : '') + '. The steps it has not started and its player tags are not in the portal\'s data yet.' + JOURNEY.map(([g]) => cut(jn[g])).filter(Boolean).slice(0, 1).join(''),
    };
  }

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
      '/api/player/research': research(player),
      '/api/player/crafting': crafting(player),
      '/api/player/building-sets': buildingSets(player),
      '/api/player/journey/browse': journey(player),
      '/api/player/tags': [],
      '/api/portal/notes': notes(player),
    };
  }
  win.PortalAdapter = Object.freeze({ build });
})(typeof window !== 'undefined' ? window : globalThis);
