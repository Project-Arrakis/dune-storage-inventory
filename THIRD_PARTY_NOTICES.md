# Third-party notices

## Dune Docker Console (Dune Awakening Self-Host Docker)

The color themes in `tools/themes.json` were exported from its theme engine, and the look and
spacing of `tools/page_template.html` follow its stylesheet. No images, icons or fonts are copied.

The hosted portal's theme manager (`portal/js/themepicker.js`) uses the same themes: `tools/build_portal_themes.py`
maps the colours in `tools/themes.json` onto the portal's own colour names and writes
`portal/css/themes.css` and `portal/js/themetable.js`. The picker shows the credit line
"Colour themes and styling from Dune Docker Console, (c) 2026 RedBlink, MIT licence." The colour values
from the community wiki (next section) reach the portal only through these themes, and the same
statement applies to them.

The item names in `tools/item_names.json` are the game's display names of item template ids, taken from the console's item table
(`runtime/data/admin-items.json`) and from the newer copy of that same table that Tau (tabr-tau, `internal/catalog/items.json`) carries; a few hand-written names are marked as such in `tools/build_portal_item_names.py`, which turns them into `portal/js/itemnames.js`, and the portal shows them
where an item is named (Storage, Landsraad rewards). No pictures are involved. The same MIT licence and notice apply.

The region names and the marker table in `tools/hagga_regions.json` (the twelve Hagga Basin region names, keyed by the region number that the game's fixed world map markers carry, and the position and region number of each of those markers) come from the same console's `runtime/data/hagga-regions.json` and from the game's marker table; Tau (tabr-tau, `kit/gamedata/regions`) carries the same names. `tools/regions.py` gives a position the region of the nearest marker, as the console labels its vehicles and Tau labels places. Facts of the game's map only; no pictures. The same MIT licence and notice apply.

```
MIT License

Copyright (c) 2026 RedBlink

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

The console's `NOTICE` file reads as follows. The file path it mentions is in the console's
repository, not in this one.

```
Dune Awakening Self-Host Docker

Original project by RedBlink.

This is an unofficial community project. It is not affiliated with,
endorsed by, sponsored by, or supported by Funcom.

Dune: Awakening, DUNE, Funcom, Legendary, and related names, logos,
characters, and marks are property of their respective owners.

This project does not grant any rights to Funcom, Legendary, or DUNE
intellectual property. Users are responsible for following Funcom's
applicable terms, EULA, rules, and self-hosting requirements.

Do not redistribute Funcom game files, Docker image tarballs, tokens,
secrets, or proprietary assets with this project.

Please keep the LICENSE and NOTICE files intact when redistributing or
modifying this project.

Catalog image credits and the separate license for generated wiki-derived
swatch previews are recorded in console/web/public/images/items/ATTRIBUTION.md.
```

## Color values from the community wiki

The themes in the groups "Houses" and "Outfits and dyes" are derived from armor dye color values.
According to the console's source (`console/web/src/themes/houseSwatches.ts` and
`docs/console/themes.md`), the console took them, color values only, from the data module of the
Dune: Awakening Community Wiki, `https://awakening.wiki/Module:Swatches/data`.

What the console's repository states about licenses:

- `docs/console/themes.md` says that the wiki's text is licensed CC BY-NC-SA 4.0.
- `console/web/public/images/items/ATTRIBUTION.md` credits the wiki's contributors for the palette
  information behind the console's swatch preview images, and licenses those images under
  [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). Those images are not
  included here.
- Neither of those files, nor `houseSwatches.ts`, states a license for the color values themselves.

## Item pictures (`art/items/`)

The small item pictures the inventory page shows are pictures of Dune: Awakening items, shrunk to 48 x 48 pixels: the item icons that the
Dune Docker Console ships (source "shipped"), a few taken from textures extracted from the game's files ("extracted"), and the shared
texture the game names for an item that has no icon of its own ("generic-fallback"; one such picture can stand for many items).
They are Dune: Awakening artwork and belong to their rights holders, including Funcom; they are included here for the
unofficial fan tool and are not relicensed. `art/items/manifest.json` lists every picture with its item id, its source, where it
came from, and the SHA-256 of the source file and of the file in this folder (`python tools/item_pictures.py verify` checks them).
The pictures are chosen from the Console's item-art manifest (`console/web/public/images/items/art-manifest.json`, version 2), and
each file is checked against it while the set is built: its file hash and its pixel hash (over width, height and the raw RGBA pixels)
are recomputed and must match. Whether a picture is the same as the game's own texture is claimed only where that manifest says so:
`art/items/manifest.json` records, for each one, the game texture named, the comparison the Console's manifest gives (identical where
the pixel hashes are equal, within 1 per channel, or differing, with the largest per-channel difference and the reason it gives), and
that there is no game picture to compare with for a generic fallback.
The Console's generated palette-preview swatch tiles are licensed CC BY-NC-SA 4.0 and are not used here. No picture comes from
any third-party companion app.

