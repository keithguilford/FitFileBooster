# FIT Segment Boost

A Python command-line tool that edits a Garmin `.fit` file. It lets you pick a segment of a ride (by seconds from the start of the file), speed it up, raise the speed / power / heart rate values inside it, and optionally move the whole ride to a new date and start time. The result is saved as a new `.fit` file. Your original file is never modified.

> **Note:** This script has not been tested against every kind of FIT file. If something breaks, keep the full traceback and the command you ran so the problem can be diagnosed.

---

## What it does

1. **Selects a segment** between a start and end time, in total seconds from the first record in the file (for example, 610 to 650).
2. **Shortens the segment** so the same ground is covered faster. The new segment length is `old length / (1 + speed%)`, rounded to whole seconds.
   - Example: a 1500 s segment with `--speed 5` becomes 1429 s.
3. **Boosts values inside the segment:**
   - Speed is multiplied by `1 + speed%`
   - Power is multiplied by `1 + power%`
   - Heart rate is multiplied by `1 + hr%`
4. **Closes the gap.** Everything after the segment moves earlier by exactly the number of seconds removed, so there is no hole in the ride. Lap, session and event timestamps are adjusted to match.
5. **Optionally changes the date and start time** of the whole ride, keeping its length and shape.
6. **Writes a new file** with a name you choose.

Time before the segment is left exactly as it was, and the ride keeps its original starting time (unless you use `--date` / `--time`).

---

## Requirements

- Ubuntu (or any Linux/macOS/Windows with Python 3.9+)
- Python 3 with the `fit-tool` package

### Setup

```bash
cd ~/Documents/FitFileTesting
python3 -m venv venv
source venv/bin/activate
pip install fit-tool
```

If `python3 -m venv venv` fails, install the venv package first:

```bash
sudo apt install python3-venv
```

**Every new terminal window** needs this line before you run the script:

```bash
source venv/bin/activate
```

Your prompt should start with `(venv)` when the environment is active. If you see `ModuleNotFoundError: No module named 'fit_tool'`, the environment is not active or the install step was skipped.

You can also skip activation by calling the venv's Python directly:

```bash
~/Documents/FitFileTesting/venv/bin/python fit_file_speed_boost.py ...
```

---

## Usage

```bash
python3 fit_file_speed_boost.py INPUT.fit OUTPUT.fit --start S --end E [options]
```

| Argument | Required | Description |
|---|---|---|
| `INPUT.fit` | yes | The original file. Only read, never changed. |
| `OUTPUT.fit` | yes | Name of the new file. An existing file with this name is overwritten without warning. |
| `--start` | yes | Segment start, in seconds from the start of the file. |
| `--end` | yes | Segment end, in seconds from the start of the file. |
| `--speed` | no | Percent speed increase. Default 0. |
| `--power` | no | Percent power increase. Default 0. |
| `--hr` | no | Percent heart rate increase. Default 0. |
| `--date` | no | New ride date as `YYYYMMDD`, for example `20261128`. |
| `--time` | no | New ride start time as `HH:MM` (24-hour), for example `07:30`. |
| `--tz` | no | Time zone used for `--date` / `--time`, for example `America/New_York`. Default is your computer's time zone. |

Only `--start` and `--end` are required. Leave out any option you do not need.

---

## Examples

**Speed, power and heart rate in one segment**

```bash
python3 fit_file_speed_boost.py ride.fit ride_boosted.fit --start 610 --end 650 --speed 5 --power 14 --hr 8
```

**Power only** (segment length and everything after it stay the same)

```bash
python3 fit_file_speed_boost.py ride.fit ride_boosted.fit --start 610 --end 650 --power 14
```

**Everything, including a new date and start time**

```bash
python3 fit_file_speed_boost.py FTP_Test.fit my_new_ride.fit --start 1140 --end 2640 --speed 5 --power 5 --date 20261128 --time 07:30
```

**Only change the date** (time of day stays the same)

```bash
python3 fit_file_speed_boost.py ride.fit ride_moved.fit --start 0 --end 10 --date 20261128
```

---

## How the options behave

- **Time zero** is the timestamp of the first record in the file.
- **`--speed 0` (the default)** leaves the segment length unchanged and leaves speed values unchanged. To change speed you must pass `--speed`.
- **`--power` and `--hr`** are applied independently of `--speed`. They are rounded to whole numbers. Power is capped at 65534 W and heart rate at 254 bpm.
- **Resampling:** Garmin files record once per second and FIT timestamps are whole seconds. The segment is resampled onto a 1-second grid. Latitude, longitude, altitude, distance and speed are interpolated between the original points. Other fields (cadence, temperature, and so on) are copied from the nearest earlier sample.
- **Distance** inside the segment is interpolated but not multiplied, because you cover the same ground in less time.
- **`--date` / `--time`:** either can be used alone. With `--time`, the starting second is set to `:00`. All timestamps in the file move by the same amount.
- **Time zone:** FIT files store UTC. Your `--date` and `--time` are read in your computer's local time zone unless you pass `--tz`.
- **Validation:** an invalid date (such as `20261345`), an invalid time (such as `25:00`), or a segment outside the ride stops the script with a message.

---

## Limitations

- **Summary fields are not recalculated.** Average and max speed, power and heart rate, normalized power, calories, and similar session/lap totals keep their original values. Garmin Connect, Strava and similar sites usually recompute these from the records on upload, but some tools show the stale numbers.
- **Files without a speed field.** Some indoor/trainer files (FTP tests, for example) have no speed values at all. The script cannot boost a value that is not there. Check with the snippet below.
- **Pauses.** Interpolation is skipped across gaps longer than 5 seconds. Avoid choosing a segment that spans a pause.
- **Developer fields** (for example from Stryd or other sensors) may not survive the round trip.
- **`local_timestamp` and daylight saving.** If the new date is across a daylight-saving change from the original, the activity's local clock time can be off by an hour. If a site shows the wrong local time after upload, the field may need adjusting.
- **Overwrites silently.** Choose a new output name if you want to keep a previous result.

---

## Troubleshooting

**`ModuleNotFoundError: No module named 'fit_tool'`**
Activate the virtual environment (`source venv/bin/activate`) and run `pip install fit-tool`.

**`error: externally-managed-environment`**
Do not run `pip install` outside a venv on recent Ubuntu. Create and activate a venv first.

**Speed did not change in the segment**
- Confirm you passed `--speed`. It defaults to 0.
- Check whether the original file has speed values at all, using the snippet below.

**Heart rate changed when you did not expect it to**
Heart rate is only multiplied when `--hr` is passed. Check the command you actually ran.

**Wrong local time after uploading**
See the `local_timestamp` note under Limitations, and use `--tz` to set the zone you intended.

### Inspecting a file

Save this as `check.py` and run `python3 check.py FILE.fit` on both the original and the new file to compare values at specific seconds:

```python
from fit_tool.fit_file import FitFile
from fit_tool.profile.messages.record_message import RecordMessage
import sys

fit = FitFile.from_file(sys.argv[1])
recs = [r.message for r in fit.records if isinstance(r.message, RecordMessage)]
t0 = recs[0].timestamp
for m in recs:
    t = (m.timestamp - t0) / 1000
    if t in (1130, 1150, 1200, 2000, 2630, 2650):
        print(t, "speed:", m.speed, "enh_speed:", m.enhanced_speed,
              "power:", m.power, "hr:", m.heart_rate, "dist:", m.distance)
```

Change the list of times to match the area you care about. If `speed` and `enh_speed` print as `None` in the original, the file has no speed data to boost.
