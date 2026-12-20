"""First Five by A2-OZOLL. Analyze a single Roblox Studio aggregate export offline."""
import argparse
import csv
import json
import math
from pathlib import Path

# Same fictional trace as the standalone browser example.
DEMO = [1, .94, .83, .79, .76, .69, .50, .46, .41, .39, .34]
HEADER = ["Breakdown", "Seconds Since Start", "New user first session retention"]


def read_curve(stream):
    rows = csv.reader(stream, strict=True)
    for row in rows:
        if [s.strip() for s in row] == HEADER:
            break
    else:
        raise ValueError("Choose the total New user first session retention CSV.")
    points = []
    for row in rows:
        if not any(s.strip() for s in row):
            continue
        if len(row) != 3 or row[0].strip() != "% still playing":
            raise ValueError("Choose a single total curve with no extra breakdowns.")
        try:
            sec, share = map(float, row[1:])
        except ValueError:
            raise ValueError("Expected seconds and a numeric fraction.") from None
        if sec != 30 * len(points) or not 0 <= share <= (points[-1] if points else 1):
            raise ValueError("Expected consecutive 30-second readings with nonincreasing fractions.")
        if not points and share != 1:
            raise ValueError("The first value must be 1 at join.")
        points.append(share)
    if len(points) < 11:
        raise ValueError("The export must include every reading through 300 seconds.")
    return points[:11]


def analyze(points, at=None):
    falls = [round((a-b)*100, 9) for a, b in zip(points, points[1:])]
    peak = max(falls)
    drops = []
    for i, fall in enumerate(falls):
        if fall == peak and peak > 0:
            drops.append(dict(seconds=[i*30, (i+1)*30],
                              still_playing_pct=[round(p*100, 2) for p in points[i:i+2]]))
    result = dict(largest_drop_pp=round(peak, 2), windows=drops,
                  first_at_or_below_half_s=next((i*30 for i, x in enumerate(points) if x <= .5), None))
    if at is not None:
        if not math.isfinite(at) or not 0 <= at <= 300:
            raise ValueError("Choose 0 to 300 seconds from player join.")
        lo, hi = math.floor(at/30), math.ceil(at/30)
        result.update(scenario_s_since_join=at,
                      surrounding_samples=[dict(second=i*30, still_playing_pct=round(points[i]*100, 2))
                                           for i in sorted({lo, hi})])
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("csv_path", type=Path, nargs="?")
    source.add_argument("--demo", action="store_true", help="Use fictional numbers")
    ap.add_argument("--at", type=float, help="Seconds after the player joined")
    args = ap.parse_args()
    try:
        if args.demo:
            points = DEMO
        else:
            with args.csv_path.open(encoding="utf-8-sig", newline="") as stream:
                points = read_curve(stream)
        result = analyze(points, args.at)
    except OSError:
        ap.error("The local CSV could not be opened.")
    except (ValueError, csv.Error) as error:
        ap.error(str(error))
    print(json.dumps(dict(source="fictional" if args.demo else "aggregate", **result), indent=2))


if __name__ == "__main__":
    main()