## The editor's page code and design module (`portal/vendor/tau`, `portal/vendor/design`)

The hosted portal runs the page code of the editor (Tau, https://github.com/Project-Arrakis/tabr-tau, MIT licence, copyright (c) 2026
Project Arrakis contributors) read-only. The files are copied unchanged, at one pinned commit, into `portal/vendor/tau` (the editor's
`internal/web/static/`), `portal/vendor/design` (its design module, which has its own notice for the Dune Rise typeface, under the SIL
Open Font License 1.1, and for the colour values it follows, under the MIT licence) and `portal/vendor/notices` (the editor's licence
and art notice). `portal/vendor/MANIFEST.json` lists every vendored file with its size, SHA-256 and source path, the pinned commit and
the design tag; `portal/vendor/README.md` says how the copy is made and checked (`python tools/vendor_tau.py check`, run in CI). The
vendored files are never edited here.

The vendored pictures are Dune: Awakening artwork that belongs to Funcom. They are not covered by the MIT licence and this project does
not license them; they are used only where the editor's art notice offers them for a read-only viewer: the item, row, skill, research
and house pictures, the Water Discipline glyph, the Landsraad and Specialization art (not its two contributor-cloth pictures), and two map pictures, `arrakeen.png` and `harko-village.png`, which are the editor's own renders of game
data. Not copied: `hagga-basin.png` and `deep-desert.png` (the editor holds them back from hosted use until they are replaced by renders
of game data), the other map picture and the map marker pictures, and the category icons. The new portal page also shows two things from the same vendored item pictures, with no file added: the Landsraad reward pictures in a tier's tooltip (each reward's
address answers with the item picture of that item) and a picture for each kind of base container in Bases > Inventory (the picture of the building's item, such as a storage container, a
refinery or a fabricator; a kind with no picture of its own shows none). These two uses are not covered by the editor's art notice, which offers the item pictures for inventory and list rows
and marks its Landsraad item folder "not offered until confirmed"; they rest on the operator's decision of 2026-12-02 (`docs/HOSTED-PORTAL-DECISIONS.md`): textures exported from the
installed game may be shown to signed-in players, as files shown only, and removed on request. No separate art manifest exists yet, because no picture file is added; the first change that adds one
brings it with it. The editor's art notice is copied as
`portal/vendor/notices/tau-art-notice.md`; its entry for each picture folder is the one that applies, and a picture is removed on request. This project is unofficial and not affiliated with or endorsed by Funcom.

## Dune: Awakening

This is an unofficial fan tool. It is not affiliated with or endorsed by Funcom or Legendary.
Dune: Awakening, DUNE and related names are the property of their owners.

## Portal pictures (`portal/img/`)

The portal shows small pictures of Dune: Awakening things, the five specialization paths, the vehicle types, the 25 Landsraad houses, the 15 decrees and the five skill schools. They are taken from the Dune Docker Console's picture set; this project does not claim they are the game's own texture and does not relicense them. `portal/img/manifest.json` lists, per file, the source file and its hashes and what was measured against the extracted game texture (or that nothing was available to compare with). The Console's generated swatch tiles (CC BY-NC-SA 4.0) are not used. No picture from gaming.tools or any companion app is used.

The five skill school pictures (`portal/img/school/`) are the Console's category icons (`console/web/public/assets/dune/<school>_icon.png`), copied by `tools/portal_pictures.py` with the same manifest record as the other pictures. `portal/js/reference.js` holds two small closed tables: the names and effect lines of the Landsraad decrees, which are the English text of the game's decree table as Tau's `decree-names.json` carries it (game build 26983797), and the specialization line each house raises, from a public community tracker (a reference mapping; the save holds no such link). Neither is a field of the data.

## Tools that are installed or called, not shipped

Nothing from these is copied into this repository or included in any page or release.

- **Playwright for Python** (`playwright`, pinned in `requirements.txt`; Apache-2.0 licence, copyright Microsoft Corporation). The browser-automation package used by the feed tools (`tools/fetch_feed.py`, `tools/fetch_servers.py`) and by the real-browser page tests. It downloads its own browser builds when they are installed; those carry their own licences.
- **age** (https://github.com/FiloSottile/age; BSD-3-Clause licence, copyright The age Authors). The external encryption program the hosted collector needs: `tools/encrypt_console_key.py` hands the console key to the `age` command, and the collector decrypts it with the same program. It is installed on the operator's machines and is not part of this repository.

## Development dependency of the portal tests (not shipped)

`portal/package.json` lists one development dependency, `linkedom` (ISC licence), with its five dependencies (`css-select`, `cssomnom`, `html-escaper`, `htmlparser2`, `uhyphen` and what they need; licences ISC, MIT, BSD-2-Clause and Apache-2.0), fixed by `portal/package-lock.json`. They are installed with `npm ci --ignore-scripts` to parse the shell page's markup in the tests. Nothing from them is copied into this repository, served by the hosted server, or included in any page or release; the hosted server serves only the files its manifests list.
