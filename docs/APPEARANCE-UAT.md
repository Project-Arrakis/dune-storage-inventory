# The Appearance tab: a checklist for a first look

For the operator, with one test character and the hosted portal (the classic page, Appearance tab). Change **one thing in the game at a time**, wait for the portal's next update (open the page, wait a few minutes, reload), and write down what the tab says. The page makes one statement about each thing; this list says what it should be and what is only known from tests so far.

What the portal can and cannot know (docs/PORTAL.md, item 27): it reads the worn items and the hotbar from the Console. The Console strips each item's own stats, so an applied armor variant, a transmog, a swatch, whether the helmet is shown, Eyes of Ibad and the drawn weapon are **not reported**. The expected result for those is that the tab does not change and does not claim anything. A picture is marked "may be out of date" only after a verified change of worn gear.

## Before you start

1. Take the screenshots in the game: the character-select screen (head and shoulders, hooded and unhooded) and the inventory screen (full body, hooded and unhooded, and one with Eyes of Ibad on if you want that view). One weapon in hand for an armed card, if you want one.
2. On your machine, make the folder with `tools/appearance_ingest.py` (deployment page, section 8.10): `add` each picture with `--depicts-from-dataset`, look at it, `approve` it, `prefer` the hood and the display weapon you want as defaults. Copy the folder to the host.
3. Open the page signed in as the test character's player. The Appearance tab should show the hooded pictures first.

## One variable at a time

| # | Change in the game (one thing) | Expect on the tab | Source of the statement |
|---|---|---|---|
| 1 | **Equipped armor:** swap one worn piece for a different item. | After the next update the gear panel lists the new item and the picture says "Your gear has changed since this picture was taken (now worn: ...; no longer worn: ...). The picture may be out of date." Both pictures. The gear's "last read" time moves; the picture's "Captured" time does not. | Console worn-gear rows. Fixture-tested. |
| 1b | Swap it back. | The note goes away. | Fixture-tested. |
| 2 | **Transmog:** apply an appearance override to a worn piece (the item itself stays). | The worn list is unchanged, "Transmog" stays "Not reported", the picture is **not** marked out of date. A new capture is the only way to show it. | The Console does not report it. Expected to be unchanged: confirm it. |
| 3 | **Swatch:** change a piece's colour swatch. | Same as 2 for "Swatch". | The Console does not report it. |
| 4 | **Helmet visibility:** show or hide the helmet in the game. | Same as 2 for "Helmet shown or hidden". The page does not pick the hooded or unhooded picture for you; the Hood buttons are the visitor's choice (the manifest's preference sets the first). | The Console does not report it. |
| 5 | **Eyes of Ibad:** put them on or take them off. | "Eyes of Ibad" stays "Not reported". In the unhooded view the Eyes of Ibad button shows the Eyes of Ibad capture when there is one, else the standard capture with "No capture shows Eyes of Ibad here, so the standard eyes are shown." The hooded view is unchanged either way. | A portal preference, not game state. |
| 6 | **Two weapons already in the hotbar:** switch which one you hold, then (separately) swap their hotbar slots. | Switching what you hold changes nothing on the tab (the Console does not say which is drawn); the gear panel lists both under "Hotbar weapons (loadout options)". Swapping slots changes their order, and the default display weapon (the first one) if you have not preferred one. Choosing the other weapon in "Display weapon" shows the armed card for it if you added one, else empty hands with a note. | Hotbar rows from the Console. The weapon is never described as drawn. |
| 7 | **Hotbar contents:** remove a weapon from the hotbar that has an armed picture. | The picture says "The weapon in this picture is no longer in your hotbar." | Fixture-tested. |
| 8 | **Backpack:** move any item in or out of the backpack. | Nothing on the tab changes and no picture is marked out of date. | Fixture-tested. |

## Other checks

- **Empty state:** a character with no folder shows "No picture of this character yet" and the gear.
- **Replace a capture:** `add` a new picture of the same view, hood, eyes and weapon, look at it, `approve` it, copy the folder. The new picture shows, the old one is gone, the game is untouched.
- **Outage:** stop the collector for longer than a refresh. The tab keeps the last gear with its age ("Gear last read ... ago"). If the collector runs but the Console fails, the tab says the latest update could not read the gear.
- **Delete my data:** unlinking removes the pictures with the dataset (the capture folder disappears from the host).
- **Phone and desktop:** both pictures fit the screen, the buttons are reachable by keyboard, the focus ring shows, and the pictures have a name for a screen reader.

## What was and was not seen live

Record here what you saw: each row above, the date, the commit deployed, and "matches" or what differed. Rows 2 to 5 are expected **not** to change anything; a row that does change the tab is a finding.
