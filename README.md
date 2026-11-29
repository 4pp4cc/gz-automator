# Gz Automator

[Support on Ko-fi](https://ko-fi.com/gzred)

A local Windows mouse and keyboard recorder with ten profiles and sequential playback.

## Run

Install Python for Windows with Tkinter, then:

```powershell
python -m pip install -r requirements.txt
python GzAutomator.py
```

Profiles are saved locally in `clickbot_profiles.json`. An empty example is included;
your personal recorded actions are never part of this repository.

## Controls

- F5: configure delays.
- F6: record; choose a profile slot.
- F7: stop recording and name the profile (1–4 characters).
- F8: start/stop playback of checked profiles.
- F9: exit.
- Record and Stop share one button. The Stop click is excluded from recordings.
- Profile numbers appear beside their checkboxes.
- The top-right moon/sun checkbox toggles dark/light mode and remembers the choice.

The app runs locally with no cloud service or AI credits. Playback sends real input
to the focused desktop; check the active application before starting it.
Do not publish your generated profile config if it contains private input.

