// The Server tab for one character. Pure functions, no DOM. A portal feed gives the state, the message of the day, the
// restart schedule and the transfer rules; a console gives the state, the population and the maps that are up. What a
// source does not carry stays null (never false or 0), so the tab can say "Not reported" or "Not available".
import { kind } from "./character.js";

const num = (v) => ((typeof v === "number" || (typeof v === "string" && v.trim() !== "")) && Number.isFinite(Number(v)) && Number(v) >= 0 ? Number(v) : null);
const text = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");
const flag = (v) => (typeof v === "boolean" ? v : null);
const obj = (v) => (v && typeof v === "object" && !Array.isArray(v) ? v : null);

export function server(player, serverName) {
  const info = obj(player.serverInfo);
  if (!info) return null;
  const st = obj(info.status), motd = obj(info.messageOfTheDay), restart = obj(info.restart), tr = obj(info.transfers);
  const running = st ? flag(st.running) : null, ready = st ? flag(st.ready) : null;
  const overall = st ? kind(text(st.overall)) : "";
  const state = overall || (running === false ? "Stopped" : running === true && ready === true ? "Ready" : running === true && ready === false ? "Starting" : "");
  const maps = (st && Array.isArray(st.maps) ? st.maps : []).filter((m) => obj(m) && text(m.name))
    .map((m) => ({ name: kind(text(m.name)), status: kind(text(m.status)), uptime: text(m.uptime) }));
  const message = motd ? text(motd.message) : "";
  return {
    name: text(info.name) || text(serverName),
    state, players: st ? num(st.playersOnline) : null, capacity: st ? num(st.capacity) : null,
    region: st ? text(st.region) : "", mode: st ? text(st.mode) : "", version: st ? text(st.version) : "", sietches: st ? num(st.sietches) : null,
    maps,
    motd: motd && flag(motd.enabled) === true && (message || text(motd.title)) ? { title: text(motd.title), message, cut: motd.messageCut === true } : null,
    motdOff: motd ? flag(motd.enabled) === false : false,
    restart: restart ? { enabled: flag(restart.enabled), at: text(restart.localTime), notify: num(restart.notifyMinutes) } : null,
    transfers: tr ? {
      outgoing: flag(tr.outgoingAllowed), incoming: text(tr.incomingPolicy), freeFrom: flag(tr.freeFrom), freeTo: flag(tr.freeTo),
      world: flag(tr.worldClosed) === true ? "Closed" : flag(tr.worldClosingSoon) === true ? "Closing soon" : flag(tr.worldClosed) === false ? "Open" : "",
    } : null,
  };
}
