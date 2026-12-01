// The character switch: "All characters", then one button per character on each server. It only changes what is shown.
import { h } from "./dom.js";

// `datasets`: [{ id, feed }]. `onPick("all" | datasetId)`. Returns { pick(id) }.
export function buildSwitch(nav, datasets, onPick) {
  const entries = [{ id: "all", label: "All characters" }, ...datasets.map((d) => ({
    id: d.id,
    label: `${d.feed.player.overview.characterName} · ${d.feed.server.name || "Server"}`,
  }))];
  nav.replaceChildren(...entries.map((e) => {
    const b = h("button", { class: "btn cut", type: "button", "aria-pressed": "false", "data-pick": e.id }, e.label);
    b.addEventListener("click", () => onPick(e.id));
    return b;
  }));
  nav.hidden = false; // also with one character, so the All characters view (Currency, Guilds) can be reached
  return {
    pick(id) {
      for (const b of nav.children) b.setAttribute("aria-pressed", String(b.dataset.pick === id));
    },
  };
}
