# Auto Ride On for Zwift

A Python app that appears to Zwift as a KICKR BIKE PRO controller over Wi-Fi and holds its Ride On button at random
intervals. It has a small always-on-top Tkinter window. The only dependency is `zeroconf`. User documentation is in
`Windows/README.md` and `MacOS/README.md`.

## Two folders, one codebase

The Python code in `Windows/` and `MacOS/` is identical apart from line endings. Make every code change in both:

| Windows | MacOS | Role |
|---|---|---|
| `auto_rideon.py` | `auto_rideon.py` | Virtual controller, Zwift protocol, Ride On timing, Sauce lookups |
| `auto_rideon_app.pyw` | `auto_rideon_app.py` | Runs the controller; reopens the window if it crashes or freezes |
| `auto_rideon_gui.pyw` | `auto_rideon_gui.py` | The window; platform differences are handled with `IS_MAC` |
| `sniff_kickr.py` | `sniff_kickr.py` | Developer tool: records a real KICKR talking to Zwift |

Only launchers, setup scripts and icons differ. Check that a pair matches (no output means it does):

    git diff --no-index --ignore-space-at-eol Windows/auto_rideon.py MacOS/auto_rideon.py

Keep the line endings set in `.gitattributes`: `.bat`/`.vbs` CRLF; `.sh`/`.command` and the Mac `.py` files LF.

## How it fits together

- Zwift connects on TCP port 36866 after finding the app through mDNS. The window talks to the app on local port 36867.
- The byte strings and timings in `auto_rideon.py` mimic a real controller. Don't change them without a
  `sniff_kickr.py` recording to support it.
- Sauce for Zwift (`http://127.0.0.1:1080`) is optional: it supplies in-ride detection and the riders-reached count.
  The app must still work without it.

## Files that stay on this computer

`identity.json`, `gui_settings.txt`, `gui_position.txt`, `*.log` and `.venv/` are gitignored and must never be
committed or put in a release zip. Don't delete or copy `identity.json`: it makes this install look like its own bike,
and Zwift's pairing depends on it.

## Michael's preferences

- Keep the Windows and Mac versions identical in code: every update goes in both.
- Updates must also reach the running copy. On the main PC that is this repo's `Windows/` folder, so editing here is
  enough; if the work was done in another clone, copy the changed files here too.

## Running it

- Set up once with `Start Auto Ride On.bat` (Windows) or `Install.command` (Mac).
- Debug from `Windows/` with `.venv\Scripts\python auto_rideon.py --verbose`; the log is `auto_rideon.log`.
- `Windows/` is a live install as well as source. Check that the app isn't in use before restarting it.
- Run the tests from the repo root, using a Python that has `zeroconf` (on Windows, the app's own):
  `Windows\.venv\Scripts\python -m unittest discover -s tests`. They need neither Zwift nor Sauce, are safe beside a
  running app, and also check that the two folders match and that every Python file compiles. GitHub runs them on
  Windows and macOS for each pull request and each push to `main`. They don't replace trying a change in Zwift.
- Keep `tests/` at the repo root, outside `Windows/` and `MacOS/`, so it stays out of the release zips.
