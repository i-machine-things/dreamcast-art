# dreamcast-art

Disc art for Dreamcast games and ports, printed on Avery 8960 full-face CD labels.

| Folder | Notes |
|---|---|
| `output` | The disc art, one folder per game. Local only, not in git. |
| `sheets` | Label sheets made with `make-sheet.py`. Local only, not in git. |
| [template](template) | Label sheet layout with dimensions. |
| [docs](docs) | Screenshots for this README. |

The disc art isn't in this repo. Make it with [`make-art.py`](#have-an-agent-make-the-art), or [add your own](#add-a-new-game-by-hand), before you print. These are the discs made so far, as examples:

| Game | Notes |
|---|---|
| sonic-cd | Art starts at 40 mm, so the hub area stays white. |
| jet-grind-radio | Original black, plus a `purple` low-black version. |
| skies-of-arcadia | Two-disc set. No black areas. |
| mortal-kombat-gold | `dragon` version: the red dragon on solid gold. No black. |
| cool-boarders-burrrn | Japanese disc: snow-capped title, redrawn in blues on near-white. No black. |

Each game's art is in `output/GAME/GAME-dreamcast-disc.svg`. The scripts make `output/` if it isn't there. To print, always [make the sheet yourself](#make-a-label-sheet) with `make-sheet.py`.

## Print and apply a label

For the Xerox Phaser 6022, a colour laser printer.

1. **Check the label pack.** It has to say it works in laser printers. Labels made only for inkjets can damage the printer, and toner won't stick to them.
2. **Burn and test the disc first.** A label can't be moved or peeled off safely.
3. **[Make the sheet](#make-a-label-sheet)** with `make-sheet.py`.
4. **Test on plain paper.** Print at 100%, then hold the print behind a label sheet against a light. The colour should run past every label edge by about the same amount. If the size looks wrong, print `template/avery-8960-template.pdf` and measure the 50 mm bar.
5. **Load the label sheet** face up in the tray, with all other paper taken out.
   - Only use whole sheets. Never print on a sheet with a label missing or lifting: it can damage the printer.
   - Never run a sheet through twice. Fill both labels in one go.
6. **Print with these settings:**
   - Media type: **Labels**. This sets the heat that melts the toner on. With "Auto" the toner can rub off.
   - Paper size: Letter. Scaling: none, or 100%.

   Or from a terminal:

   ```
   lp -d Xerox_Phaser_6022 -o media=Letter -o MediaType=Labels -o print-scaling=none sheets/NAME.pdf
   ```

7. **Let it cool for a minute, then rub a dark corner with your thumb.** If toner comes off, turn up the heat for labels on the printer: Menu > Admin Menu > Maintenance Menu > Adjust Fusing Unit > Labels. Go up one step at a time. If the toner looks blistered or blotchy, go down.
8. **Apply the label.** Use a label applicator if you have one. Centre it on the hub, then smooth from the middle outwards.

Keep unused sheets flat in their closed pack. Damp labels print badly and jam.

## Make a label sheet

Run `./make-sheet.py` to open the window:

1. Click a disc. It goes on both labels.
2. For a mixed sheet, click a second disc. It goes on the label with the ring around it. Click a label to move the ring, or drag a disc straight onto a label.
3. Click **Make sheet**. The PDF opens when it's ready.

![The Label sheet tab: the discs on the left, the sheet with Sonic CD and Skies of Arcadia Disc 1 on the right](docs/label-sheet.png)

Or skip the window:

```
./make-sheet.py --list                     # list the discs
./make-sheet.py sonic-cd jet-grind-radio   # first disc goes on top
./make-sheet.py jet-grind-radio-purple     # two copies of one disc
./make-sheet.py skies-of-arcadia           # both discs of a set
```

It always draws from the SVGs, so after editing one, make a new sheet.

The PDF is saved in `sheets/`. Add `-o name.pdf` to save it somewhere else.

To use one disc of a set, name it: `skies-of-arcadia-disc-2`.

Needs Firefox, `python3-numpy` and `python3-pil`. The window also needs `python3-pyside6.qtwidgets`.

## Have an agent make the art

Run `./make-art.py`, or open the **New art** tab in the window. Type the name of the game and click **Make art**. You see the art next to the scan while the agent works on it. The finished disc shows up in the **Label sheet** tab.

![The New art tab near the end of a Jet Grind Radio run: the scan next to the agent's art, with each step in the log below](docs/new-art.png)

Or skip the window, with the name of the game in quotes:

```
./make-art.py "Crazy Taxi"
./make-art.py "Crazy Taxi" "Crazy Taxi 2"     # one after the other
./make-art.py "Crazy Taxi" --scan ~/Pictures/crazy-taxi.jpg    # use this scan, a file or a link
```

An AI agent (Opus 5.5 on high effort) finds a scan, remakes the art and makes the disc SVG in `output/GAME/`. You see each step as it happens. Click **Stop** or press Ctrl+C to stop it.

It doesn't make label sheets. When you're happy with the art, [make the sheet](#make-a-label-sheet) with `make-sheet.py`.

If it can't find a usable scan, it stops and asks you to find one. To give it a scan, drop the picture on the **New art** tab, or type its path or a link in the **Scan** field. Without the window, add `--scan`.

It redraws the art in solid colours. Clear, detailed pictures, like painted art or 3D characters, can be kept as photos, like the Sonic CD panels.

To use less of your plan, pick a smaller model and less effort in the window, or add `--model haiku --effort low`.

It runs without asking for approval, but it can only use the art tools, search the web, read this repo, and edit `work/` and this README. A hook, `tools/agent-guard.py`, checks every command and file it touches, so it stays inside this repo. It can't commit or push, so check the result first.

Its instructions are in [.claude/agents/disc-artist.md](.claude/agents/disc-artist.md). Its working files and logs are in `work/`, which git ignores. Each job starts with an empty `work/`: the files of the job before go to the Trash. The logs stay. If they can't go to the Trash, the job doesn't start, and nothing is deleted. Only one agent can run at a time.

It checks whether the game had an official Dreamcast release, and the note at the bottom of the disc follows from that:

- Official release: "Personal backup copy. Not for resale."
- Fan-made port: "Unofficial fan-made port for Dreamcast. Not produced or licensed by SEGA. Not for resale."

The agent uses two tools that also work by hand: `tools/find-scan.py` and `tools/make-disc.py`. Run either with `--help`. They need `python3-scipy` and `python3-contourpy` as well as the packages above.

## Add a new game by hand

1. Make a folder named after the game in `output/`, such as `output/crazy-taxi/`.
2. Draw the art as a 120 mm square SVG. Sizes are in `template/avery-8960-template.svg`.
   - Run the background to the full 120 mm and in to the 15 mm hole. The script adds the overscan.
   - Keep text, logos and outline rings inside 112 mm.
   - Use black sparingly. Large black areas haven't held well on the labels.
3. Save it as `output/crazy-taxi/crazy-taxi-dreamcast-disc.svg`. For a set, use `crazy-taxi-disc-1-dreamcast-disc.svg` and so on.
4. Make its sheet:

   ```
   ./make-sheet.py crazy-taxi
   ```

5. Add the game to the table at the top.

If a ring has to sit closer to the edge than 112 mm, add `data-label-scale="0.965"` to the opening `<svg>` tag. The script then shrinks the art slightly so the ring isn't cut off.

## Fonts

The SVG text uses Lato, Nimbus Sans, Nimbus Sans Narrow and Noto Sans CJK JP. Titles set by the agent can also use Noto Sans Condensed Black and DejaVu Sans. Without them, the text will look different and so will any sheet made from the SVG.
