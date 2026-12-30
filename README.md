# Droid Tracker

Reads your Fortnite Droid Tycoon screen and shows your droids, income per section, suggested swaps and rebirth progress.

A fan-made tool for Windows. Not made or approved by Epic Games, Lucasfilm or Disney.

## Set up

1. Install [Python 3.10](https://www.python.org/downloads/) or newer and tick "Add Python to PATH".
2. Download this project and run `Start Droid Tracker.bat`. The first time it installs what it needs. The dashboard opens at http://127.0.0.1:8765.
3. After that you can start it without a window: double-click `Droid Tracker.pyw`, or make a shortcut to it with `.venv\Scripts\pythonw.exe` and the icon in `droidtracker/droid.ico`. If the app is already running, this only opens its page. Stop the app under Settings.

## How it works

- Set Fortnite to **Windowed Fullscreen**, in English, at a 16:9 resolution.
- **Build your list**: press **More**, then **Start list over**, go back to the game, walk through your base (up to 2 minutes), then open the panels of your lounge droids. Pictures are kept in memory only until they are read.
- **After that it updates itself** while you play. It recognises a droid by the exact income over its head, and knows it is at work by the credit pile under that number. Iconic droids earn a share of everything else, so their numbers show what your whole base earns. The top of the page says how many of your droids at work it knows; walk past the others, or open their panels.
- **Swaps**: open the panel of the droid you take out and of the one you put in, as you do anyway. The app follows who went where, also when the old one moves on to another slot, and sees that a second Kyber droid you activate is a twin.
- **The books**: a full base earns exactly what its droids earn together. After each change the app checks that sum to the last digits. If it is off, it looks for the one twin, resting droid or departed droid that explains it, and changes nothing when more than one answer fits. Iconic numbers show enough digits for this until your base earns about 6.67M/s before multipliers; after that only bigger differences show.
- **Easy on the game**: one thread, below the game's priority, reads the screen, with quick looks at droids while you move and a full look when you stop, open a menu, or every 6 seconds. It reads on the graphics card (through DirectML, any make): about 0.25 s per look instead of 1 s on the processor, and gentler on the frame rate in a test on an RTX 3080. Without a fitting card it uses one processor core and takes a full look every 12 seconds; `--processor` forces that. If you installed the app before this was added, close it and run `.venv\Scripts\python -m pip install --force-reinstall --no-deps onnxruntime-directml==1.23.0` once.
- **Tabs**: **Now** (what to change, your next rebirth, what to save or sell), **My base** (map, droids at work, lounge, upgrades, stations), **Goals** (droids to get, rebirths, Nova Shop), **Collection** (Droidex, Fusion, Flawless) and **Reference** (droid chart, guide). The gear opens the settings. Events, alerts and your main numbers stay in view above them, and **More** holds the buttons you rarely need: record a walk, visiting a base, pause and start over.
- **Events**: the top of the page shows the event going on, how long it lasts, its boost, and what your multiplier drops to when it ends.
- **Droids to get**: every droid the rebirths up to 20 ask for, with its price, the upgrade chips it takes and the chips you have.
- **Scan and decide** (top of the page): press it and the app looks at the game right away and says what to do with what it sees: a droid whose panel is open, a droid on the conveyor, the blueprint in your hands, or a droid at work in front of you. If the page covers the game, go back to it; the scan waits up to 2 minutes, a short note sounds when it is done, and until then you get the answer for the droid you opened last.
- **Arrival alert**: a sound and a note on the page when one of those droids passes on the conveyor while it is on your screen. Switch it off under Droids to get.
- **Droid chart**: every droid by rarity with its price, income per version and a value rating from S to D; the ones you have are outlined.
- **Worth upgrading** (My base, Upgrades, and dashed cells in the Droid chart): resting droids and blueprints that would beat your weakest droid at work after an upgrade, with the chips it takes. The game never lists your blueprints, so the app notes the ones you carry; add or remove them by hand if needed.
- **Scrap station** (My base, Stations): its level, the hits to the next one, and what a hit pays.
- **Droidex**: press Scan my Droidex and go through its pages in the game; a short note sounds when a page is read. It keeps the game's counts and which droids you collected or miss. The game shows no names for missing droids, so the app works them out from their place, their fusion symbol and the droids it saw in your base.
- **Fusion**: the fusion droids you never made, going by your Droidex scan, with the steps and price for each and the easiest on top; pick a version to see what you miss in that one. Below that, all 28 recipes with the droids of yours that would go in, what you still miss, and which you can make now. Recipes come from the guide at dubtrackr.win; 17 of them were checked against a second guide.
- **Super rebirth advice** counts the upgrade chips a rebirth takes as well as its credits, at the pace you really earn both, and lists ways to need fewer chips: check your lounge, buy a higher version, or fuse three alike.
- **Your rebirths** (Goals): your rank, super rebirths, when you did each rebirth and how long it took, and earlier runs. Rebirth advice counts a fusion droid for each droid in its recipe.
- **Flawless droids** (Collection): which droids you once crafted as Flawless, what they add, the paints, and the chance per version. The app reads new ones from the game's own message; mark older ones by hand.
- **Guide**: what the rarities, versions, droid types and the game's terms mean, with a search box.
- **When your base changes**: open the panel of any droid you move and the app follows. If its income stops matching the list, the app names the few droids that may have moved, so you only open those panels.
- **Following your buttons** (the gear): as a droid's panel closes, the app looks where the mouse is to guess which button you pressed. It goes by a button only after three guesses proved right. It reads no clicks or keys.
- **Bell** (top right): the few things worth changing soon, such as an empty slot, a swap worth 1% or more, a droid your next rebirth is waiting for, or a full lounge. Red means do it now. Hide a row and it stays away until the advice changes.
- **Droids you can sell**: resting droids you have a better or identical copy of, and those no coming rebirth needs and that earn no more than what is at work.
- **Droids to save**: the droids you own that your next five rebirths need, marked with a star everywhere. Open one in your lounge and the app sounds a warning and shows a note, so you don't sell it.
- **Lounge**: says for each resting droid whether to put it to work, keep it, check it or that it is safe to sell. It looks five rebirths ahead, and only says safe to sell when every droid at work in that section is on your list.
- **Map** (My base): every area of your base with its droids and income. Numbered gold markers and lines show where a suggested droid goes, and which droids the next rebirth needs. **Picture** draws your base with every droid on a lit pad in the colour of its version; click one for its card. All drawings are original and made for this app; a droid's figure follows its name and type, so it only roughly matches the game. **List** shows the same as text. Press **Move things** to put areas and droids where they really stand.
- **Your base or someone else's**: the app knows yours by your droids' numbers. Where three or more droids at work are not yours, or two Iconics show another base's total, it says so at the top of the page and leaves your list alone. Press **I'm visiting a base** under **More**, or **This is my base** if it is wrong. Opening the panel of a droid at work or in your lounge also tells it you are home.
- **Check one area again**: press **Rescan** next to a section, the lounge, the rebirth screen or the Nova Shop, then open the panels or screen it asks for. It lists what it did not see, and only removes what you confirm.
- Spares earn nothing, so that check can't cover them. Open their panels now and then, and remove any you sold.
- **Protocol droids** multiply the credits of one section (or speed up crafting). The size is read from their panels; the section is set on the dashboard, under "Protocol droids".
- **Upgrade chip station**: the droid in it earns no credits. Its chips a minute depend on rarity and version only. My base, Stations lists your best droids for it and what each would cost you in income.
- **Super rebirth**: the card weighs crystals per hour. Fill in the hours of your current run once; the app counts on from there. After a super rebirth it starts a new list by itself and keeps the old one in a file ending in `_before_super_rebirth.json`. Payouts per rank come from allthings.how and match the game's own screen at rank 17.
- It only takes pictures of the Fortnite window while that is in front, or fully visible with no other window over it. Pictures are never saved or sent anywhere. It does not touch the game's process or send input.
- Epic has not said whether passive screen readers are allowed, so using it is your call.
- Your list is saved in `my_droids.json`.

## Data and tests

Droid data is in `droidtracker/data`, collected from fan guides (December 2026). Incomes read from your screen replace it. Upgrade chip prices and scrap pay come from the guides at dubtrackr.win/droidex. The prices seen in the game match; scrap pay was only confirmed at low station levels, so larger amounts are estimates.

Check a saved screenshot: `.venv\Scripts\python -m droidtracker --image shot.png`
Tests: `.venv\Scripts\python -m pip install pytest`, then `.venv\Scripts\python -m pytest`

## License

The code is under the [MIT license](LICENSE): use it, change it and share it, as long as you keep the license text with it. Game names and droid data belong to their owners.
