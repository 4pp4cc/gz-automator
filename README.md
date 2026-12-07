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

- F5: Record / Stop recording; the button label follows the recording state.
- F6: Start / Pause / Resume; the button label follows the playback state. A fresh start begins at profile 1, skipping unchecked or empty profiles; resume continues where paused.
- F7: change overall action and profile delays.
- F8: Restart; reset playback and immediately start from profile 1 in one press, skipping unchecked or empty profiles.
- END: emergency exit; shuts down the clicker.
- Clear profile has no hotkey, to prevent accidental deletion.
- Record and Stop share one button. The Stop click is excluded from recordings.
- Profile numbers appear beside their checkboxes.
- The top-right moon/sun checkbox toggles dark/light mode and remembers the choice.

The app runs locally with no cloud service or AI credits. Playback sends real input
to the focused desktop; check the active application before starting it.
Do not publish your generated profile config if it contains private input.
