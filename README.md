# dreamcast-art

Disc art for Dreamcast games and ports, printed on Avery 8960 full-face CD labels.

| Folder | Notes |
|---|---|
| [sonic-cd](sonic-cd) | Art starts at 40 mm, so the hub area stays white. |
| [jet-grind-radio](jet-grind-radio) | Original black, plus a `purple` low-black version. |
| [skies-of-arcadia](skies-of-arcadia) | Disc 1 and Disc 2 on one sheet. No black ink areas. |
| `sheets` | Mixed sheets made with `make-sheet.py`. Local only, not in git. |
| [template](template) | Label sheet layout with dimensions. |

Each game folder has:

- `*-avery-8960.pdf`: ready-to-print label sheet, two labels on US Letter.
- `*-disc-600dpi.png`: the disc art alone, 120 mm at 600 dpi.
- `*-disc.svg`: editable version.

## Print and apply a label

1. **Burn and test the disc first.** A label can't be moved or peeled off safely.
2. **Pick the sheet.**
   - Same game twice, or a two-disc set: use the PDF in the game's folder.
   - Two different games: make a mixed sheet (next section).
3. **Set up the printer.**
   - Paper size: US Letter.
   - Scale: 100% / actual size. Turn off "fit to page".
   - Paper type: glossy or photo, if the printer has it.
4. **Test on plain paper.** Hold the print behind a label sheet against a light. The colour should run past every label edge by about the same amount. If the size looks wrong, print `template/avery-8960-template.pdf` and measure the 50 mm bar.
5. **Print on the label sheet.** Feed one sheet at a time, label side to the print head.
6. **Let it dry** until the ink no longer smears. Black areas take the longest.
7. **Apply the label.** Use a label applicator if you have one. Centre it on the hub, then smooth from the middle outwards.

## Make a mixed sheet

Run these from this folder:

```
./make-sheet.py                            # list the discs
./make-sheet.py sonic-cd jet-grind-radio   # first disc goes on top
./make-sheet.py jet-grind-radio-purple     # two copies of one disc
```

The PDF is saved in `sheets/`. Add `-o name.pdf` to save it somewhere else.

A two-disc set such as `skies-of-arcadia` already has its own sheet, so the script refuses the set name. To reprint one disc, name it: `skies-of-arcadia-disc-2`.

Needs Firefox, `python3-numpy` and `python3-pil`.

## Have an agent make the art

Run this from this folder, with the name of the game in quotes:

```
./make-art.py "Crazy Taxi"
./make-art.py "Crazy Taxi" "Crazy Taxi 2"     # one after the other
```

A small, cheap model (Haiku 5.5 on low effort) finds a scan, redraws it in clean solid colours and makes the SVG, PNG and label PDF in the game's folder. You see each step as it happens. Press Ctrl+C to stop it.

Not good enough? Let it think harder with `--effort medium`, or use a bigger model with `--model sonnet`.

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
   - Use black sparingly. It doesn't hold well on the glossy labels.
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
