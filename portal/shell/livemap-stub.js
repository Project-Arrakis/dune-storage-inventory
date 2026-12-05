// A stand-in for the editor's Saved map view. The editor's main script names the view when it draws a tab, but in read-only mode the Saved map is not a tab of the page
// (it is not in the tab list), so the view is never drawn. The name has to exist, and nothing else of the map code is loaded: its pictures are not offered for the hosted use.
(function (win) {
  'use strict';
  win.liveMapView = async function liveMapView() { /* never drawn in read-only mode */ };
  win.liveMapLeft = function liveMapLeft() { /* nothing to leave */ };
})(window);
