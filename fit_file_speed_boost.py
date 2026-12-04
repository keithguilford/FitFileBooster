#!/usr/bin/env python3
"""Speed up a segment of a Garmin FIT file and boost speed/power/HR in it.
Everything after the segment is shifted earlier so there is no gap.
Optionally moves the whole ride to a new date and/or start time."""
import argparse
import bisect
import copy
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fit_tool.fit_file import FitFile
from fit_tool.fit_file_builder import FitFileBuilder
from fit_tool.definition_message import DefinitionMessage
from fit_tool.profile.messages.record_message import RecordMessage

INTERP_FIELDS = ["position_lat", "position_long", "distance",
                 "altitude", "enhanced_altitude"]
SPEED_FIELDS = ["speed", "enhanced_speed"]
TIME_FIELDS = ["timestamp", "start_time", "time_created", "local_timestamp"]


def lerp(a, b, f):
    if a is None or b is None:
        return a
    return a + (b - a) * f


def compute_time_shift_ms(t0_ms, date_int, time_str, tz_name):
    """Return (shift_ms, original_start, new_start) for the requested date/time."""
    tz = ZoneInfo(tz_name) if tz_name else None   # None = this computer's local zone
    orig = datetime.fromtimestamp(t0_ms / 1000.0, tz=timezone.utc).astimezone(tz)
    new_date, new_time = orig.date(), orig.time()
    if date_int is not None:
        try:
            new_date = datetime.strptime(f"{date_int:08d}", "%Y%m%d").date()
        except ValueError:
            raise SystemExit("--date must be a valid date in YYYYMMDD format, e.g. 20261128")
    if time_str is not None:
        try:
            new_time = datetime.strptime(time_str, "%H:%M").time()   # seconds become 0
        except ValueError:
            raise SystemExit("--time must be in HH:MM 24-hour format, e.g. 07:30")
    naive = datetime.combine(new_date, new_time)
    new = naive.replace(tzinfo=tz) if tz else naive.astimezone()
    shift_ms = int(new.timestamp()) * 1000 - t0_ms
    return shift_ms, orig, new


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("infile")
    ap.add_argument("outfile")
    ap.add_argument("--start", type=float, required=True, help="segment start (s from file start)")
    ap.add_argument("--end", type=float, required=True, help="segment end (s from file start)")
    ap.add_argument("--speed", type=float, default=0, help="percent speed increase")
    ap.add_argument("--power", type=float, default=0, help="percent power increase")
    ap.add_argument("--hr", type=float, default=0, help="percent heart rate increase")
    ap.add_argument("--date", type=int, default=None, help="new ride date as YYYYMMDD, e.g. 20261128")
    ap.add_argument("--time", default=None, help="new ride start time as HH:MM (24-hour)")
    ap.add_argument("--tz", default=None,
                    help="time zone for --date/--time, e.g. America/New_York (default: this computer's zone)")
    args = ap.parse_args()

    fit = FitFile.from_file(args.infile)
    messages = [r.message for r in fit.records
                if not isinstance(r.message, DefinitionMessage)]

    records = [m for m in messages if isinstance(m, RecordMessage)
               and m.timestamp is not None]
    if not records:
        raise SystemExit("No record messages found.")

    t0_ms = records[0].timestamp
    rel = [(m.timestamp - t0_ms) / 1000.0 for m in records]

    start, end = args.start, args.end
    if not (0 <= start < end <= rel[-1]):
        raise SystemExit(f"Segment must satisfy 0 <= start < end <= {rel[-1]:.0f}")

    old_dur = end - start
    new_dur = max(1, round(old_dur / (1 + args.speed / 100.0)))  # whole seconds
    ratio = old_dur / new_dur          # how much faster we traverse the segment
    shift = old_dur - new_dur          # seconds removed from the ride
    spd_k, pwr_k, hr_k = 1 + args.speed / 100, 1 + args.power / 100, 1 + args.hr / 100

    def remap(t):
        """Old relative time -> new relative time."""
        if t < start:
            return t
        if t <= end:
            return start + (t - start) / ratio
        return t - shift

    def make_segment_records():
        out = []
        for k in range(new_dur + 1):
            old_t = min(start + k * ratio, end)
            i = bisect.bisect_right(rel, old_t) - 1
            i = max(i, 0)
            lo = records[i]
            hi = records[min(i + 1, len(records) - 1)]
            gap = rel[min(i + 1, len(records) - 1)] - rel[i]
            f = (old_t - rel[i]) / gap if 0 < gap <= 5 else 0.0  # don't interpolate over pauses

            m = copy.deepcopy(lo)                  # non-continuous fields: take the earlier sample
            for name in INTERP_FIELDS + SPEED_FIELDS:
                if getattr(lo, name, None) is not None:
                    setattr(m, name, lerp(getattr(lo, name), getattr(hi, name, None), f))
            for name in SPEED_FIELDS:
                v = getattr(m, name, None)
                if v is not None:
                    setattr(m, name, v * spd_k)
            if getattr(lo, "power", None) is not None:
                p = lerp(lo.power, hi.power, f)
                m.power = int(round(min(p * pwr_k, 65534)))
            if getattr(lo, "heart_rate", None) is not None:
                h = lerp(lo.heart_rate, hi.heart_rate, f)
                m.heart_rate = int(round(min(h * hr_k, 254)))
            m.timestamp = int(t0_ms + (start + k) * 1000)
            out.append(m)
        return out

    # Rebuild message list
    new_messages = []
    inserted = False
    for m in messages:
        if isinstance(m, RecordMessage) and m.timestamp is not None:
            t = (m.timestamp - t0_ms) / 1000.0
            if start <= t <= end:
                if not inserted:
                    new_messages.extend(make_segment_records())
                    inserted = True
                continue
            if t > end:
                m.timestamp = int(t0_ms + (t - shift) * 1000)
            new_messages.append(m)
            continue

        # Laps, sessions, events, etc.: remap their timestamps
        for name in ("timestamp", "start_time"):
            v = getattr(m, name, None)
            if isinstance(v, (int, float)) and v > 1e11:        # looks like epoch ms
                nt = remap((v - t0_ms) / 1000.0)
                try:
                    setattr(m, name, int(round((t0_ms + nt * 1000) / 1000.0) * 1000))
                except Exception:
                    pass
        ts, st = getattr(m, "timestamp", None), getattr(m, "start_time", None)
        el = getattr(m, "total_elapsed_time", None)
        if ts and st and el is not None:
            new_el = (ts - st) / 1000.0
            delta = el - new_el
            if delta > 0:
                try:
                    m.total_elapsed_time = new_el
                    tt = getattr(m, "total_timer_time", None)
                    if tt is not None:
                        m.total_timer_time = max(0.0, tt - delta)
                except Exception:
                    pass
        new_messages.append(m)

    # Move the whole ride to a new date / start time
    if args.date is not None or args.time is not None:
        shift_ms, orig_start, new_start = compute_time_shift_ms(
            t0_ms, args.date, args.time, args.tz)
        for m in new_messages:
            for name in TIME_FIELDS:
                v = getattr(m, name, None)
                if not isinstance(v, (int, float)):
                    continue
                # epoch milliseconds vs. raw seconds (local_timestamp may be either)
                delta = shift_ms if v > 1e11 else shift_ms / 1000.0
                try:
                    setattr(m, name, int(v + delta))
                except Exception:
                    pass
        print(f"Ride start moved from {orig_start:%Y-%m-%d %H:%M:%S %Z} "
              f"to {new_start:%Y-%m-%d %H:%M:%S %Z}")

    builder = FitFileBuilder(auto_define=True, min_string_size=50)
    builder.add_all(new_messages)
    builder.build().to_file(args.outfile)
    print(f"Segment {old_dur:.0f}s -> {new_dur}s; rest of ride moved {shift:.0f}s earlier.")
    print(f"Wrote {args.outfile}")


if __name__ == "__main__":
    main()
