import ctypes
import json
import random
import re
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk

import keyboard
import pydirectinput
from pynput import mouse

APP_TITLE = "Gz Automator"
KOFI_URL = "https://ko-fi.com/gzred"
PROFILE_FILE = Path(__file__).with_name("clickbot_profiles.json")
PROFILE_COUNT = 10

DEFAULT_SETTINGS = {
    "min_action_delay": 1.5,
    "max_action_delay": 3.5,
    "min_profile_delay": 2.0,
    "max_profile_delay": 5.0,
}

CONTROL_KEYS = {"f5", "f6", "f7", "f8", "end"}
pydirectinput.PAUSE = 0.03


def has_admin_rights():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


class ClickBot:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("525x420")
        self.root.minsize(500, 390)

        self.settings = DEFAULT_SETTINGS.copy()
        self.dark_mode = True
        self.slots = {
            str(i): {"alias": "", "actions": [], "checked": False}
            for i in range(1, PROFILE_COUNT + 1)
        }

        self.current_actions = []
        self.loaded_slot = None
        self.record_slot = None
        self.running_slot = None

        self.recording = False
        self.running = False
        self.paused = False
        self.playback_generation = 0
        self.clear_mode = False
        self.exit_program = False

        self.record_mouse = True
        self.record_keyboard = False
        self.recording_armed_at = 0.0
        self.last_key_event = ("", 0.0)

        self.selected_slots = set()

        # Right-side input state.
        self.input_handler = None
        self.input_prompt = ""

        self.load_profiles()
        self.build_ui()
        self.apply_theme()
        self.refresh_ui()

        # Global input listeners.
        self.mouse_listener = mouse.Listener(on_click=self.on_mouse_click)
        self.mouse_listener.start()
        self.keyboard_hook = keyboard.hook(self.on_keyboard_event)

        # Playback worker.
        threading.Thread(target=self.playback_loop, daemon=True).start()

        # Global hotkeys.
        keyboard.add_hotkey("f5", lambda: self.root.after(0, self.toggle_recording))
        keyboard.add_hotkey("f6", lambda: self.root.after(0, self.toggle_running))
        keyboard.add_hotkey("f7", lambda: self.root.after(0, self.start_delay_input))
        keyboard.add_hotkey("f8", lambda: self.root.after(0, self.restart_playback))
        keyboard.add_hotkey("end", lambda: self.root.after(0, self.close_app))

        self.root.protocol("WM_DELETE_WINDOW", self.close_app)
        self.limited_rights = not has_admin_rights()
        if self.limited_rights:
            self.log("NO ADMIN RIGHTS - Works limited!", "warning")
        self.log("Welcome to Gz Automator")
        self.log("Record mouse and/or keyboard.")
        self.log("Check profiles to run in sequence.")
        self.log("")
        self.log("F5 record/stop | F6 start/pause/resume")
        self.log("F7 delays | F8 restart | END exit")
        self.log("")
        self.log("Enjoy!")
        if self.limited_rights:
            self.log("NO ADMIN RIGHTS - Works limited!", "warning")

    # ------------------------------------------------------------------
    # Persistence / migration
    # ------------------------------------------------------------------

    def load_profiles(self):
        if not PROFILE_FILE.exists():
            return

        try:
            data = json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
            self.dark_mode = bool(data.get("dark_mode", True))
            saved_slots = data.get("slots", {})

            for i in range(1, PROFILE_COUNT + 1):
                saved = saved_slots.get(str(i), {})
                alias = ""
                checked = False
                actions = []

                if isinstance(saved, dict):
                    alias = str(saved.get("alias", "")).strip().upper()[:4]
                    checked = bool(saved.get("checked", False))

                    # Current format.
                    raw_actions = saved.get("actions", [])
                    for action in raw_actions:
                        parsed = self.normalize_action(action)
                        if parsed:
                            actions.append(parsed)

                    # Older format: positions=[[x,y], ...]
                    if not actions:
                        for item in saved.get("positions", []):
                            if isinstance(item, (list, tuple)) and len(item) == 2:
                                actions.append({
                                    "type": "mouse",
                                    "x": int(item[0]),
                                    "y": int(item[1]),
                                    "button": "left",
                                })

                elif isinstance(saved, list):
                    # Very old format: slot itself is a list of positions.
                    for item in saved:
                        if isinstance(item, (list, tuple)) and len(item) == 2:
                            actions.append({
                                "type": "mouse",
                                "x": int(item[0]),
                                "y": int(item[1]),
                                "button": "left",
                            })

                self.slots[str(i)] = {
                    "alias": alias,
                    "actions": actions,
                    "checked": checked,
                }

                if checked:
                    self.selected_slots.add(i)

            saved_settings = data.get("settings", {})
            # Compatibility with older names.
            rename = {
                "min_click_delay": "min_action_delay",
                "max_click_delay": "max_action_delay",
                "min_cycle_delay": "min_profile_delay",
                "max_cycle_delay": "max_profile_delay",
            }
            for old, new in rename.items():
                if old in saved_settings and new not in saved_settings:
                    saved_settings[new] = saved_settings[old]

            for key in DEFAULT_SETTINGS:
                if key in saved_settings:
                    self.settings[key] = float(saved_settings[key])

        except Exception as exc:
            # UI may not exist yet, so store a startup message.
            print(f"Could not load profiles: {exc}")

    def normalize_action(self, action):
        if not isinstance(action, dict):
            return None

        if action.get("type") == "mouse":
            try:
                return {
                    "type": "mouse",
                    "x": int(action["x"]),
                    "y": int(action["y"]),
                    "button": str(action.get("button", "left")),
                }
            except Exception:
                return None

        if action.get("type") == "key":
            key = str(action.get("key", "")).strip().lower()
            if key:
                return {"type": "key", "key": key}

        return None

    def save_profiles(self):
        data = {
            "slots": self.slots,
            "settings": self.settings,
            "dark_mode": self.dark_mode,
        }
        PROFILE_FILE.write_text(
            json.dumps(data, indent=2),
            encoding="utf-8"
        )

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def build_ui(self):
        main = ttk.Frame(self.root, padding=6)
        main.pack(fill="both", expand=True)

        header = ttk.Frame(main)
        header.pack(fill="x")
        header.columnconfigure(0, weight=1)
        header.columnconfigure(2, weight=1)
        ttk.Label(
            header,
            text="Gz Automator",
            font=("Segoe UI", 13, "bold"),
        ).grid(row=0, column=1, pady=(0, 1))
        support = ttk.Label(header, text="Support on Ko-fi · ko-fi.com/gzred",
                            style="Support.TLabel", cursor="hand2")
        support.grid(row=1, column=0, columnspan=3, pady=(0, 3))
        support.bind("<Button-1>", lambda event: webbrowser.open(KOFI_URL))
        self.dark_var = tk.BooleanVar(value=self.dark_mode)
        self.theme_check = ttk.Checkbutton(
            header, text="☾", variable=self.dark_var, command=self.toggle_theme,
        )
        self.theme_check.grid(row=0, column=2, sticky="e")

        ttk.Label(
            main,
            text="F5 Record/Stop   F6 Start/Pause   F7 Delays   F8 Restart   END Exit",
            font=("Segoe UI", 8),
        ).pack(pady=(0, 5))

        # ---------------- Profiles ----------------
        profiles_box = ttk.Frame(main)
        profiles_box.pack(fill="x", pady=(0, 4))

        profiles = ttk.Frame(profiles_box)
        profiles.pack(fill="x", padx=4, pady=(4, 2))

        self.profile_buttons = {}
        self.profile_check_vars = {}

        # Use the whole available width. Ten equal columns, minimal gaps.
        for col in range(PROFILE_COUNT):
            profiles.columnconfigure(col, weight=1, uniform="profiles")

        for i in range(1, PROFILE_COUNT + 1):
            cell = ttk.Frame(profiles)
            cell.grid(row=0, column=i - 1, sticky="ew", padx=1)

            btn = tk.Button(
                cell,
                text=f"S{i}",
                width=4,
                height=1,
                font=("Segoe UI", 8, "bold"),
                padx=0,
                pady=0,
                command=lambda slot=i: self.profile_clicked(slot),
            )
            btn.pack(fill="x")
            self.profile_buttons[str(i)] = btn

            var = tk.BooleanVar(value=self.slots[str(i)]["checked"])
            ttk.Checkbutton(
                cell,
                text=str(i),
                variable=var,
                command=lambda slot=i: self.checkbox_changed(slot),
            ).pack(pady=0)
            self.profile_check_vars[str(i)] = var

        # ---------------- Main controls ----------------
        controls = ttk.Frame(main)
        controls.pack(fill="x", pady=(1, 2))

        self.record_button = ttk.Button(
            controls,
            text="Record (F5)",
            command=self.toggle_recording,
        )
        self.record_button.pack(side="left", padx=(0, 4))
        self.record_button_bounds = None
        self.root.bind("<Configure>", self.update_record_button_bounds, add="+")

        self.mouse_var = tk.BooleanVar(value=True)
        self.keyboard_var = tk.BooleanVar(value=False)

        ttk.Checkbutton(
            controls,
            text="Mouse",
            variable=self.mouse_var,
            command=self.record_mode_changed,
        ).pack(side="left", padx=(0, 4))

        ttk.Checkbutton(
            controls,
            text="Keyboard",
            variable=self.keyboard_var,
            command=self.record_mode_changed,
        ).pack(side="left", padx=(0, 5))

        ttk.Separator(
            controls,
            orient=tk.VERTICAL,
        ).pack(side="left", fill="y", padx=5)

        self.start_button = ttk.Button(
            controls,
            text="Start (F6)",
            command=self.toggle_running,
        )
        self.start_button.pack(side="left", padx=(0, 4))

        # Profile clearing deliberately has no global hotkey.
        ttk.Frame(controls).pack(side="left", expand=True)

        self.clear_button = ttk.Button(
            controls,
            text="Clear profile",
            command=self.toggle_clear_mode,
        )
        self.clear_button.pack(side="right")

        # ---------------- Delay row ----------------
        delay_row = ttk.Frame(main)
        delay_row.pack(fill="x", pady=(0, 2))

        ttk.Button(
            delay_row,
            text="Delays (F7)",
            command=self.start_delay_input,
        ).pack(side="left", padx=(0, 7))

        ttk.Button(delay_row, text="Restart (F8)",
                   command=self.restart_playback).pack(side="right", padx=(4, 0))

        self.delay_var = tk.StringVar()
        ttk.Label(
            delay_row,
            textvariable=self.delay_var,
            font=("Segoe UI", 8),
        ).pack(side="left")

        # ---------------- Status ----------------
        self.status_var = tk.StringVar()
        ttk.Label(
            main,
            textvariable=self.status_var,
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w", pady=(0, 3))

        # ---------------- Logs: exact 50 / 50 ----------------
        logs = ttk.Frame(main)
        logs.pack(fill="both", expand=True)
        logs.columnconfigure(0, weight=1, uniform="logpanels")
        logs.columnconfigure(1, weight=1, uniform="logpanels")
        logs.rowconfigure(0, weight=1)

        left = ttk.LabelFrame(logs, text="Actions")
        right = ttk.LabelFrame(logs, text="System")

        left.grid(row=0, column=0, sticky="nsew", padx=(0, 2))
        right.grid(row=0, column=1, sticky="nsew", padx=(2, 0))

        left.rowconfigure(0, weight=1)
        left.columnconfigure(0, weight=1)

        right.rowconfigure(0, weight=1)
        right.rowconfigure(1, weight=0)
        right.columnconfigure(0, weight=1)

        # Same font AND size on Actions/System/Input.
        log_font = ("Consolas", 10)

        self.action_list = tk.Listbox(
            left,
            exportselection=False,
            activestyle="dotbox",
            font=log_font,
            borderwidth=0,
            highlightthickness=0,
        )
        self.action_list.grid(
            row=0,
            column=0,
            sticky="nsew",
            padx=3,
            pady=3,
        )
        self.action_list.bind("<<ListboxSelect>>", self.on_action_selected)
        self.action_list.bind("<Button-3>", self.on_action_right_click)

        self.action_menu = tk.Menu(self.root, tearoff=0)
        self.action_menu.add_command(
            label="Edit",
            command=self.edit_selected_action,
        )
        self.action_menu.add_command(
            label="Delete",
            command=self.delete_selected_action,
        )

        self.system_log = tk.Text(
            right,
            wrap="word",
            state="disabled",
            font=log_font,
            borderwidth=0,
            highlightthickness=0,
        )
        self.system_log.grid(
            row=0,
            column=0,
            sticky="nsew",
            padx=3,
            pady=(3, 2),
        )

        # Always-visible input line at the bottom of System.
        self.input_var = tk.StringVar()
        self.input_entry = tk.Entry(
            right,
            textvariable=self.input_var,
            font=log_font,
            relief="solid",
            borderwidth=1,
        )
        self.input_entry.grid(
            row=1,
            column=0,
            sticky="ew",
            padx=3,
            pady=(0, 3),
            ipady=2,
        )
        self.input_entry.bind("<Return>", self.submit_input)

    def toggle_theme(self):
        self.dark_mode = bool(self.dark_var.get())
        self.apply_theme()
        self.save_profiles()

    def apply_theme(self):
        dark = self.dark_mode
        bg, panel, fg = ("#202124", "#2b2d31", "#eeeeee") if dark else ("#f0f0f0", "#ffffff", "#202124")
        button = "#35383e" if dark else "#e5e5e5"
        active = "#454a53" if dark else "#d3d8df"
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=bg, foreground=fg)
        style.configure("TFrame", background=bg)
        style.configure("TLabel", background=bg, foreground=fg)
        style.configure("Support.TLabel", background=bg,
                        foreground="#8ab4f8" if dark else "#1759b3")
        style.configure("TLabelframe", background=bg, bordercolor=active)
        style.configure("TLabelframe.Label", background=bg, foreground=fg)
        style.configure("TButton", background=button, foreground=fg)
        style.map("TButton", background=[("active", active), ("pressed", active)],
                  foreground=[("disabled", "#888888")])
        style.configure("TCheckbutton", background=bg, foreground=fg,
                        indicatorbackground=panel, indicatorforeground=fg)
        style.map("TCheckbutton", background=[("active", bg)],
                  indicatorbackground=[("selected", "#527bb5"), ("!selected", panel)])
        self.root.configure(background=bg)
        for widget in self.profile_buttons.values():
            widget.configure(background=button, foreground=fg,
                             activebackground=active, activeforeground=fg)
        self.action_list.configure(background=panel, foreground=fg,
                                   selectbackground="#476c9e", selectforeground="#ffffff")
        self.system_log.configure(background=panel, foreground=fg, insertbackground=fg)
        self.system_log.tag_configure("warning", foreground="#ff5c5c" if dark else "#c00000")
        self.input_entry.configure(background=panel, foreground=fg, insertbackground=fg,
                                   selectbackground="#476c9e", selectforeground="#ffffff")
        self.action_menu.configure(background=panel, foreground=fg,
                                   activebackground=active, activeforeground=fg)
        self.theme_check.configure(text="☾" if dark else "☀")

    def refresh_ui(self):
        for i in range(1, PROFILE_COUNT + 1):
            data = self.slots[str(i)]
            label = data["alias"] or f"S{i}"
            btn = self.profile_buttons[str(i)]
            btn.configure(text=label)
            btn.configure(relief="sunken" if self.loaded_slot == i else "raised")

            var = self.profile_check_vars[str(i)]
            if var.get() != data["checked"]:
                var.set(data["checked"])

        # Left action log.
        current_selection = self.action_list.curselection()
        selected_index = current_selection[0] if current_selection else None

        self.action_list.delete(0, tk.END)
        for idx, action in enumerate(self.current_actions, start=1):
            self.action_list.insert(tk.END, self.action_text(idx, action))

        if selected_index is not None and selected_index < len(self.current_actions):
            self.action_list.selection_set(selected_index)

        queue = []
        for slot in range(1, PROFILE_COUNT + 1):
            if slot in self.selected_slots:
                data = self.slots[str(slot)]
                queue.append(data["alias"] or f"S{slot}")

        if self.clear_mode:
            state = "CLEAR: click a profile"
        elif self.recording:
            state = f"REC S{self.record_slot}"
        elif self.running:
            run_name = ""
            if self.running_slot:
                data = self.slots[str(self.running_slot)]
                run_name = data["alias"] or f"S{self.running_slot}"
            state = f"RUN {run_name}" if run_name else "RUN"
        elif self.paused:
            state = "PAUSED"
        else:
            state = "IDLE"

        current = "-"
        if self.loaded_slot:
            data = self.slots[str(self.loaded_slot)]
            current = data["alias"] or f"S{self.loaded_slot}"

        self.status_var.set(
            f"{state}  |  Current: {current}  |  Queue: {' > '.join(queue) if queue else '-'}"
        )

        self.delay_var.set(
            f"Click {self.settings['min_action_delay']:.2f}-{self.settings['max_action_delay']:.2f}s"
            f"  |  Between profiles {self.settings['min_profile_delay']:.2f}-"
            f"{self.settings['max_profile_delay']:.2f}s"
        )

        self.record_button.configure(
            text="Stop (F5)" if self.recording else "Record (F5)",
            state="normal",
        )
        self.start_button.configure(
            text="Pause (F6)" if self.running else "Resume (F6)" if self.paused else "Start (F6)"
        )
        self.update_record_button_bounds()
        self.clear_button.configure(
            text="Cancel clear" if self.clear_mode else "Clear profile"
        )

    def action_text(self, idx, action):
        if action["type"] == "mouse":
            button = str(action.get("button", "left"))[:1].upper()
            return f"{idx:02d} M-{button}  {action['x']},{action['y']}"
        return f"{idx:02d} K    {str(action['key']).upper()}"

    def _compact_system_text(self, text):
        t = str(text).strip()

        # Startup / generic.
        if t == "Ready.":
            return "Ready"
        if t.startswith("If the game runs as Administrator"):
            return "Admin game = run admin"

        # Profiles.
        m = re.match(r"Slot (\d+) is empty", t)
        if m:
            return f"S{m.group(1)} empty"

        m = re.match(r"Loaded (.+?) \((\d+) actions\)", t)
        if m:
            return f"{m.group(1)} loaded ({m.group(2)})"

        m = re.match(r"Reset (.+?) \(slot \d+\)\? Type Y to confirm:", t)
        if m:
            return f"Clear {m.group(1)}? Y/N"

        if t == "Clear cancelled.":
            return "Clear cancelled"

        m = re.match(r"Slot (\d+) cleared", t)
        if m:
            return f"S{m.group(1)} cleared"

        # Recording.
        if t.startswith("At least one recording type"):
            return "Select Mouse/Keyboard"
        if t.startswith("Already recording"):
            return "REC active - F5"
        if t.startswith("Record into slot"):
            return f"Slot 1-{PROFILE_COUNT}?"
        if t.startswith("Invalid slot"):
            return f"Use 1-{PROFILE_COUNT}"

        m = re.match(r"(.+?) already exists\. Type Y to overwrite:", t)
        if m:
            return f"Overwrite {m.group(1)}? Y/N"

        if t == "Recording cancelled.":
            return "REC cancelled"

        m = re.match(r"Recording slot (\d+): (.+?)\. Press F5 to finish\.", t)
        if m:
            return f"REC S{m.group(1)} {m.group(2).replace(' + ', '+')} - F5"

        if t.startswith("Recording stopped: no actions"):
            return "REC empty"

        m = re.match(r"Enter 1 to 4 characters for slot (\d+) alias:", t)
        if m:
            return f"S{m.group(1)} alias (1-4)?"

        if t.startswith("Alias must be exactly"):
            return "3 chars only"

        m = re.match(r"Saved (.+?) in slot \d+: (\d+) actions", t)
        if m:
            return f"{m.group(1)} saved ({m.group(2)})"

        # Action preview / editing.
        m = re.match(r"Preview #(\d+): mouse .*? X=(\d+) Y=(\d+)", t)
        if m:
            return f"#{m.group(1)} M {m.group(2)},{m.group(3)}"

        m = re.match(r"Preview #(\d+): key (.+)", t)
        if m:
            return f"#{m.group(1)} K {m.group(2)}"

        m = re.match(r"Edit action #(\d+)\. Enter X,Y.*", t)
        if m:
            return f"#{m.group(1)} X,Y?"

        m = re.match(r"Edit action #(\d+)\. Enter key.*", t)
        if m:
            return f"#{m.group(1)} key?"

        if t.startswith("Invalid. Enter mouse coordinate"):
            return "Use X,Y"

        m = re.match(r"Edited action #(\d+) -> X=(\d+) Y=(\d+)", t)
        if m:
            return f"#{m.group(1)} = {m.group(2)},{m.group(3)}"

        if t.startswith("Key cannot be empty"):
            return "Key?"

        m = re.match(r"Edited action #(\d+) -> key (.+)", t)
        if m:
            return f"#{m.group(1)} = {m.group(2)}"

        m = re.match(r"Deleted action #(\d+):", t)
        if m:
            return f"#{m.group(1)} deleted"

        # Delays.
        if t.startswith("Min action delay"):
            return t.replace("Min action delay", "Min click").replace(":", "?")
        if t.startswith("Max action delay"):
            return t.replace("Max action delay", "Max click").replace(":", "?")
        if t.startswith("Min profile delay"):
            return t.replace("Min profile delay", "Min profile").replace(":", "?")
        if t.startswith("Max profile delay"):
            return t.replace("Max profile delay", "Max profile").replace(":", "?")
        if t.startswith("Invalid number"):
            return "Invalid"
        if "min action delay > max" in t:
            return "Click min > max"
        if "min profile delay > max" in t:
            return "Profile min > max"
        if t.startswith("Delays saved:"):
            return "Delays saved"

        # Run.
        if t == "Finish recording with F5 first.":
            return "F5 first"
        if t == "Stopped.":
            return "STOP"
        if t.startswith("Check at least one saved profile"):
            return "Check profile"
        if t.startswith("Started queue:"):
            return "RUN " + t.split(":", 1)[1].strip().replace(" > ", ">")

        m = re.match(r"Run (.+?) \((\d+) actions\)", t)
        if m:
            return f"> {m.group(1)} {m.group(2)}"

        return t

    def log(self, text, tag=None):
        if tag != "warning":
            text = self._compact_system_text(text)

        def write():
            self.system_log.configure(state="normal")
            # Real newline, not the visible characters "\\n".
            self.system_log.insert(tk.END, text + "\n", (tag,) if tag else ())
            self.system_log.see(tk.END)
            self.system_log.configure(state="disabled")

        if threading.current_thread() is threading.main_thread():
            write()
        else:
            self.root.after(0, write)

    def ask_input(self, prompt, handler):
        self.input_prompt = prompt
        self.input_handler = handler
        self.log(prompt)
        self.input_var.set("")
        self.input_entry.focus_set()

    def submit_input(self, _event=None):
        value = self.input_var.get().strip()
        self.input_var.set("")

        handler = self.input_handler
        if handler is None:
            if value:
                self.log(f"> {value}")
            return

        # The handler decides whether more input is required.
        self.input_handler = None
        self.input_prompt = ""
        handler(value)

    # ------------------------------------------------------------------
    # Profile selection / clear
    # ------------------------------------------------------------------

    def checkbox_changed(self, slot):
        checked = bool(self.profile_check_vars[str(slot)].get())
        self.slots[str(slot)]["checked"] = checked
        if checked:
            self.selected_slots.add(slot)
        else:
            self.selected_slots.discard(slot)
        self.save_profiles()
        self.refresh_ui()

    def profile_clicked(self, slot):
        if self.clear_mode:
            self.request_clear_profile(slot)
            return

        data = self.slots[str(slot)]
        if not data["actions"]:
            self.log(f"Slot {slot} is empty. Use F5 to record it.")
            return

        self.running = False
        self.paused = False
        self.playback_generation += 1
        self.running_slot = None
        self.recording = False
        self.current_actions = [dict(a) for a in data["actions"]]
        self.loaded_slot = slot
        self.record_slot = None
        self.log(f"Loaded {data['alias'] or f'S{slot}'} ({len(self.current_actions)} actions).")
        self.refresh_ui()

    def toggle_clear_mode(self):
        self.running = False
        self.paused = False
        self.playback_generation += 1
        self.running_slot = None
        self.clear_mode = not self.clear_mode
        self.refresh_ui()

    def request_clear_profile(self, slot):
        self.clear_mode = False
        data = self.slots[str(slot)]
        if not data["actions"] and not data["alias"]:
            self.refresh_ui()
            return

        name = data["alias"] or f"S{slot}"
        self.ask_input(
            f"Reset {name} (slot {slot})? Type Y to confirm:",
            lambda value, s=slot: self.finish_clear_profile(s, value),
        )
        self.refresh_ui()

    def finish_clear_profile(self, slot, value):
        if value.lower() != "y":
            self.log("Clear cancelled.")
            return

        self.slots[str(slot)] = {"alias": "", "actions": [], "checked": False}
        self.selected_slots.discard(slot)
        self.profile_check_vars[str(slot)].set(False)

        if self.loaded_slot == slot:
            self.loaded_slot = None
            self.current_actions = []

        self.save_profiles()
        self.log(f"Slot {slot} cleared.")
        self.refresh_ui()

    # ------------------------------------------------------------------
    # Recording
    # ------------------------------------------------------------------

    def record_mode_changed(self):
        self.record_mouse = bool(self.mouse_var.get())
        self.record_keyboard = bool(self.keyboard_var.get())

        if not self.record_mouse and not self.record_keyboard:
            # At least one type must remain selected.
            self.mouse_var.set(True)
            self.record_mouse = True
            self.log("At least one recording type must be enabled.")

    def update_record_button_bounds(self, event=None):
        button = self.record_button
        x, y = button.winfo_rootx(), button.winfo_rooty()
        self.record_button_bounds = (x, y, x + button.winfo_width(), y + button.winfo_height())

    def toggle_recording(self):
        if self.recording:
            self.stop_recording()
        else:
            self.start_recording_flow()

    def start_recording_flow(self):
        if self.recording:
            self.log("Already recording. Finish with F5.")
            return

        self.running = False
        self.paused = False
        self.playback_generation += 1
        self.running_slot = None
        self.clear_mode = False
        self.record_mode_changed()

        self.ask_input(
            f"Record into slot 1-{PROFILE_COUNT}:",
            self.receive_record_slot,
        )

    def receive_record_slot(self, value):
        try:
            slot = int(value)
            if not (1 <= slot <= PROFILE_COUNT):
                raise ValueError
        except ValueError:
            self.ask_input(
                f"Invalid slot. Enter 1-{PROFILE_COUNT}:",
                self.receive_record_slot,
            )
            return

        existing = self.slots[str(slot)]
        if existing["actions"]:
            name = existing["alias"] or f"S{slot}"
            self.ask_input(
                f"{name} already exists. Type Y to overwrite:",
                lambda answer, s=slot: self.confirm_record_overwrite(s, answer),
            )
        else:
            self.begin_recording(slot)

    def confirm_record_overwrite(self, slot, value):
        if value.lower() == "y":
            self.begin_recording(slot)
        else:
            self.log("Recording cancelled.")

    def begin_recording(self, slot):
        self.current_actions = []
        self.loaded_slot = None
        self.record_slot = slot
        self.recording_armed_at = time.time() + 0.35
        self.recording = True
        modes = []
        if self.record_mouse:
            modes.append("mouse")
        if self.record_keyboard:
            modes.append("keyboard")
        self.log(f"Recording slot {slot}: {' + '.join(modes)}. Press F5 to finish.")
        self.refresh_ui()

    def stop_recording(self):
        if not self.recording:
            return

        self.recording = False
        slot = self.record_slot
        self.record_slot = None

        if not self.current_actions:
            self.log("Recording stopped: no actions captured.")
            self.refresh_ui()
            return

        self.ask_input(
            f"Enter 1 to 4 characters for slot {slot} alias:",
            lambda value, s=slot: self.finish_record_alias(s, value),
        )
        self.refresh_ui()

    def finish_record_alias(self, slot, value):
        alias = value.strip().upper()
        if not 1 <= len(alias) <= 4:
            self.ask_input(
                "Alias must be 1 to 4 characters. Try again:",
                lambda new_value, s=slot: self.finish_record_alias(s, new_value),
            )
            return

        checked = self.slots[str(slot)]["checked"]
        self.slots[str(slot)] = {
            "alias": alias,
            "actions": [dict(a) for a in self.current_actions],
            "checked": checked,
        }
        self.loaded_slot = slot
        self.save_profiles()
        self.log(f"Saved {alias} in slot {slot}: {len(self.current_actions)} actions.")
        self.refresh_ui()

    def on_mouse_click(self, x, y, button, pressed):
        if not self.recording or not self.record_mouse or not pressed:
            return
        if time.time() < self.recording_armed_at:
            return

        # Clicking Stop must not become a recorded action in the profile.
        bounds = self.record_button_bounds
        if bounds and bounds[0] <= x < bounds[2] and bounds[1] <= y < bounds[3]:
            return

        button_name = str(button).split(".")[-1]
        if button_name not in {"left", "right", "middle"}:
            button_name = "left"

        self.current_actions.append({
            "type": "mouse",
            "x": int(x),
            "y": int(y),
            "button": button_name,
        })
        self.root.after(0, self.refresh_ui)

    def on_keyboard_event(self, event):
        if (
            not self.recording
            or not self.record_keyboard
            or event.event_type != keyboard.KEY_DOWN
        ):
            return

        key = str(event.name).lower()

        # Never capture ClickBot control hotkeys.
        if key in CONTROL_KEYS:
            return

        now = time.time()
        last_key, last_time = self.last_key_event
        if key == last_key and now - last_time < 0.08:
            return
        self.last_key_event = (key, now)

        self.current_actions.append({
            "type": "key",
            "key": key,
        })
        self.root.after(0, self.refresh_ui)

    # ------------------------------------------------------------------
    # Action selection / preview / right-click edit/delete
    # ------------------------------------------------------------------

    def selected_action_index(self):
        sel = self.action_list.curselection()
        if not sel:
            return None
        idx = int(sel[0])
        if idx >= len(self.current_actions):
            return None
        return idx

    def on_action_selected(self, _event=None):
        idx = self.selected_action_index()
        if idx is None:
            return

        action = self.current_actions[idx]
        if action["type"] == "mouse":
            # Preview where the action will click, without clicking.
            pydirectinput.moveTo(
                action["x"],
                action["y"],
                duration=0.15,
            )
            self.log(
                f"Preview #{idx + 1}: mouse {action['button']} at "
                f"X={action['x']} Y={action['y']}"
            )
        else:
            self.log(f"Preview #{idx + 1}: key {action['key']}")

    def on_action_right_click(self, event):
        idx = self.action_list.nearest(event.y)
        if idx < 0 or idx >= len(self.current_actions):
            return

        self.action_list.selection_clear(0, tk.END)
        self.action_list.selection_set(idx)
        self.action_list.activate(idx)

        try:
            self.action_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.action_menu.grab_release()

    def edit_selected_action(self):
        idx = self.selected_action_index()
        if idx is None:
            return

        action = self.current_actions[idx]
        if action["type"] == "mouse":
            self.ask_input(
                f"Edit action #{idx + 1}. Enter X,Y (current {action['x']},{action['y']}):",
                lambda value, i=idx: self.finish_edit_mouse(i, value),
            )
        else:
            self.ask_input(
                f"Edit action #{idx + 1}. Enter key (current {action['key']}):",
                lambda value, i=idx: self.finish_edit_key(i, value),
            )

    def finish_edit_mouse(self, idx, value):
        try:
            x_text, y_text = value.replace(" ", "").split(",", 1)
            x, y = int(x_text), int(y_text)
        except Exception:
            self.ask_input(
                "Invalid. Enter mouse coordinate as X,Y:",
                lambda new_value, i=idx: self.finish_edit_mouse(i, new_value),
            )
            return

        if idx >= len(self.current_actions):
            return

        self.current_actions[idx]["x"] = x
        self.current_actions[idx]["y"] = y
        self.persist_current_profile_if_loaded()
        self.log(f"Edited action #{idx + 1} -> X={x} Y={y}.")
        self.refresh_ui()

    def finish_edit_key(self, idx, value):
        key = value.strip().lower()
        if not key:
            self.ask_input(
                "Key cannot be empty. Enter key:",
                lambda new_value, i=idx: self.finish_edit_key(i, new_value),
            )
            return

        if idx >= len(self.current_actions):
            return

        self.current_actions[idx]["key"] = key
        self.persist_current_profile_if_loaded()
        self.log(f"Edited action #{idx + 1} -> key {key}.")
        self.refresh_ui()

    def delete_selected_action(self):
        idx = self.selected_action_index()
        if idx is None:
            return

        removed = self.current_actions.pop(idx)
        self.persist_current_profile_if_loaded()
        self.log(f"Deleted action #{idx + 1}: {self.action_text(idx + 1, removed)}")
        self.refresh_ui()

    def persist_current_profile_if_loaded(self):
        if self.loaded_slot is None:
            return
        self.slots[str(self.loaded_slot)]["actions"] = [
            dict(a) for a in self.current_actions
        ]
        self.save_profiles()

    # ------------------------------------------------------------------
    # Delay settings through the right-side input box
    # ------------------------------------------------------------------

    def start_delay_input(self):
        self.running = False
        self.paused = False
        self.playback_generation += 1
        self.running_slot = None
        self._delay_values = {}
        self.ask_input(
            f"Min action delay [{self.settings['min_action_delay']}]:",
            lambda v: self.receive_delay_value("min_action_delay", v, "max_action_delay"),
        )

    def receive_delay_value(self, key, value, next_key=None):
        try:
            parsed = self.settings[key] if value == "" else float(value)
            if parsed < 0:
                raise ValueError
        except ValueError:
            self.ask_input(
                "Invalid number. Try again:",
                lambda v, k=key, n=next_key: self.receive_delay_value(k, v, n),
            )
            return

        self._delay_values[key] = parsed

        order = {
            "max_action_delay": (
                f"Max action delay [{self.settings['max_action_delay']}]:",
                "max_action_delay",
                "min_profile_delay",
            ),
            "min_profile_delay": (
                f"Min profile delay [{self.settings['min_profile_delay']}]:",
                "min_profile_delay",
                "max_profile_delay",
            ),
            "max_profile_delay": (
                f"Max profile delay [{self.settings['max_profile_delay']}]:",
                "max_profile_delay",
                None,
            ),
        }

        if next_key is None:
            self.finish_delay_input()
            return

        prompt, key2, key3 = order[next_key]
        self.ask_input(
            prompt,
            lambda v, k=key2, n=key3: self.receive_delay_value(k, v, n),
        )

    def finish_delay_input(self):
        values = {**self.settings, **self._delay_values}
        if values["min_action_delay"] > values["max_action_delay"]:
            self.log("Delay change cancelled: min action delay > max.")
            return
        if values["min_profile_delay"] > values["max_profile_delay"]:
            self.log("Delay change cancelled: min profile delay > max.")
            return

        self.settings.update(self._delay_values)
        self.save_profiles()
        self.log(
            f"Delays saved: actions {self.settings['min_action_delay']}-"
            f"{self.settings['max_action_delay']}s; profiles "
            f"{self.settings['min_profile_delay']}-"
            f"{self.settings['max_profile_delay']}s."
        )
        self.refresh_ui()

    # ------------------------------------------------------------------
    # Playback
    # ------------------------------------------------------------------

    def get_selected_runnable_slots(self):
        return [
            slot
            for slot in range(1, PROFILE_COUNT + 1)
            if slot in self.selected_slots
            and self.slots[str(slot)]["actions"]
        ]

    def stop_playback(self):
        self.running = False
        self.paused = False
        self.playback_generation += 1
        self.running_slot = None
        self.log("Stopped. F6 restarts from profile 1 (checked profiles only).")
        self.refresh_ui()

    def restart_playback(self):
        if self.recording:
            self.log("Finish recording with F5 first.")
            return
        self.running = False
        self.paused = False
        self.playback_generation += 1
        self.running_slot = None
        self.toggle_running()

    def toggle_running(self):
        self.clear_mode = False
        if self.recording:
            self.log("Finish recording with F5 first.")
            return
        if self.running:
            self.running = False
            self.paused = True
            self.log("Paused. F6 resumes; F8 resets.")
            self.refresh_ui()
            return
        if not self.get_selected_runnable_slots():
            self.log("Check at least one saved profile first.")
            return
        resuming = self.paused
        self.paused = False
        self.running = True
        self.log("Resumed." if resuming else "Started queue from first checked profile.")
        self.refresh_ui()

    def play_action(self, action):
        if action["type"] == "mouse":
            pydirectinput.moveTo(
                action["x"],
                action["y"],
                duration=random.uniform(0.04, 0.10),
            )
            pydirectinput.mouseDown(button=action.get("button", "left"))
            time.sleep(random.uniform(0.04, 0.11))
            pydirectinput.mouseUp(button=action.get("button", "left"))
            return

        if action["type"] == "key":
            key = action["key"]
            try:
                pydirectinput.press(key)
            except Exception:
                # Fallback for keys pydirectinput doesn't know.
                keyboard.press_and_release(key)

    def wait_for_playback(self, generation):
        while not self.exit_program and generation == self.playback_generation:
            if self.running:
                return True
            if not self.paused:
                return False
            time.sleep(0.02)
        return False

    def interruptible_sleep(self, seconds, generation=None):
        if generation is None:
            generation = self.playback_generation
        remaining = seconds
        while remaining > 0:
            if not self.wait_for_playback(generation):
                return False
            started = time.monotonic()
            time.sleep(min(0.02, remaining))
            remaining -= time.monotonic() - started
        return self.wait_for_playback(generation)

    def playback_loop(self):
        while not self.exit_program:
            if not self.running:
                time.sleep(0.02)
                continue
            generation = self.playback_generation
            selected = self.get_selected_runnable_slots()
            if not selected:
                self.running = False
                self.paused = False
                self.running_slot = None
                self.root.after(0, self.refresh_ui)
                continue
            for slot in selected:
                if not self.wait_for_playback(generation):
                    break
                self.running_slot = slot
                self.root.after(0, self.refresh_ui)
                actions = [dict(a) for a in self.slots[str(slot)]["actions"]]
                self.log(f"Run {self.slots[str(slot)]['alias'] or f'S{slot}'} ({len(actions)} actions)")
                for action in actions:
                    if not self.wait_for_playback(generation):
                        break
                    self.play_action(action)
                    delay = random.uniform(self.settings["min_action_delay"], self.settings["max_action_delay"])
                    if not self.interruptible_sleep(delay, generation):
                        break
                if not self.wait_for_playback(generation):
                    break
                delay = random.uniform(self.settings["min_profile_delay"], self.settings["max_profile_delay"])
                if not self.interruptible_sleep(delay, generation):
                    break
        self.running_slot = None

    # ------------------------------------------------------------------
    # Exit
    # ------------------------------------------------------------------

    def close_app(self):
        if self.exit_program:
            return

        self.running = False
        self.recording = False
        self.exit_program = True

        try:
            self.save_profiles()
        except Exception:
            pass

        try:
            keyboard.unhook(self.keyboard_hook)
            keyboard.unhook_all_hotkeys()
        except Exception:
            pass

        try:
            self.mouse_listener.stop()
        except Exception:
            pass

        self.root.after(100, self.root.destroy)


if __name__ == "__main__":
    root = tk.Tk()
    ClickBot(root)
    root.mainloop()
