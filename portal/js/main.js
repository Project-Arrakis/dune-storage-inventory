// Wiring. The page reads the profile and the datasets it names from this same server (js/load.js) and makes no other
// request; nothing here sends anything anywhere. `#sample` shows the invented sample data that ships with the page.
import { replace } from "./dom.js";
import { renderSummary, renderAllSummary } from "./summary.js";
import { buildTabs, CHARACTER_TABS, ALL_TABS } from "./tabs.js";
import { buildSwitch } from "./switch.js";
import { renderCurrency, renderGuilds } from "./views.js";
import { renderLandsraad } from "./board.js";
import { renderStorage } from "./storeview.js";
import { setGo } from "./nav.js";
import { renderSkills } from "./skillview.js";
import { renderAppearance } from "./appearanceview.js";
import { renderInventory, renderReputation } from "./carriedview.js";
import { renderCrafting, renderBuildingSets, renderResearch, renderJourney } from "./knownview.js";
import { renderBases, renderVehicles, renderSpecializations, renderMarket, renderServer, renderActivity, renderLiveMap } from "./charviews.js";
import { loadAll, readSync } from "./load.js";
import { createSync } from "./sync.js";
import { ago, isOld, stamp } from "./format.js";
import { register, setHidden, namesHidden, maskText } from "./names.js";

const $ = (id) => document.getElementById(id);
const sample = location.hash === "#sample";
const base = sample ? "sample/" : "data/"; // the folder this page reads, at its own address
let datasets = [], tabs = null, picker = null, current = null;

function snapshot(iso, prefix) {
  const pill = $("snapshot-pill");
  pill.dataset.age = isOld(iso) ? "old" : "fresh"; // the word changes with the colour, so colour is never the only signal
  $("snapshot-text").textContent = `${isOld(iso) ? "Old snapshot" : prefix} ${stamp(iso)}, ${ago(iso)}`;
}

function show(id, tab, focus = true) {
  current = id;
  picker.pick(id);
  const one = datasets.find((d) => d.id === id);
  let announce;
  if (one) {
    const { feed } = one, name = feed.player.overview.characterName || "Unknown player";
    document.title = maskText(`${name} | Player Portal`);
    $("server-label").textContent = feed.server.name || "Server";
    $("character-name").textContent = name;
    if (Number.isFinite(Date.parse(feed.observedAt))) snapshot(feed.observedAt, "Snapshot");
    else $("snapshot-text").textContent = "Snapshot time not reported";
    const drawn = { landsraad: renderLandsraad, inventory: renderInventory, reputation: renderReputation, crafting: renderCrafting, research: renderResearch, sets: renderBuildingSets, journey: renderJourney, market: renderMarket, server: renderServer, activity: renderActivity, map: renderLiveMap, guild: (f) => renderGuilds([{ feed: f }], true), bases: renderBases, vehicles: renderVehicles, storage: renderStorage, skills: renderSkills, specializations: renderSpecializations,
      appearance: (f) => renderAppearance(f, id, !sample, base) };
    setGo((t) => tabs.select(t, true)); // a link on one tab opens another (nav.js); set before the tabs are built, they register what they do when linked to
    tabs = buildTabs($("tablist"), $("panels"), CHARACTER_TABS.map((t) => (drawn[t.id] ? { ...t, render: () => drawn[t.id](feed) } : t)));
    replace($("summary"), renderSummary(feed, (t) => tabs.select(t, true)));
    announce = `Showing ${name}, ${feed.server.name || "Server"}`;
  } else {
    document.title = "All characters | Player Portal";
    $("server-label").textContent = "All servers";
    $("character-name").textContent = "All characters";
    const times = datasets.map((d) => Date.parse(d.feed.observedAt)).filter(Number.isFinite);
    if (times.length) snapshot(new Date(Math.min(...times)).toISOString(), "Oldest snapshot");
    else $("snapshot-text").textContent = "Snapshot time not reported";
    const views = { currency: renderCurrency, guilds: renderGuilds };
    tabs = buildTabs($("tablist"), $("panels"), ALL_TABS.map((t) => ({ ...t, render: () => views[t.id](datasets) })));
    replace($("summary"), renderAllSummary(datasets, (dataset, t) => show(dataset, t)));
    announce = "Showing all characters";
  }
  $("live").textContent = announce; // the view changes silently otherwise
  if (tab) tabs.select(tab, focus);
}

