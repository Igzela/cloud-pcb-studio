"""Compare archived bypass chords with independent native F.Cu terminal flashes."""
import argparse
import hashlib
import json
from pathlib import Path

from gerbonara.apertures import RectangleAperture
from gerbonara.graphic_objects import Flash
from gerbonara.rs274x import GerberFile
from shapely.geometry import LineString, box


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('measurement', type=Path)
    parser.add_argument('native_plot', type=Path)
    args = parser.parse_args()
    rows = json.loads(args.measurement.read_text())['boards']['case5-zero-open']['pairs']
    artwork = GerberFile.open(args.native_plot)
    validated = []
    for pair in rows:
        for path in pair['paths'].values():
            for witness in path['terminal_observations']:
                if not witness['pad'].startswith('USB1-') or witness['bypassed_centerline_mm'] < .01:
                    continue
                xy = witness['start_xy_mm']
                matches = [obj for obj in artwork.objects if isinstance(obj, Flash)
                           and obj.polarity_dark and isinstance(obj.aperture, RectangleAperture)
                           and abs(obj.x - xy[0]) <= 1e-6 and abs(obj.y + xy[1]) <= 1e-6
                           and abs(obj.aperture.w - 1.8) <= 1e-6 and abs(obj.aperture.h - .5) <= 1e-6]
                if len(matches) != 1:
                    raise ValueError(f'expected one native copper flash for {witness["pad"]}')
                land = matches[0]
                x, y = land.x, -land.y
                pad_copper = box(x - land.aperture.w / 2, y - land.aperture.h / 2,
                                 x + land.aperture.w / 2, y + land.aperture.h / 2)
                chord = LineString([xy, witness['last_copper_contact_xy_mm']])
                if not pad_copper.buffer(1e-8).covers(chord):
                    raise ValueError(f'route chord leaves real pad copper: {witness["pad"]}')
                validated.append(dict(pad=witness['pad'], native_flash_mm=[land.aperture.w, land.aperture.h],
                                      bypassed_centerline_mm=witness['bypassed_centerline_mm'],
                                      pair=pair['pos_net']))
    print(json.dumps(dict(native_plot_sha256=hashlib.sha256(args.native_plot.read_bytes()).hexdigest(),
                          native_chords=validated), indent=2))


if __name__ == '__main__':
    main()
