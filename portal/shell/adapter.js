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
// Group (b), issue 145: Bases (the list, and the Power, Water and Inventory sub-tabs the read-only page keeps), Vehicles, and the contents of a base container. The numbers that
// join a row to its list (a base, a container, a vehicle) are positions in the answer, never a number of the game's database. Four routes take one number in their query
// (the base or the container): build() holds one answer per number, under the key routeKey() gives for the path and the query.
//
// Group (d), issue 149: the Landsraad board (one answer, /api/landsraad): the 25 houses, their tiers and the character's own contribution, the term and its two decrees, and the place of
// each house's representative joined by the house's name from a fixed table. Houses, terms and decrees are numbered by their position in the answer, and what other players gave is never carried.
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
    // every other currency the console lists (its own label and balance); the two the lines above name are not drawn twice
    for (const x of Array.isArray(c.currencies) ? c.currencies.slice(0, 40) : []) {
      const label = str(obj(x).label).trim();
      if (label && !/solari|house/i.test(label) && label.length <= 40) add(label, obj(x).balance);
    }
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

  // Inventory: the snapshot's rows in the editor's shape. The editor files an item by the type of the inventory it is in: 0 the backpack, 1 the character's worn gear, 15 its loadout, 30 the unique schematics
  // (a snapshot made before the loadout had its own kind, "Loadout", keeps worn gear and loadout together as "Gear", which is filed as 1). The numbers that join an item to its inventory and one item to another are positions in this
  // answer (1, 2, 3 ...), never a number of the game's database. The capacity is the backpack's only, because that is all the snapshot holds.
  const TYPE = { Backpack: 0, Gear: 1, Loadout: 15, Schematics: 30 };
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
  // The words of an item's game name (BP_IronIngot_C -> Iron Ingot): the name the portal gives an item that the snapshot does not name. The editor's own catalogue of item names is part of the
  // editor's program, not of the files the portal serves, so this is the portal's stand-in for it (a later step may serve that catalogue: see the catalogue issue).
  const idWords = (id) => String(id).replace(/^BP_/i, '').replace(/_C(_\d+)?$/i, '').replace(/_/g, ' ').replace(/([a-z])([A-Z0-9])/g, '$1 $2').replace(/([0-9])([A-Z][a-z])/g, '$1 $2').trim();
  // The name of a row of a list that the snapshot may not name (a recipe, a research entry, a building set, a cosmetic, a journey step). The data's own name is used where it has one. Where it has none
  // (the editor's catalogue of names is not served yet, see the catalogue issue) the row is named by the words of its game id, without the kind of the id ("Recipe_FoundationBasic" -> "Foundation Basic"), and a
  // name that is itself a raw id is read the same way. An id that gives no words is called "Name not reported". The id stays in its own column of the page, and in the row's tooltip.
  const NAME_NOT_REPORTED = 'Name not reported';
  const ID_KIND = /^(?:Recipe|Research|RCP|BLD|Customization|Customisation|BuildingSet|Story|Contract|Codex|Tutorial|Journey)_+/i;
  const looksLikeId = (s) => /^(?:BP|Recipe|Research|RCP|BLD|Customization|Customisation|BuildingSet|Story|Contract|Codex|Tutorial|Journey)_\S+$/i.test(s);
  function rowWords(id) {
    const w = idWords(String(id).trim().replace(/^BP_/i, '').replace(ID_KIND, '').slice(0, 120));
    return w && w === w.toLowerCase() ? w.replace(/\b[a-z]/g, (c) => c.toUpperCase()) : w;
  }
  const hasName = (v) => { const n = str(v).trim(); return n !== '' && !looksLikeId(n); };
  const rowName = (name, id) => (hasName(name) ? str(name).trim().slice(0, 120) : rowWords(str(name).trim() || id) || rowWords(id) || NAME_NOT_REPORTED);
  // How many rows have no name of the data's own, said once above the tab (the names shown for them are made from their ids).
  const unnamedNote = (rows, one, many) => {
    const n = rows.filter((r) => !hasName(r.name)).length;
    return n ? ' ' + n.toLocaleString('en-US') + ' ' + (n === 1 ? one + ' has' : many + ' have') + ' no name in the portal\'s data yet and ' + (n === 1 ? 'is' : 'are') + ' shown by the words of ' + (n === 1 ? 'its' : 'their') + ' id.' : '';
  };
  // The item catalogue: the page names an item from it. Here it is the items of this snapshot: the inventory's items as the snapshot names them, then the items of the base containers and
  // the vehicle holds (the snapshot gives those by id only) named by the words of the id. An id that gives no words is left out and the page shows the id.
  function catalog(player) {
    const seen = new Map();
    for (const r of Array.isArray(obj(player.inventory).rows) ? player.inventory.rows : []) {
      if (!r || typeof r.item !== 'string' || seen.has(r.item)) continue;
      seen.set(r.item, { id: r.item, name: str(r.name) || r.item, category: str(r.category).toLowerCase(), group: '' });
    }
    const more = (items) => {
      for (const r of Array.isArray(items) ? items : []) {
        if (!r || typeof r.item !== 'string' || !r.item || r.item.length > 120 || seen.has(r.item)) continue;
        const name = idWords(r.item);
        if (name) seen.set(r.item, { id: r.item, name, category: '', group: '' });
      }
    };
    for (const b of list(obj(player.storage).bases)) for (const c of list(obj(b).containers)) more(obj(c).items);
    for (const v of list(player.vehicles)) more(obj(obj(v).cargo).items);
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
      rows.push({ itemKey: key, name: rowName(r.name, key), category: str(r.category), productGroup: str(r.group), type: str(r.type), state, unlockKind: kind,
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
      rows.push({ recipeId: id, name: rowName(r.name, id), category: str(r.category), source: str(r.source) || 'Known', known: true });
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
      const row = { id, name: rowName(r.name, id), group: str(r.group), learned: r.status === 'Owned', inInventory: r.status === 'Pending', inCatalog: false };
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
        return { id, name: rowName(r.name, id), category, depth: num(r.depth) !== null ? r.depth : 0, status, complete: status === 'Complete', revealed: status === 'Revealed', pendingReward: r.pendingReward === true, actionable: false };
      }).filter((r) => r.id);
    }
    return out;
  }

  // ---- group (b), issue 145: bases, base containers and vehicles. The answer shapes are the editor's own (tests/fixtures/tau-answers.json).
  const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
  const list = (v) => (Array.isArray(v) ? v : []).filter(isObj);
  // Only what the character owns is listed. A row that says it is someone else's (the console lists shared bases too) is left out; a row that says nothing is taken as the character's own.
  const mine = (v) => list(v).filter((r) => r.ownership === undefined || (typeof r.ownership === 'string' && r.ownership.trim().toLowerCase() === 'owned'));
  // Where a thing stands is a name: its region where the data carries one (the collector works it out from the position and sends the name only), else the name of its map. The Deep Desert is
  // "Deep Desert" and nothing finer. A region text with a digit in it is not a name (it could be a position), so it is dropped. Never a number, never blank when the map is known.
  const DEEP = /deep[\s_-]*desert/i;
  const MAP_WORDS = { haggabasin: 'Hagga Basin', arrakeen: 'Arrakeen', harkovillage: 'Harko Village' };
  function mapName(text) {
    const t = str(text).trim().slice(0, 60);
    const key = t.replace(/[\s_-]+/g, '').toLowerCase();
    if (!t || DEEP.test(t)) return t ? 'Deep Desert' : '';
    if (Object.prototype.hasOwnProperty.call(MAP_WORDS, key)) return MAP_WORDS[key];
    const stem = t.replace(/[\s_-]*[0-9]+$/, ''); // a trailing layout number is not part of the name
    if (!/^[A-Za-z][A-Za-z '_-]*$/.test(stem)) return '';
    return stem.replace(/[_-]/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2').split(/\s+/).filter(Boolean).join(' ');
  }
  function where(r) {
    const map = str(r.map).slice(0, 80), region = str(r.region).trim().slice(0, 80);
    if (DEEP.test(map) || DEEP.test(region)) return { map: 'Deep Desert', region: 'Deep Desert' };
    return { map, region: region && !/[0-9]/.test(region) ? region : mapName(map) };
  }

  // The editor files a base container by the kind of building (its own table, internal/ops/storage.go, containerGroups): the kind's name shown on the page decides the group.
  const GROUPS = [['storage', 'Storage'], ['refining', 'Refining'], ['crafting', 'Crafting'], ['other', 'Other']];
  const KINDS = {
    storage: ['Storage Container', 'Medium Storage Container', 'Developer Storage Container', 'Chest', 'Small Storage Container', 'Ammunition Chest', 'Salvage Locker', 'Medical Storage Bin', 'Mineral Vault', 'Sand Silo', 'Schematic Archive'],
    refining: ['Small Ore Refinery', 'Medium Ore Refinery', 'Large Ore Refinery', 'Small Chemical Refinery', 'Medium Chemical Refinery', 'Spice Refinery', 'Medium Spice Refinery', 'Large Spice Refinery'],
    crafting: ['Fabricator', 'Survival Fabricator', 'Vehicles Fabricator', 'Weapons Fabricator', 'Garment Fabricator', 'Advanced Survival Fabricator', 'Advanced Vehicles Fabricator', 'Advanced Weapons Fabricator', 'Advanced Garment Fabricator'],
    other: ['Recycler', 'Repair Station', 'Sub-Fief Console', 'Advanced Sub-Fief'],
  };
  const GROUP_OF = new Map(Object.entries(KINDS).flatMap(([g, names]) => names.map((n) => [n.toLowerCase(), g])));
  // The group of one container row: the data's own group when it names one of the four, else the kind's group, else Storage (and the tab says so: groupsKnown()).
  const groupOf = (c) => {
    const own = str(c.group).toLowerCase();
    if (GROUPS.some(([g]) => g === own)) return own;
    return GROUP_OF.get(str(c.type).trim().toLowerCase()) || 'storage';
  };
  const groupKnown = (c) => GROUPS.some(([g]) => g === str(c.group).toLowerCase()) || GROUP_OF.has(str(c.type).trim().toLowerCase());

  // The character's own bases in the answer's order, each with the containers the storage section holds for it (matched by name, and by map where both give one). Every base and
  // every container gets its position in the answer as its number: 1, 2, 3 ... across all bases for the containers.
  function basesModel(player) {
    const stored = list(obj(player.storage).bases), taken = new Set();
    let box = 0;
    return mine(player.bases).map((b, i) => {
      const at = stored.findIndex((s, j) => !taken.has(j) && str(s.name) === str(b.name) && (!str(s.map) || !str(b.map) || s.map === b.map));
      if (at >= 0) taken.add(at);
      return { id: i + 1, src: b, stored: at >= 0, boxes: at >= 0 ? list(stored[at].containers).map((c) => ({ id: ++box, src: c })) : [] };
    });
  }
  function rowsOfItems(items, counter) {
    return list(items).filter((r) => typeof r.item === 'string' && r.item).map((r) => {
      const o = { id: ++counter.n, template_id: r.item, stack_size: num(r.quantity), quality_level: num(r.quality), position_index: null };
      return o;
    });
  }
  // How many slots a container's rows use: a row says how many stacks it is, and a row that does not says at least one.
  const slotsUsed = (items) => list(items).reduce((n, r) => n + (num(r.stacks) !== null && r.stacks > 0 ? r.stacks : 1), 0);

  function basesList(player) {
    const owner = str(obj(player.overview).characterName);
    return basesModel(player).map((m) => {
      const r = m.src, w = where(r);
      return { base_id: m.id, name: str(r.name) || str(r.type), base_type: str(r.type), owner, map: w.map, region: w.region, generators: num(r.generatorCount), pieces: num(r.buildingCount), placeables: num(r.placeableCount) };
    });
  }
  // Power: the portal's data holds the totals of a base (how many generators, the fuel cells they hold), not the table by kind. One row of totals, drawn where the data has the
  // generators; where it has no fuel cells "Holds" is null and the page draws a dash (never a 0 made up). The runtime is the console's own figure (the shortest reserve of the generators that hold fuel).
  function hours(seconds) {
    const m = Math.floor(seconds / 60), h = Math.floor(m / 60);
    return h ? h + ' h' + (m % 60 ? ' ' + (m % 60) + ' min' : '') : m + ' min';
  }
  // The days of fuel left (the console's figure, in seconds, over 86400), to one decimal.
  function days(seconds) {
    const d = Math.round(seconds / 8640) / 10;
    return d + (d === 1 ? ' day' : ' days');
  }
  // Holds is the fuel cells the generators hold and Full is the most they can hold, where the data has it (the console's total over the generators that have a cap). When the data says the total is
  // not complete (a generator with no cap is left out) it is a floor, and the row says "at least". A capacity below what is held is not a figure for "Full" and is left out.
  // The time left is not part of the row's name: it goes in the cell of the Empty column (the page reads that field as it is), as "in 5 h 40 min" or "in 4.9 days", "now" under a minute, and a dash
  // where the data has no runtime, so no cell of the row is blank (issue 192). Full is a dash (the page's own) where the data has no capacity.
  function basePower(m) {
    const r = m.src, n = num(r.generatorCount), cells = num(r.fuelCells), run = num(r.generatorRuntimeSeconds), cap = num(r.generatorFuelCapacity);
    if (n === null || n <= 0) return { types: [] };
    const full = cap !== null && cap > 0 && (cells === null || cap >= cells) ? cap : 0;
    const left = run === null || run < 0 ? '-' : run < 60 ? 'now' : 'in ' + (run >= 86400 ? days(run) : hours(run));
    const note = full && r.generatorFuelCapacityComplete !== true ? 'Full is at least this much' : '';
    return { types: [{ kind: 'generators', name: 'Generators' + (note ? ' (' + note + ')' : ''), fuel: '', devices: n, queued: cells, capacity: full, empty: left, /* queued: null where the data has no fuel cells; the page draws a dash */ refillable: false }] };
  }
  // Water: the data holds one entry per water container (stored, capacity, percent), without the kind of building, so the tab has one row for all of them. A container with no
  // number for either is not counted into the sums.
  // Where the data has the base's own sums (the cisterns and towers: windtraps make water and are not counted) they are the stored and the capacity; else the sums of every container.
  const WATER_STORES = ['watercistern', 'mediumwatercistern', 'largewatercistern', 'watertower'];
  function baseWater(m) {
    const tanks = list(m.src.waterContainers).filter((t) => num(t.stored) !== null && num(t.capacity) !== null);
    const sums = num(m.src.waterStored) !== null && num(m.src.waterCapacity) !== null && m.src.waterStored >= 0 && m.src.waterCapacity >= 0;
    if (!tanks.length && !sums) return { types: [] };
    const held = tanks.filter((t) => WATER_STORES.includes(str(t.type).toLowerCase().replace(/[^a-z]/g, '')));
    const counted = sums ? held : tanks;
    const stored = sums ? m.src.waterStored : tanks.reduce((a, t) => a + t.stored, 0), capacity = sums ? m.src.waterCapacity : tanks.reduce((a, t) => a + t.capacity, 0);
    const devices = counted.reduce((a, t) => a + (num(t.count) !== null && t.count >= 0 ? t.count : 1), 0);
    const row = { kind: 'water', name: 'Water containers', devices, stored, capacity, known: capacity > 0 };
    if (capacity > 0) row.fillPercent = (stored * 100) / capacity;
    return { types: [row] };
  }
  function baseInventory(m) {
    const count = Object.fromEntries(GROUPS.map(([g]) => [g, 0]));
    const containers = m.boxes.map((b) => {
      const c = b.src, g = groupOf(c);
      count[g]++;
      const slots = num(c.maxSlots);
      return { base_id: m.id, inventory_id: b.id, group: g, type: str(c.type), name: str(c.name) || str(c.type) || 'Container', items: slotsUsed(c.items), max_item_count: slots }; // null where the data has no capacity: the page then writes the slots used alone, never a number made up
    });
    return { groups: GROUPS.map(([id, label]) => ({ id, label, count: count[id] })), containers };
  }

  // One map of answers keyed by route and number. numberedKey is the one place that says which routes take a number and which query name carries it; routeKey reads it from a query.
  const NUMBERED = { '/api/bases/power': 'base', '/api/bases/water': 'base', '/api/bases/inventory': 'base', '/api/bases/storage/items': 'inventory' };
  const numberedKey = (pathname, n) => pathname + '?' + NUMBERED[pathname] + '=' + n;
  function routeKey(pathname, params) {
    if (!Object.prototype.hasOwnProperty.call(NUMBERED, pathname)) return pathname;
    const v = params && typeof params.get === 'function' ? params.get(NUMBERED[pathname]) : null;
    return numberedKey(pathname, typeof v === 'string' && /^[0-9]{1,6}$/.test(v) ? String(Number(v)) : 0);
  }
  function basesRoutes(player) {
    const out = { '/api/bases/list': basesList(player) }, counter = { n: 0 };
    for (const m of basesModel(player)) {
      out[numberedKey('/api/bases/power', m.id)] = basePower(m);
      out[numberedKey('/api/bases/water', m.id)] = baseWater(m);
      out[numberedKey('/api/bases/inventory', m.id)] = baseInventory(m);
      for (const b of m.boxes) out[numberedKey('/api/bases/storage/items', b.id)] = rowsOfItems(b.src.items, counter);
    }
    return out;
  }

  // Vehicles: the character's own, in the snapshot's order. The fuel is the amount (and the tank size) where the data holds them, else a dash: the page cannot draw a percentage alone.
  // The stored and waiting vehicles are the ones whose state is the game's backup or recovery state; they have no cargo or position here. The cargo hold has the slots the data holds and its items, one row to an item and grade: its quantity is the total
  // of its stacks, and the slot of an item is not known.
  // The parts of a vehicle, as the page lists them (the part's key, its durability and the most it can have). A part with no key is not listed.
  function components(value) {
    return list(value).filter((p) => typeof p.item === 'string' && p.item).map((p) => ({ template_id: p.item, current: num(p.condition), max: num(p.max_condition), percent: num(p.condition_percent) }));
  }
  // A vehicle the game keeps in the backup or the recovery list is not standing in the world: it goes to the page's list of stored vehicles (its own card), never to the list of vehicles.
  const isStored = (r) => ['vehiclebackup', 'vehiclerecovery'].includes(str(r.lifecycle_state).trim().toLowerCase());
  const epoch = (v) => { const t = Date.parse(str(v)); return Number.isFinite(t) ? Math.floor(t / 1000) : null; };
  // The names of a vehicle: the classic portal's own rule (portal/js/rules.js: vehicleKind and vehicleLabel, which keeps its table of the game's names for the blueprint keys), written out here because the
  // adapter is one plain script with no imports; a test (portal/tests/adapter-names.test.mjs) holds the two the same. The console names some vehicles by their blueprint ("BP_ContainerVehicle"): that key is
  // never shown, the game's name is (Carrier Ornithopter Cargo Container), else the words of the blueprint. A name somebody gave the vehicle stays as typed.
  const VEHICLE_NAMES = { containervehicle: 'Carrier Ornithopter Cargo Container', watercontainervehicle: 'Carrier Ornithopter Water Container' };
  const vtext = (v) => (typeof v === 'string' && v.trim() ? v.trim() : '');
  const vkind = (t) => vtext(t).replace(/^BP_/i, '').replace(/_/g, ' ').replace(/([a-z0-9])([A-Z])/g, '$1 $2').trim();
  const vstrip = (t) => vtext(t).replace(/_C(_\d+)?$/i, '');
  const vkey = (t) => vstrip(t).replace(/^BP_/i, '').replace(/[\s_]/g, '').toLowerCase();
  const vehicleKind = (t) => {
    const s = vtext(t);
    if (!s) return '';
    const k = vkey(s);
    return Object.prototype.hasOwnProperty.call(VEHICLE_NAMES, k) ? VEHICLE_NAMES[k] : vkind(vstrip(s));
  };
  const vehicleLabel = (v) => {
    const type = vtext(v.type), sameType = (n) => type !== '' && vkey(n) === vkey(type);
    const own = [vtext(v.name), vtext(v.custom_name)].find((n) => n && !/^BP_/i.test(n) && !sameType(n));
    if (own) return own;
    const source = [type, vtext(v.name), vtext(v.custom_name)].find((n) => n && n.toLowerCase() !== 'vehicle');
    return vehicleKind(source) || 'Vehicle';
  };
  function vehicles(player) {
    const hold = { n: 0 }, items = { n: 0 };
    const all = mine(player.vehicles), standing = all.filter((r) => !isStored(r));
    const rows = standing.map((r, i) => {
      const w = where(r), row = { id: i + 1, name: vehicleLabel(r), type: vehicleKind(r.type), map: w.map, region: w.region, condition: num(r.condition_percent), fuel: num(r.fuel) !== null && r.fuel >= 0 ? r.fuel : null, components: components(r.modules), cargo: null };
      if (num(r.max_fuel) !== null && r.max_fuel > 0 && row.fuel !== null) row.fuelMax = r.max_fuel;
      if (num(r.fuel_percent) !== null && row.fuel !== null && row.fuelMax !== undefined) row.fuelPercent = r.fuel_percent;
      if (isObj(r.cargo)) {
        const slots = num(r.cargo.maxSlots);
        row.cargo = { inventory_id: ++hold.n, slots, used: num(r.cargo.usedSlots), noHold: slots === 0, items: rowsOfItems(r.cargo.items, items) };
        // the hold's volume: the page draws it when it has both numbers; a sum that is not complete (an item of unknown volume) is "at least"
        if (num(r.cargo.maxVolume) !== null && r.cargo.maxVolume > 0 && num(r.cargo.currentVolume) !== null && r.cargo.currentVolume >= 0) {
          row.cargo.volume = r.cargo.maxVolume;
          row.cargo.volumeUsed = r.cargo.currentVolume;
          if (r.cargo.volumeComplete === false) row.cargo.volumeUnknown = 1;
        }
      }
      return row;
    });
    // The page's own numbers for the stored ones follow those of the list, so none is the number of a vehicle that is in it. Only a recovery vehicle has a time; the chassis durability is not in the data.
    const stored = all.filter(isStored).map((r, i) => {
      const recovery = str(r.lifecycle_state).trim().toLowerCase() === 'vehiclerecovery';
      return { vehicle_id: rows.length + i + 1, type: vehicleKind(r.type) || vehicleKind(r.name), kind: recovery ? 'recovery' : 'backup', label: recovery ? 'Waiting for recovery' : 'Backup', chassis_durability: null, time_stored: epoch(r.stored_at) };
    });
    return { vehicles: rows, stored };
  }

  // What each of these tabs does not show, in words for the page (shown above the tab by the shell). Counts come from the snapshot where it has them.
  // A note is a short lead (one or two sentences, always shown) and the rest, which the page keeps behind a More button: the two are one string, split at the first line break (source.js). No rest, no break.
  const withMore = (lead, rest) => { const more = rest.filter((t) => t).join(' '); return more ? lead.join(' ') + '\n' + more : lead.join(' '); };
  const count = (v) => (num(v) !== null ? v : null);
  const of = (n, total) => (count(total) !== null && n <= total ? ' of ' + total.toLocaleString('en-US') : '');
  function notes(player, ids) {
    const cr = obj(player.crafting), rs = obj(player.research), bs = obj(player.buildingSets), jn = obj(player.journey);
    const cut = (g) => (obj(g).truncated === true ? ' The snapshot was cut short, so this is not the whole list.' : '');
    const nCr = crafting(player).rows.length, nRs = research(player).rows.length, nBs = buildingSets(player).rows.length;
    const steps = JOURNEY.map(([g]) => journey(player)[g].length).reduce((a, b) => a + b, 0);
    return {
      crafting: 'Only the recipes this character knows are listed' + (nCr ? ' (' + nCr.toLocaleString('en-US') + of(nCr, cr.total) + ')' : '') + '. The recipes it could still learn, which recipes are limited-use and how often they were used are not in the portal\'s data yet.' + unnamedNote(rowsOf(cr).filter((r) => str(r.recipe) || str(r.name)), 'recipe', 'recipes') + cut(cr),
      research: 'Only the research entries this character has are listed' + (nRs ? ' (' + nRs.toLocaleString('en-US') + of(nRs, rs.total) + ')' : '') + '. The Water Discipline tab and the entries the character has no record for are not in the portal\'s data yet.' + unnamedNote(rowsOf(rs).filter((r) => str(r.key) || str(r.name)), 'entry', 'entries') + cut(rs),
      buildingsets: 'Only the building sets this character owns or has waiting are listed' + (nBs ? ' (' + nBs.toLocaleString('en-US') + of(nBs, bs.total) + ')' : '') + '. The sets it does not have, which sets are experimental and the new buildable pieces are not in the portal\'s data yet.' + unnamedNote(rowsOf(bs).filter((r) => (str(r.item) || str(r.name)) && (r.status === 'Owned' || r.status === 'Pending')), 'set', 'sets') + cut(bs),
      journey: 'Only the steps this character has started or finished are listed' + (steps ? ' (' + steps.toLocaleString('en-US') + ')' : '') + '. The steps it has not started and its player tags are not in the portal\'s data yet.' + unnamedNote(JOURNEY.flatMap(([g]) => rowsOf(jn[g])).filter((r) => str(r.key) || str(r.name)), 'step', 'steps') + JOURNEY.map(([g]) => cut(jn[g])).filter(Boolean).slice(0, 1).join(''),
      ...notesB(player),
      ...groupD.notesD(player),
      ...notesC(player, ids),
      ...groupEF.notesEF(player),
    };
  }

  // Group (b): what the Character (inventory), Bases and Vehicles tabs leave out, said once above each tab.
  function notesB(player) {
    const sayIf = (cond, text) => (cond ? [text] : []);
    const bases = basesModel(player), all = mine(player.vehicles), cars = all.filter((r) => !isStored(r)), keptCars = all.filter(isStored);
    const boxes = bases.flatMap((m) => m.boxes.map((b) => b.src));
    const hasGen = bases.filter((m) => (num(m.src.generatorCount) || 0) > 0);
    const noRegion = (r) => !where(r).region;
    const hasRegion = (r) => { const t = str(r.region).trim(); return DEEP.test(str(r.map)) || DEEP.test(t) || (t !== '' && !/[0-9]/.test(t)); };
    return {
      character: withMore(['Inventory: the room (slots) is known for the backpack only.', 'Liquid levels and augments are not in the portal\'s data yet.'], ['Unique Schematics are the schematics this character has unlocked, not items it carries, and they are counted in the total.']),
      bases: withMore(['Only the bases this character owns are listed.', 'What the portal\'s data does not carry is left blank or shown as a dash.'], [
        ...sayIf(bases.some((m) => noRegion(m.src)), 'The region of a base is not in the portal\'s data yet, so it is left blank.'),
        ...sayIf(bases.some((m) => !hasRegion(m.src) && !noRegion(m.src)), 'Where the data gives no region for a base, the name of its map is shown.'),
        'Power shows the totals the portal has (the generators and the fuel cells they hold' + (hasGen.some((m) => num(m.src.generatorFuelCapacity) !== null) ? ', and the most they can hold where the data says; "at least" where a generator has no stated capacity' : '') + '), not the table by kind of building' + (hasGen.some((m) => num(m.src.fuelCells) === null) ? ', and a dash for what they hold where the fuel cells are not in the data.' : '.'),
        ...sayIf(hasGen.length > 0, 'In the Power table, Empty is the time until the first generator that holds fuel runs out' + (hasGen.some((m) => num(m.src.generatorFuelCapacity) === null) ? ', and Full is a dash where the data has no fuel capacity.' : '.')),
        'Water shows all the water containers of a base as one row; their kinds are not in the portal\'s data yet.',
        ...(player.storage === undefined || player.storage === null ? ['The portal has no storage data, so no container is listed.'] : [
          ...sayIf(boxes.some((c) => !groupKnown(c)), 'A container whose kind the data does not give is listed under Storage.'),
          ...sayIf(boxes.some((c) => num(c.maxSlots) === null), 'Where the data has no capacity for a container, only the slots it uses are shown.'),
          'Slots used counts stacks; the slot of an item is not in the data, and its quantity is the total of its stacks.']),
      ]),
      vehicles: withMore(['Only the vehicles this character owns are listed.', 'What the portal\'s data does not carry is left blank or shown as a dash.'], [
        ...(cars.every((r) => num(r.fuel) === null) ? ['Fuel shows a dash: the portal\'s data has the fuel percentage, not the amount and the tank size.']
          : sayIf(cars.some((r) => num(r.fuel) === null), 'Fuel shows a dash where the portal\'s data has no fuel amount.')),
        ...(keptCars.length ? [keptCars.length + (keptCars.length === 1 ? ' vehicle is' : ' vehicles are') + ' stored or waiting for recovery and ' + (keptCars.length === 1 ? 'is' : 'are') + ' listed under Waiting for recovery, not here; no chassis durability, cargo or place is in the portal\'s data for ' + (keptCars.length === 1 ? 'it' : 'them') + '.'] : []),
        ...(cars.some((r) => list(r.modules).length) ? [] : ['The parts of a vehicle are not in the portal\'s data yet.']),
        ...(keptCars.length || all.some((r) => str(r.lifecycle_state) !== '') ? [] : ['The vehicles that are stored or waiting for recovery are not in the portal\'s data yet.']),
        'A vehicle with no cargo record is shown with no hold; in a hold the quantity of an item is the total of its stacks, its slot is blank' + (cars.some((r) => isObj(r.cargo) && num(r.cargo.maxVolume) !== null) ? '.' : ' and the volume is not in the data.'),
        ...sayIf(cars.some((r) => r.condition_estimated === true), 'The durability of ' + cars.filter((r) => r.condition_estimated === true).length + ' of them is an estimate.'),
        ...sayIf(cars.some(noRegion), 'The region of a vehicle is not in the portal\'s data yet, so it is left blank.'),
        ...sayIf(cars.some((r) => !hasRegion(r) && !noRegion(r)), 'Where the data gives no region for a vehicle, the name of its map is shown.'),
      ]),
    };
  }

  // ---- group (d), issue 149: the Landsraad. The answer shape is the editor's own (tests/fixtures/tau-answers-group-d.json). Houses are numbered by their position in the answer, never by a
  // number of the game's database, and nothing about another player is carried (the editor's rows of who gave what). The editor's two factions have the editor's own numbers 1 and 2.
  // (kept in its own function so its names cannot clash with those of another group)
  const groupD = (function () {
    const FACTION_IDS = { atreides: 1, harkonnen: 2 };
    // The specialization line each house raises (a reference table of the portal, portal/js/reference.js houseLine: the test of this group keeps the two the same). The key is the house's name in lower case.
    const HOUSE_LINE = {
      imota: 'Combat', mikkarol: 'Combat', moritani: 'Combat', novebruns: 'Combat', thorvald: 'Combat',
      alexin: 'Crafting', ecaz: 'Crafting', hagal: 'Crafting', lindaren: 'Crafting', maros: 'Crafting',
      argosaz: 'Exploration', hurata: 'Exploration', taligari: 'Exploration', varota: 'Exploration', wallach: 'Exploration',
      dyvetz: 'Gathering', kenola: 'Gathering', sor: 'Gathering', tseida: 'Gathering', wayku: 'Gathering',
      mutelli: 'Sabotage', richese: 'Sabotage', spinette: 'Sabotage', vernius: 'Sabotage', wydras: 'Sabotage',
    };
    // The fixed place of each house's representative, the same in every game and for every player: [map, area, place, grid cell, pin across, pin down]. The pin is a fraction of the editor's picture of
    // the map and is given only for the two maps whose picture the portal vendors (Arrakeen and Harko Village); the Hagga Basin and Deep Desert pictures are held back, so those houses have a place as
    // text only. A place with words in the third column is from public guides and not confirmed in the game (the editor says so). The areas of the Hagga Basin are the game's own names.
    const HAGGA = 'Hagga Basin', DEEP_MAP = 'Deep Desert', ARRAKEEN = 'Arrakeen', HARKO = 'Harko Village';
    const PLACES = {
      argosaz: [HAGGA, 'Hagga Basin South'], dyvetz: [HAGGA, 'Hagga Rift'], ecaz: [HAGGA, 'Hagga Rift'], hagal: [HAGGA, 'Eastern Shield Wall'], hurata: [HAGGA, 'Eastern Vermillius Gap'],
      imota: [HAGGA, 'Jabal Eifrit Al-sharq'], kenola: [HAGGA, 'Mysa Tarill'], lindaren: [HAGGA, 'Western Shield Wall'], mikkarol: [HAGGA, 'Jabal Eifrit Al-janub'], moritani: [HAGGA, 'Hagga Rift'],
      novebruns: [HAGGA, 'Western Vermillius Gap'], richese: [HAGGA, 'Eastern Shield Wall'], sor: [HAGGA, 'Jabal Eifrit Al-gharb'], taligari: [HAGGA, 'Mysa Tarill'], thorvald: [HAGGA, 'Hagga Rift'],
      tseida: [HAGGA, 'Eastern Vermillius Gap', 'The Anvil Tradepost'], vernius: [HAGGA, 'Eastern Shield Wall'], wydras: [HAGGA, 'Sheol'],
      mutelli: [ARRAKEEN, ARRAKEEN, '', '', 0.6966, 0.3783], varota: [ARRAKEEN, ARRAKEEN, '', '', 0.4178, 0.1899], wallach: [ARRAKEEN, ARRAKEEN, '', '', 0.0013, 0.6189],
      alexin: [HARKO, HARKO, '', '', 0.5842, 0.5672], spinette: [HARKO, HARKO, '', '', 0.471, 0.532],
      maros: [DEEP_MAP, DEEP_MAP, '', 'B8'], wayku: [DEEP_MAP, DEEP_MAP, '', 'A2'],
    };
    const MAP_KEYS = { [ARRAKEEN]: 'Arrakeen', [HARKO]: 'HarkoVillage' };
    const houseKey = (name) => str(name).trim().toLowerCase().replace(/^da_house/, '').replace(/^house\s+/, '').replace(/^mikarrol$/, 'mikkarol');
    const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
    function placeOf(name) {
      const k = houseKey(name);
      if (!own(PLACES, k)) return { known: false };
      const [map, area, place, cell, px, py] = PLACES[k];
      const loc = { known: true, map, area, place: place || '', cell: cell || '', unconfirmed: !!place, map_key: '' };
      if (num(px) !== null && num(py) !== null) { loc.map_key = MAP_KEYS[map]; loc.x = px; loc.y = py; }
      return loc;
    }
    // The names and effect lines the game shows for each decree (the same table as portal/js/reference.js, kept the same by the test): [name, variant, effect], by the decree's name in lower case.
    const DECREES = {
      experiencerateincrease: ['Scholarly Collaboration', '', 'Experience gain is increased by 50%'],
      rangeddamageincreased: ['In Honor of the Fallen', 'Ranged', 'Ranged weapon damage increased by 33%'],
      meleedamageincreased: ['In Honor of the Fallen', 'Melee', 'Melee weapon damage increased by 33%'],
      craftingcostreduced: ['CHOAM Production Contract', '', 'Crafting costs are reduced by 25%'],
      dropinventoryondefeatactive: ['The Right of Salvage', '', 'All items are dropped and can be looted by anyone when defeated in PVP zones in the Deep Desert'],
      repairandrefiningtimes: ['CHOAM Refining Contract', '', 'Repair costs and refining times are reduced by 75%'],
      specialvendoractive_vehicles: ['Exclusive Vehicle Import Rights', '', 'Access to a Landsraad Vehicle Vendor'],
      specialvendoractive_weapons: ['Exclusive Weapon Import Rights', '', 'Access to a Landsraad Weapon Vendor'],
      specialvendoractive_armor: ['Exclusive Armor Import Rights', '', 'Access to a Landsraad Armor Vendor'],
      specialvendoractive_utilities: ['Exclusive Tool Import Rights', '', 'Access to a Landsraad Tool Vendor'],
      dampeningcontrollersremoved: ['Dampening Controllers Removed', '', 'Double Sandcrawler Spice Yield, but 50% more Sandcrawler Worm Threat.'],
      favoredsurvivors: ['Favored Survivors', '', '+2 Heat Protection and +50 Cold Protection'],
      waterrationseased: ['Water Rations Eased', '', 'Water costs in fabrication and refining are reduced by 70%'],
      stolengoodsrecovery: ['Notice: Stolen Goods Recovery', '', 'Increased chances for higher grade equipment'],
      increasedcompetitiondirective: ['CHOAM Increased Competition Directive', '', 'Increases the chance for better stats by 15% when crafting augments'],
    };
    function decreeRow(id, name, active, elected) {
      const k = name.toLowerCase(), row = { id, decree_name: name, active, elected, in_rotation: false, name_known: own(DECREES, k) };
      if (own(DECREES, k)) { const [n, variant, effect] = DECREES[k]; row.display_name = variant ? n + ' (' + variant + ')' : n; row.effect = effect; row.variant = variant; }
      return row;
    }
    const decreeName = (v) => (typeof v === 'string' ? v.trim().slice(0, 80) : '');

    // The contribution of the character is known only where the collector could read it (contributionsKnown); where it could not, every house has none of it and the tab says so.
    // A house the data gives no readable board position or name still goes in: the editor's own checks then say the board is not usable.
    function landsraad(player, observedAt) {
      const L = obj(player.landsraad), known = L.contributionsKnown === true;
      const term = isObj(L.term) ? L.term : null;
      const names = [];
      const factionId = (name) => {
        const k = str(name).trim().toLowerCase();
        if (!k) return null;
        if (own(FACTION_IDS, k)) return FACTION_IDS[k];
        if (!names.includes(k)) names.push(k);
        return 3 + names.indexOf(k);
      };
      const labelOf = {}; // the faction's name as the data writes it, by its number
      const idOf = (name) => { const id = factionId(name); if (id !== null && id > 2) labelOf[id] = str(name).trim().slice(0, 80); return id; };
      const sorted = list(L.houses).map((h, i) => ({ h, i })).sort((a, b) => {
        const x = num(a.h.board), y = num(b.h.board);
        return (x === null) - (y === null) || (x !== null && y !== null && x - y) || a.i - b.i;
      }).map((e) => e.h);
      const tasks = sorted.map((h, i) => {
        const name = str(h.name).trim().slice(0, 80), board = num(h.board), winner = idOf(h.winner);
        const mine = known && num(h.mine) !== null && h.mine >= 0 ? h.mine : 0;
        const tiers = list(h.tiers).filter((t) => num(t.threshold) !== null && num(t.amount) !== null && typeof t.item === 'string' && t.item).sort((a, b) => a.threshold - b.threshold);
        const progress = num(h.progress);
        return {
          id: i + 1, board_index: board !== null && Number.isInteger(board) ? board : null, house_name: name,
          goal_amount: num(h.goal), completed: typeof h.completed === 'boolean' ? (h.completed ? 1 : 0) : null, winning_faction_id: winner,
          // one number for the whole house is all the data holds: it is the winner's, where there is a winner; for an open house it cannot be given to a faction
          contributions: winner !== null && progress !== null && progress >= 0 ? [{ faction_id: winner, amount: progress }] : [],
          my_contribution: mine, my_recorded: known && mine > 0,
          rewards: tiers.map((t) => { const reached = mine >= t.threshold; return { threshold: t.threshold, amount: t.amount, template_id: t.item, shown_amount: t.amount, shown_template_id: t.item, swatch: false, reached, reward_state: reached ? 'no_row' : 'not_reached' }; }),
          location: placeOf(name), line: own(HOUSE_LINE, houseKey(name)) ? HOUSE_LINE[houseKey(name)] : '',
        };
      });

      // the term, and the two decrees it names (numbered by their place in this answer)
      const decrees = [];
      let termOut = null, clock;
      // The server's decree pool, where the data has it: one row to a decree, with its weight, its pool flag and whether it is in the rotation. The term's active and elected decree are marked in it (by name);
      // with no term, the pool's own flags say it. A decree the term names that the pool does not hold still gets a row.
      const activeKey = term ? decreeName(term.activeDecree).toLowerCase() : '', electedKey = term ? decreeName(term.electedDecree).toLowerCase() : '';
      const rotationKeys = new Set((Array.isArray(L.rotation) ? L.rotation : []).map(decreeName).filter(Boolean).map((x) => x.toLowerCase()));
      for (const d of list(L.decreePool).slice(0, 100)) {
        const name = decreeName(obj(d).name), k = name.toLowerCase();
        if (!name || decrees.some((x) => x.decree_name.toLowerCase() === k)) continue;
        const row = decreeRow(decrees.length + 1, name, term ? k === activeKey : d.active === true, term ? k === electedKey : d.elected === true);
        row.in_rotation = d.inRotation === true || rotationKeys.has(k);
        if (typeof d.disabled === 'boolean') row.disabled = d.disabled ? 1 : 0;
        if (num(d.weight) !== null && d.weight >= 0) row.weight = d.weight;
        decrees.push(row);
      }
      const byName = (name) => decrees.find((x) => x.decree_name.toLowerCase() === name.toLowerCase());
      if (term) {
        const active = decreeName(term.activeDecree), elected = decreeName(term.electedDecree);
        if (active && !byName(active)) decrees.push(decreeRow(decrees.length + 1, active, true, active === elected));
        if (elected && !byName(elected)) decrees.push(decreeRow(decrees.length + 1, elected, false, true));
        const number = typeof term.number === 'string' ? term.number.trim() : term.number;
        const reigning = idOf(term.reigningFaction);
        termOut = { term_id: /^[0-9]{1,6}$/.test(String(number)) ? Number(number) : null, reigning_faction_id: reigning,
          active_decree_id: active ? byName(active).id : null, elected_decree_id: elected ? byName(elected).id : null };
        // The editor counts the time left on the game's play clock. The data holds the term's end as a date and the time it was read, so the clock here starts at that time: "Ends in" is the
        // time left as of the data, never from now.
        const end = Date.parse(str(term.endsAt)), seen = Date.parse(str(observedAt));
        if (Number.isFinite(end) && Number.isFinite(seen) && end - seen < 9e7 * 1000) { termOut.end_time = Math.max(0, Math.floor((end - seen) / 1000)); clock = { play_seconds: 0, saved_at: Math.floor(seen / 1000) }; }
      }
      const factions = [{ id: 1, name: 'Atreides' }, { id: 2, name: 'Harkonnen' }, ...Object.keys(labelOf).map(Number).sort((a, b) => a - b).map((id) => ({ id, name: labelOf[id] }))];
      const o = obj(player.overview), mineFaction = own(FACTION_IDS, str(o.faction).trim().toLowerCase()) ? FACTION_IDS[str(o.faction).trim().toLowerCase()] : null;
      const out = { term: termOut, tasks, decrees, rotation: decrees.filter((x) => x.in_rotation).map((x) => ({ decree_id: x.id })), factions, character: { name: str(o.characterName), faction_id: mineFaction } };
      if (clock) out.clock = clock;
      // The terms the data holds, the running one included (the page counts them to say whether the save holds more than the current term). Their rows (what the character gave in each) are not in the data, so earlier_terms is not sent.
      const termRows = list(L.terms).slice(0, 12).filter((t) => Number.isInteger(num(obj(t).number)) && t.number >= 0).map((t) => ({ term_id: t.number }));
      if (termRows.length) out.terms = termRows;
      // the character's level on each specialization line, so the board can say Level N (the editor's own key and spelling)
      const levels = {};
      for (const t of list(obj(player.specializations).tracks)) if (typeof t.name === 'string' && Number.isInteger(t.level) && t.level >= 0 && t.name.trim()) levels[t.name.trim()] = t.level;
      if (Object.keys(levels).length) out.specialization_levels = levels;
      return out;
    }
    // The names of the reward items for the page's item catalogue, as the words of the id; an item already in the catalogue keeps its name.
    function withRewardItems(items, player) {
      const seen = new Set(items.map((e) => e.id));
      for (const h of list(obj(player.landsraad).houses)) for (const t of list(h.tiers)) {
        if (typeof t.item !== 'string' || !t.item || seen.has(t.item)) continue;
        seen.add(t.item); items.push({ id: t.item, name: idWords(t.item) || t.item, category: '', group: '' });
      }
      return items;
    }
    // What the board still lacks, said by what the data holds: earlier terms, the decree pool and the rotation are said as present once they are, and not as missing.
    function landsraadGaps(L) {
      const nTerms = list(L.terms).filter((t) => Number.isInteger(num(obj(t).number))).length, hasPool = list(L.decreePool).some((d) => decreeName(obj(d).name));
      const gone = ['Each faction\'s own progress on a house', 'whether a reward was collected', ...(nTerms ? [] : ['earlier terms']), ...(hasPool ? [] : ['the decree rotation'])];
      const joined = gone.length > 1 ? gone.slice(0, -1).join(', ') + ' and ' + gone[gone.length - 1] : gone[0];
      return [
        joined + ' are not in the portal\'s data yet: a taken house shows its winner\'s progress only, an open house reads 0 for both factions, an earned tier reads as having no delivery recorded' + (hasPool ? '.' : ', and the decree list holds only the decrees the term names.'),
        ...(nTerms ? ['The data holds ' + nTerms + (nTerms === 1 ? ' term' : ' terms') + ' (who reigned and won, the decrees and the houses taken) but not what you gave in them, and the page lists an earlier term only with a row of yours, so the Earlier terms list is empty and the page only counts the terms to say whether there are earlier ones.'] : []),
        ...(hasPool ? ['The decree list is the server\'s decree pool, with the pool flag and the rotation marked; the weight of a decree is in the data and not shown.'] : []),
      ];
    }
    // What the Landsraad tab does not show, in words for the page.
    function notesD(player) {
      const L = obj(player.landsraad);
      const known = L.contributionsKnown === true;
      return { landsraad: withMore([
        'The houses, goals, tiers and the places of the houses are shown; the places are fixed game facts and not read from the save.',
        ...(known ? [] : ['Your own progress is not in the portal\'s data for this server, so every house shows none of it.']),
      ], [
        ...(known ? [] : ['The filters that depend on it (What is left, Not started, In progress, Top tier) do not tell you anything.']),
        ...landsraadGaps(L),
        'Ends in is the time left as of the data, not from now.',
        'The map pictures of the Hagga Basin and the Deep Desert are not shown: those places are text only.',
      ]) };
    }
    return { landsraad, withRewardItems, notesD };
  })();
  // ---- group (c), issue 148: Skills and Specialization. Both read the snapshot's `specializations` part (the five tracks, the skills) and the point totals. The answer shapes are the
  // editor's own (tests/fixtures/tau-answers-group-c.json). What the snapshot lacks stays out: no skill the character has not learned (the editor's catalogue, group f), no tree, no
  // cost of a rank, no keystone list; the page then shows no picture where the data has no module tag, "Rank unknown" where it has no rank, and counts only (never a list) of keystones.
  // The five schools and their labels are the editor's own list (internal/skills, Schools); the rail shows a school only where the data has a skill of it.
  const SKILL_SCHOOLS = [['Trooper', 'Trooper'], ['Mentat', 'Mentat'], ['Planetologist', 'Planetologist'], ['BeneGesserit', 'Bene Gesserit'], ['Swordmaster', 'Swordmaster']];
  const SKILL_UNPLACED = 'Unplaced'; // the rail's last tab: the skills the data gives no school for (the page lists only the schools it is told of)
  // The word of the type chip for the kind in the game's tag (Skills.<kind>.<name>): the editor's own table (internal/skills, TypeOf). A word the table does not hold is shown as it is.
  const SKILL_CHIP = { Ability: 'Ability', Attribute: 'Passive', Science: 'Passive', Perk: 'Technique', Spice: 'Spice effect', Key: 'Key', Passive: 'Passive', Technique: 'Technique', 'Spice effect': 'Spice effect' };
  const SKILL_TAG = /^Skills\.[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)+$/;
  const SPEC_MAX_XP = 44182; // the XP of the last specialization level: the editor's own table (internal/ops, maxSpecXP; the same last entry as LEVEL_XP in the page's lcc-spec.js)
  const whole = (v) => typeof v === 'number' && Number.isInteger(v);

  // The tag of a skill the data gives by name and type only (the collector keeps the console's label, "Assault Seeker" of type "Ability", not the id Skills.Ability.AssaultSeeker): it is the one
  // id of the editor's own picture table (fixed, pinned, read by the shell from its own server) whose last part, put into words, is the name and whose second part is the type. A label that
  // fits no id, or more than one, or an id that two skills would take, gets no tag and so no picture; nothing is guessed.
  const skillWords = (part) => part.replace(/(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|_/g, ' ').replace(/\s+/g, ' ').trim().toLowerCase();
  function skillTags(rows, ids) {
    const byLabel = new Map();
    for (const id of Array.isArray(ids) ? ids : []) {
      if (typeof id !== 'string' || id.length > 100 || !SKILL_TAG.test(id)) continue;
      const parts = id.split('.');
      if (parts.length < 3) continue;
      const key = parts[1].toLowerCase() + '|' + skillWords(parts[parts.length - 1]);
      byLabel.set(key, byLabel.has(key) ? null : id);
    }
    const want = new Map(), uses = new Map();
    for (const r of rows) {
      if (typeof r.module === 'string' && SKILL_TAG.test(r.module)) continue;
      const key = str(r.type).trim().toLowerCase() + '|' + str(r.name).trim().replace(/\s+/g, ' ').toLowerCase(), id = byLabel.get(key);
      if (id) { want.set(r, id); uses.set(id, (uses.get(id) || 0) + 1); }
    }
    for (const [r, id] of [...want]) if (uses.get(id) !== 1) want.delete(r);
    return want;
  }
  // The skills of the snapshot as rows of the page, in the snapshot's order (the page sorts them). A row with no name is dropped. The game's key rows and its hidden skills are left out
  // (the page hides them too) and counted. A row is "known" (the page draws its pips) only where the data has the rank and the highest rank; otherwise the page's row for an unknown
  // rank is used. The module tag, where the data has one, is the skill's id (the page looks its picture up by it); without one the id is a position (skill-1 ...) and has no picture.
  function skillModel(player, ids) {
    const m = { rows: [], keys: 0, hidden: 0, noSchool: 0, noTag: 0, noRank: 0 };
    const found = skillTags(list(obj(player.specializations).skills), ids);
    for (const r of list(obj(player.specializations).skills)) {
      const name = str(r.name).trim().slice(0, 120);
      if (!name) continue;
      const tag = typeof r.module === 'string' && r.module.length <= 100 && SKILL_TAG.test(r.module) ? r.module : found.get(r) || '';
      const kind = tag ? tag.split('.')[1] : str(r.type).trim().slice(0, 40);
      if (kind === 'Key') { m.keys++; continue; }
      if (str(r.school) === 'Hidden') { m.hidden++; continue; }
      const school = SKILL_SCHOOLS.some(([k]) => k === r.school) ? r.school : SKILL_UNPLACED;
      const rank = num(r.rank), max = num(r.maxRank), spent = num(r.pointsSpent) !== null && r.pointsSpent >= 0 ? r.pointsSpent : null;
      const known = whole(rank) && whole(max) && max >= 1 && rank >= 0 && rank <= max;
      if (school === SKILL_UNPLACED) m.noSchool++;
      if (!tag) m.noTag++;
      if (!known) m.noRank++;
      m.rows.push({ id: tag || 'skill-' + (m.rows.length + 1), name, school, kind, type: SKILL_CHIP[kind] || '', rank: known ? rank : num(rank), max: known ? max : null, spent, ladder: [], known, tree: -1 });
    }
    return m;
  }
  // The point totals: earned from the character's level record, unspent from the specializations part (or the level record), spent as the collector sums it (only where every skill gives
  // its number). A total the data lacks is null: a blank on the page, never 0.
  function skillsAnswer(player, ids) {
    const spec = obj(player.specializations), c = obj(player.console), model = skillModel(player, ids);
    const placed = SKILL_SCHOOLS.filter(([k]) => model.rows.some((r) => r.school === k));
    const schools = (placed.length ? placed : model.rows.length ? [] : SKILL_SCHOOLS).map(([key, label]) => ({ key, label }));
    if (model.rows.some((r) => r.school === SKILL_UNPLACED)) schools.push({ key: SKILL_UNPLACED, label: 'School not reported' });
    const trees = {};
    for (const s of schools) trees[s.key] = [];
    return { total: num(c.totalSkillPoints), unspent: num(spec.unspentSkillPoints) !== null ? spec.unspentSkillPoints : num(c.unspentSkillPoints), spent: num(spec.spentSkillPoints),
      modules: model.rows, schools, trees, resetCount: 0 };
  }

  // Specialization: the five tracks as the data names them, in the data's order (the page puts them in the design's order). The XP, the level and the counts of the keystones are the
  // data's, null where it has none. `number` is the editor's own number for a track (the save's); here it is the track's position in the answer, never a number of the game's database,
  // and the page does not show it. The keystone list is the data's names of the keystones and whether each is earned (`keystoneList`): where a track has one, its row carries `keystones` and the page draws
  // the list; the game's own name is the page's id of a keystone (the data holds no other), shown as the keystone's name. A track with no list (or an empty one) has no key, so the counts only are drawn.
  function specsAnswer(player) {
    const rows = [], seen = new Set();
    for (const t of list(obj(player.specializations).tracks)) {
      const name = str(t.name).trim().slice(0, 40), key = name.toLowerCase();
      if (!name || seen.has(key)) continue;
      seen.add(key);
      const xp = num(t.xp) !== null && t.xp >= 0 ? t.xp : null, owned = whole(t.keystones) && t.keystones >= 0 ? t.keystones : null, total = whole(t.keystoneTotal) && t.keystoneTotal > 0 ? t.keystoneTotal : null;
      const row = { track: name, number: rows.length + 1, xp, level: num(t.level), keystoneOwned: owned, keystoneTotal: total };
      const names = list(t.keystoneList).filter((k) => typeof obj(k).name === 'string' && k.name.trim()).slice(0, 100);
      if (names.length) row.keystones = names.map((k) => ({ id: k.name.trim().slice(0, 80), name: '', earned: k.owned === true }));
      rows.push(row);
    }
    return { rows, unassigned: [], maxXp: SPEC_MAX_XP, resetCount: 0 };
  }

  // What these two tabs leave out, said once above each tab.
  function notesC(player, ids) {
    const m = skillModel(player, ids), spec = obj(player.specializations), c = obj(player.console), n = m.rows.length;
    const sayIf = (cond, text) => (cond ? [text] : []);
    const answer = specsAnswer(player).rows, tracks = answer.length, listed = answer.filter((r) => r.keystones).length;
    return {
      skills: [
        'Only the skills the portal\'s data holds are listed' + (n ? ' (' + n.toLocaleString('en-US') + ')' : '') + '. The skills this character has not learned, the trees of a school and the cost of a rank are not in the portal\'s data yet, so "to max" counts show 0 pts.',
        ...sayIf(m.noSchool > 0, m.noSchool + (m.noSchool === 1 ? ' skill has' : ' skills have') + ' no school in the data and ' + (m.noSchool === 1 ? 'is' : 'are') + ' listed under "School not reported".'),
        ...sayIf(m.noTag > 0, (m.noTag === 1 ? 'A skill has' : m.noTag + ' skills have') + ' no picture: the portal could not tell which of the game\'s skills ' + (m.noTag === 1 ? 'it is' : 'they are') + ' from the name and type in its data.'),
        ...sayIf(m.noRank > 0, m.noRank + (m.noRank === 1 ? ' skill has' : ' skills have') + ' no rank or highest rank in the data and show "Rank unknown"; the words "Not in the catalog" on such a row mean the portal lacks the rank, not that the game does not know the skill.'),
        ...sayIf(m.keys + m.hidden > 0, (m.keys + m.hidden) + ' of the game\'s key rows and hidden skills are left out, as the editor hides them.'),
        ...sayIf(num(spec.spentSkillPoints) === null || num(c.totalSkillPoints) === null || (num(spec.unspentSkillPoints) === null && num(c.unspentSkillPoints) === null),
          'A point total that is blank is not in the data' + (num(spec.spentSkillPoints) === null && n ? ' (the points spent are given only when every skill gives its own)' : '') + '.'),
      ].join(' '),
      specialization: [
        ...(listed
          ? [(listed === tracks ? 'Every specialization lists' : listed + ' of the ' + tracks + ' specializations list') + ' ' + (listed === tracks ? 'its' : 'their') + ' keystones by name with whether each is earned.',
            ...sayIf(listed < tracks, 'The others show only how many keystones are earned of how many.')]
          : ['The keystone list (the name of each keystone and which are earned) is not in the portal\'s data yet: only how many are earned of how many is drawn.']),
        ...sayIf(tracks < 5, tracks === 0 ? 'The data has no specialization.' : 'The data has ' + tracks + ' of the five specializations; the others are left out.'),
      ].join(' '),
    };
  }

  // ---- group (e) and (f), issue 133: the answers the page needs to start and draw in a read-only state, and the catalogue parts the portal can serve. Each answer below is one the page
  // asks for and that would otherwise be the stand-in's empty default: the Customizations tab (it cannot draw from an empty answer) and the Help tab (it would say its pages could not be read).
  // The start-up and header answers (the save state, the launch pass, the about line) are the chrome section below; the page in read-only mode ignores their content (no banner, no switch).
  const groupEF = (function () {
    const slug = (v) => str(v).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'other';
    const CT_MAX_ROWS = 2000;
    // Customizations: the cosmetics the character has unlocked or has waiting, in sets (the collector's groups). The set counts are the whole set, so a card reads "N of M unlocked"; the
    // cosmetics the character has not unlocked are not listed (only counted), and the part of the answer that says whether the character has a library is present only when the data does.
    function customizations(player) {
      const c = player.customizations;
      if (!c || typeof c !== 'object' || Array.isArray(c) || !Array.isArray(c.rows)) return { rows: [], groups: [], libraryAvailable: false, libraryCount: 0 };
      const rows = [], seen = new Set();
      for (const r of rowsOf(c).slice(0, CT_MAX_ROWS)) {
        const id = str(r.item).slice(0, 120) || str(r.name).slice(0, 120);
        if (!id || seen.has(id) || (r.status !== 'Unlocked' && r.status !== 'Pending')) continue;
        seen.add(id);
        const group = str(r.group).trim().slice(0, 60) || 'Other';
        rows.push({ id, name: rowName(r.name, id), group, groupId: slug(group), learned: false, inInventory: r.status === 'Pending', inCatalog: false, unlocked: r.status === 'Unlocked' });
      }
      rows.sort((a, b) => (a.group < b.group ? -1 : a.group > b.group ? 1 : a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
      const groups = new Map();
      for (const g of rowsOf({ rows: c.groups })) {
        const name = str(g.name).trim().slice(0, 60) || 'Other', count = whole(g.total) && g.total > 0 ? g.total : 0;
        const prev = groups.get(slug(name));
        groups.set(slug(name), { id: slug(name), name: prev ? prev.name : name, count: (prev ? prev.count : 0) + count, requirement: '' });
      }
      for (const r of rows) {
        const g = groups.get(r.groupId) || { id: r.groupId, name: r.group, count: 0, requirement: '' };
        g.count = Math.max(g.count, rows.filter((x) => x.groupId === r.groupId).length);
        groups.set(r.groupId, g);
      }
      const groupList = [...groups.values()].filter((g) => g.count > 0).sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
      return { rows, groups: groupList, libraryAvailable: true, libraryCount: rows.filter((r) => r.unlocked).length };
    }
    // Help: one page about the portal itself, in the page's own Help format (a small Markdown subset; a link to another page is the only link kind it draws). The editor's own Help pages
    // describe the editor's write features and its local program, which the portal does not have, so they are not shown here.
    const HELP_BODY = [
      '# The Player Portal',
      '',
      'This is a **read-only** view of one character, drawn from a snapshot the server\'s portal keeps. It never changes the game or the save, and it has no buttons that do.',
      '',
      '## What it shows',
      '',
      '- **Character**: the backpack and the other inventories the snapshot holds, and the standing with each faction.',
      '- **Crafting, Research, Building sets, Customizations and Journey**: what this character knows, owns, has unlocked or has started. What it does not have is not listed; the line above each tab says so.',
      '- **Skills and Specialization**: the skills in the data, the points, and how far each of the five specializations has come.',
      '- **Bases and Vehicles**: the character\'s own bases (power, water, containers) and own vehicles.',
      '- **Landsraad**: the houses, their goals and the tiers they pay.',
      '',
      '## How current it is',
      '',
      'The page shows the snapshot as of the time the portal last read the server. It is not live: it changes when the next snapshot is taken.',
      '',
      '## What is left out on purpose',
      '',
      'Anything that would let someone else find the character, such as the character\'s numbers in the game database or its position on the map, is not in the snapshot and so is not here.',
    ].join('\n');
    const help = () => ({ pages: [{ id: 'index', file: 'index.md', title: 'The Player Portal', body: HELP_BODY }] });
    function notesEF(player) {
      const c = customizations(player), n = c.rows.length, k = obj(player.customizations);
      return { customizations: c.libraryAvailable
        ? 'Only the cosmetics this character has unlocked or has waiting are listed' + (n ? ' (' + n.toLocaleString('en-US') + ')' : '') + '. Each set shows how many of its cosmetics the character has, out of all the set holds; the ones it does not have are not in the portal\'s data, so the Not owned view is empty and the sets\' requirements are not shown.' + unnamedNote(rowsOf(k).filter((r) => (str(r.item) || str(r.name)) && (r.status === 'Unlocked' || r.status === 'Pending')), 'cosmetic', 'cosmetics') + (k.truncated === true ? ' The snapshot was cut short, so this is not the whole list.' : '')
        : 'The portal\'s data has no customization record for this character, so nothing is listed. The message below about a missing library describes the data, not the character.' };
    }
    return { customizations, help, notesEF };
  })();

  const SAVE_STATE = () => ({ autoRefill: { waiting: false, why: '' }, blockDetail: '', blockReason: '', changedOnDisk: false, dirty: false, gameCheckError: '', gameMode: 'none', gameProcesses: null,
    held: null, journalOff: '', lastWrite: null, live: true, locationUnconfirmed: false, notesDropped: false, notesProblem: '', path: '', pending: [], readOnly: '', recordNotice: '',
    restored: null, saveBlocked: false, schemaNote: '', writeLogProblem: '' });
  const LAUNCH = () => ({ pending: false, running: false, seconds: 0, secondsLeft: 0 });
  const ABOUT = () => ({ arch: '', build: '', channel: 'hosted', commit: '', date: '', dev: false, label: 'Read-only', line: 'the read-only Player Portal', version: '' });
  // The fill counts of the start-up read serve only the fill buttons, which a read-only page does not draw; the snapshot has no such counts, so they are empty.
  const COUNTS = () => ({ holdingOther: 0, notFull: 0, total: 0, unknown: 0 });

  function build(dataset, extras) {
    const player = obj(obj(dataset).player), observedAt = obj(dataset).observedAt, ids = obj(extras).skillIds;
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
      '/api/catalog/items': groupD.withRewardItems(catalog(player), player),
      '/api/player/research': research(player),
      '/api/player/crafting': crafting(player),
      '/api/player/building-sets': buildingSets(player),
      '/api/player/journey/browse': journey(player),
      '/api/player/tags': [],
      ...basesRoutes(player),
      '/api/vehicles': vehicles(player),
      '/api/landsraad': groupD.landsraad(player, observedAt),
      '/api/player/customizations': groupEF.customizations(player),
      '/api/help': groupEF.help(),
      '/api/player/skills': skillsAnswer(player, ids),
      '/api/player/specs': specsAnswer(player),
      '/api/portal/notes': notes(player, ids),
    };
  }
  win.PortalAdapter = Object.freeze({ build, routeKey });
})(typeof window !== 'undefined' ? window : globalThis);