// The names switch is for screenshots: on, the names in view are replaced in place; off, everything is drawn again
// from the datasets, so no real name has to be kept while they are hidden.
function redraw() {
  const tab = document.querySelector("[role=tab][aria-selected=true]")?.dataset.tab;
  picker = buildSwitch($("switch"), datasets, (id) => show(id));
  show(current, tab, false);
}

// The update banner (issue 104): on the hosted portal the profile can say a newer snapshot is being made. Shows the newer data when asked.
const sync = createSync({
  host: $("sync-banner"),
  read: () => readSync(base),
  say: (text) => { $("live").textContent = text; },
  focus: () => document.querySelector("[role=tab][aria-selected=true]")?.focus(), // the button that was pressed is gone: focus goes to the open tab
  async reload() {
    const who = (d) => (d ? `${d.feed.player.overview.characterName}\u0000${d.feed.server.name}` : null); // ids are by position in the profile: the character is found again by name
    const was = current === "all" ? null : who(datasets.find((d) => d.id === current));
    const loaded = await loadAll(base);
    if (!loaded.datasets.length) throw new Error("no data");
    datasets = loaded.datasets;
    register(datasets);
    const same = was === null ? null : datasets.find((d) => who(d) === was);
    current = datasets.length === 1 ? datasets[0].id : was === null || !same ? "all" : same.id;
    picker = buildSwitch($("switch"), datasets, (id) => show(id));
    // read after the wait: the person may have moved to another tab or character meanwhile; a tab the new view does not have is not asked for
    const tab = document.querySelector("[role=tab][aria-selected=true]")?.dataset.tab;
    show(current, (current === "all" ? ALL_TABS : CHARACTER_TABS).some((t) => t.id === tab) ? tab : undefined, false);
    readNotice(loaded);
    $("live").textContent = was !== null && !same ? "Showing the new data. The character you were looking at is no longer listed, so all characters are shown." : "Showing the new data.";
    return loaded;
  },
});

// The line about datasets that could not be read; drawn again for new data, so it is never stale.
function readNotice(loaded) {
  const failed = loaded.failed.length > 0;
  $("read-notice").textContent = failed ? `${loaded.failed.length} of ${loaded.total} characters could not be read (${loaded.failed.join(", ")}). Run python tools/fetch_servers.py again.` : "";
  $("read-notice").hidden = !failed;
}

function empty(message, isError) {
  $("loading").hidden = true;
  $("empty").hidden = false;
  $("empty-none").hidden = isError;
  $("load-error").textContent = isError ? message : "";
}

async function start() {
  $("loading").hidden = false;
  let loaded;
  try {
    loaded = await loadAll(base);
  } catch (e) {
    return e.missing && !sample ? empty("", false) : empty(sample ? "The sample data could not be loaded." : `Your data was found but could not be read: ${e.message}`, true);
  }
  datasets = loaded.datasets;
  if (!datasets.length) return empty("Your data was found but none of it could be read. Run python tools/fetch_servers.py again.", true);
  readNotice(loaded);
  picker = buildSwitch($("switch"), datasets, (id) => show(id));
  register(datasets);
  const hide = $("hide-names");
  hide.hidden = false;
  hide.addEventListener("click", () => {
    setHidden(!namesHidden(), document.body, redraw);
    hide.setAttribute("aria-pressed", String(namesHidden()));
  });
  $("snapshot-pill").hidden = false;
  $("sample-pill").hidden = !sample;
  $("loading").hidden = true;
  $("viewer").hidden = false;
  show(datasets.length > 1 ? "all" : datasets[0].id);
  sync.begin(loaded.sync);
}

// The sample link only changes the address, so the page starts over. (Focus returns to the top; that is fine here.)
window.addEventListener("hashchange", () => location.reload());
start();
