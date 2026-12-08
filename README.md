# dreamcast-art

Disc art for Dreamcast games and ports, printed on Avery 8960 full-face CD labels.

| Folder | Notes |
|---|---|
| [sonic-cd](sonic-cd) | Art starts at 40 mm, so the hub area stays white. |
| [jet-grind-radio](jet-grind-radio) | Original black, plus a `purple` low-black version. |
| [skies-of-arcadia](skies-of-arcadia) | Disc 1 and Disc 2 on one sheet. No black areas. |
| [mortal-kombat-gold](mortal-kombat-gold) | `dragon` version: the red dragon on solid gold. Also Kung Lao, Kitana and Baraka in gold tones. No black in either. |
| `sheets` | Mixed sheets made with `make-sheet.py`. Local only, not in git. |
| [template](template) | Label sheet layout with dimensions. |

Each game folder has:

- `*-avery-8960.pdf`: ready-to-print label sheet, two labels on US Letter.
- `*-disc-600dpi.png`: the disc art alone, 120 mm at 600 dpi.
- `*-disc.svg`: editable version.

## Print and apply a label

For the Xerox Phaser 6022, a colour laser printer.

1. **Check the label pack.** It has to say it works in laser printers. Labels made only for inkjets can damage the printer, and toner won't stick to them.
2. **Burn and test the disc first.** A label can't be moved or peeled off safely.
3. **Pick the sheet.**
   - Same game twice, or a two-disc set: use the PDF in the game's folder.
   - Two different games: make a mixed sheet (next section).
4. **Test on plain paper.** Print at 100%, then hold the print behind a label sheet against a light. The colour should run past every label edge by about the same amount. If the size looks wrong, print `template/avery-8960-template.pdf` and measure the 50 mm bar.
5. **Load the label sheet** face up in the tray, with all other paper taken out.
   - Only use whole sheets. Never print on a sheet with a label missing or lifting: it can damage the printer.
   - Never run a sheet through twice. Fill both labels in one go.
6. **Print with these settings:**
   - Media type: **Labels**. This sets the heat that melts the toner on. With "Auto" the toner can rub off.
   - Paper size: Letter. Scaling: none, or 100%.

   Or from a terminal:

   ```
   lp -d Xerox_Phaser_6022 -o media=Letter -o MediaType=Labels -o print-scaling=none sheet.pdf
   ```

7. **Let it cool for a minute, then rub a dark corner with your thumb.** If toner comes off, turn up the heat for labels on the printer: Menu > Admin Menu > Maintenance Menu > Adjust Fusing Unit > Labels. Go up one step at a time. If the toner looks blistered or blotchy, go down.
8. **Apply the label.** Use a label applicator if you have one. Centre it on the hub, then smooth from the middle outwards.

Keep unused sheets flat in their closed pack. Damp labels print badly and jam.

## Make a mixed sheet

Run these from this folder:

```
./make-sheet.py                            # list the discs
./make-sheet.py sonic-cd jet-grind-radio   # first disc goes on top
./make-sheet.py jet-grind-radio-purple     # two copies of one disc
./make-sheet.py skies-of-arcadia           # both discs of a set
```

It always draws from the SVGs. The PDF and PNG in a game's folder don't update by themselves, so after editing an SVG, make a new sheet.

The PDF is saved in `sheets/`. Add `-o name.pdf` to save it somewhere else.

To use one disc of a set, name it: `skies-of-arcadia-disc-2`.

Needs Firefox, `python3-numpy` and `python3-pil`.

## Have an agent make the art

Run this from this folder, with the name of the game in quotes:

```
./make-art.py "Crazy Taxi"
./make-art.py "Crazy Taxi" "Crazy Taxi 2"     # one after the other
```

An AI agent (Opus 5.5 on high effort) finds a scan, remakes the art and makes the SVG, PNG and label PDF in the game's folder. You see each step as it happens. Press Ctrl+C to stop it.

It picks one of three ways to make the art:

- **Solid colours:** logos, lettering and cartoon art are redrawn as clean shapes.
- **Photo:** painted pictures, 3D characters and faces are kept from the scan and cleaned up, like the Sonic CD panels. Everything around them is redrawn.
- **Simplified:** if the art can't be recreated well, it makes a simpler disc in the same spirit, like the Mortal Kombat Gold dragon.

To use less of your plan, pick a smaller model: `--model haiku --effort low`.

It runs without asking for approval, but it can only use the art tools, search the web, read this repo, and edit `work/` and this README. It can't commit or push, so check the result first.

Its instructions are in [.claude/agents/disc-artist.md](.claude/agents/disc-artist.md). Its working files and logs are in `work/`, which git ignores.

It checks whether the game had an official Dreamcast release, and the note at the bottom of the disc follows from that:

- Official release: "Personal backup copy. Not for resale."
- Fan-made port: "Unofficial fan-made port for Dreamcast. Not produced or licensed by SEGA. Not for resale."

The agent uses two tools that also work by hand: `tools/find-scan.py` and `tools/make-disc.py`. Run either with `--help`. They need `python3-scipy` and `python3-contourpy` as well as the packages above.

## Add a new game by hand

1. Make a folder named after the game, such as `crazy-taxi/`.
2. Draw the art as a 120 mm square SVG. Sizes are in `template/avery-8960-template.pdf`.
   - Run the background to the full 120 mm and in to the 15 mm hole. The script adds the overscan.
   - Keep text, logos and outline rings inside 112 mm.
   - Use black sparingly. Large black areas haven't held well on the labels.
3. Save it as `crazy-taxi/crazy-taxi-dreamcast-disc.svg`. For a set, use `crazy-taxi-disc-1-dreamcast-disc.svg` and so on.
4. Make its sheet:

   ```
   ./make-sheet.py crazy-taxi -o crazy-taxi/crazy-taxi-avery-8960.pdf
   ```

   For a two-disc set, name both discs:

   ```
   ./make-sheet.py crazy-taxi-disc-1 crazy-taxi-disc-2 -o crazy-taxi/crazy-taxi-avery-8960.pdf
   ```

5. Add the game to the table at the top, then commit.

If a ring has to sit closer to the edge than 112 mm, add `data-label-scale="0.965"` to the opening `<svg>` tag. The script then shrinks the art slightly so the ring isn't cut off.

## Fonts

The SVG text uses Lato, Nimbus Sans, Nimbus Sans Narrow and Noto Sans CJK JP. Titles set by the agent can also use Noto Sans Condensed Black and DejaVu Sans. Without them, the text will look different and so will any sheet made from the SVG.
