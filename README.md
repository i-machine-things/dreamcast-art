# dreamcast-art

Disc art for Dreamcast games and ports, one folder per game.

Each folder has:

- `*-disc-600dpi.png`: the disc art to print. 120 mm at 600 dpi, transparent hub and corners.
- `*-disc.svg`: editable version.
- `*-avery-8960.pdf`: ready-to-print label sheet. US Letter, two labels per sheet. Print at 100% / actual size.

| Folder | Notes |
|---|---|
| [sonic-cd](sonic-cd) | Art starts at 40 mm, so the hub area stays white. |
| [jet-grind-radio](jet-grind-radio) | Original black, plus a `purple` low-black version for glossy labels. |
| [skies-of-arcadia](skies-of-arcadia) | Disc 1 and Disc 2. No black ink areas. |

SVG text uses Lato, Nimbus Sans, Nimbus Sans Narrow and Noto Sans CJK JP.

## Mixed sheets

Put two different discs on one label sheet:

```
./make-sheet.py                            # list the discs
./make-sheet.py sonic-cd jet-grind-radio   # first one goes on top
```

The PDF is saved in `sheets/`. Needs Firefox, `python3-numpy` and `python3-pil`.

## Template

[template](template) has the label sheet layout with dimensions, for making new ones.

`Avery8960-GlossyFull-FaceCDLabels.pdf` is the reference sheet from Avery's online editor.
