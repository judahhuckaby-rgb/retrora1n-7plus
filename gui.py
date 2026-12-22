#!/usr/bin/env python3
"""The window for build.py: three steps, plain words, and a guide for DFU mode.

Each step runs build.py on its own and turns the lines it prints into something anyone can follow."""
import queue
import re
import signal
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import build

README, README_SEEN = build.ROOT / "README.md", build.ROOT / "inputs" / "readme-seen"
GB = 1e9
WIDTH, HEIGHT = 600, 570
ACCENT, TEXT, RED = "systemControlAccentColor", "systemTextColor", "#e5484d"

# What build.py prints -> what the window says. The first one that fits counts.
MESSAGES = (
    ("Downloading iPhone5,1", "Downloading iOS 6"),
    ("Downloading iPhone_7Plus_10.2.1", "Downloading the drivers for this iPhone"),
    ("Downloading iPhone_7Plus_10.3.3", "Downloading iOS 10.3.3"),
    ("Downloading", "Downloading the tools"),
    ("Resuming", "Downloading again after a hiccup"),
    ("Checking", "Checking the downloads"),
    ("Decrypted", "Unpacking iOS 6"),
    ("Staging iOS 6", "Putting iOS 6 together"),
    ("Building A10", "Adding the drivers for this iPhone"),
    ("Patching the kernel", "Almost done"),
    ("Restoring iPhone_7Plus_10.3.3", "Putting iOS 10.3.3 on the iPhone first"),
    ("Restoring", "Putting iOS 6 on the iPhone"),
    ("Setting up /private/var", "Getting the iPhone's storage ready"),
    ("Booting (try", "Starting iOS 6"),
)
# During a try the other tools talk too. Of their lines, only the ones with these words say something new.
LEAVE_IT = "Leave the iPhone plugged in and don't touch it."
RESTART = "The iPhone may need a restart here. If nothing changes for a minute,\npress the button and put it in DFU mode again."
TRY_MESSAGES = (
    ("checkm8 setup stage", "Getting into the iPhone (checkm8)", "This part often fails.\n" + RESTART),
    ("using gaster", "Getting into the iPhone (gaster)", "This part often fails.\n" + RESTART),
    ("Checkmate?", "That worked, sending files", LEAVE_IT),
    ("Found device in pwned DFU mode", "That worked, sending files", LEAVE_IT),
    ("Waiting for device to enter restore mode", "Waiting for restore mode",
     "It gets stuck here a lot. When it works, it takes about 20 seconds.\n" + RESTART),
    ("Connected to com.apple.mobile.restored", "Copying iOS to the iPhone",
     "It's past the part that gets stuck. This takes a few minutes."),
    ("USB: none", "Waiting for iOS 6",
     "It gets stuck here a lot. When it works, it takes about 15 seconds.\n"
     "If the iPhone still says \"Booting\" after 30, it needs a restart:\npress the button and put it in DFU mode again."),
)
FINISHED = {
    "build": ("iOS 6 is ready", "Next, put it on the iPhone."),
    "install": ("iOS 6 is on the iPhone", "Next, start the iPhone with step 3."),
    "boot": ("Your iPhone is starting", "The first time takes a few minutes. You can unplug it once you see iOS 6."),
}

class Readme(tk.Toplevel):
    """README.md in a window. It knows just the Markdown that file uses."""
    STYLES = {"#": dict(font=("", 24, "bold"), spacing3=6), "##": dict(font=("", 17, "bold"), spacing1=12, spacing3=4),
              "###": dict(font=("", 13, "bold"), spacing1=8), ">": dict(foreground=RED), "-": dict(lmargin1=10, lmargin2=24)}

    def __init__(self, parent):
        super().__init__(parent)
        self.title("Read me first")
        ttk.Button(self, text="Got it", command=self.destroy).pack(side="bottom", pady=14)
        text = tk.Text(self, width=76, height=36, wrap="word", font=("", 13), padx=28, pady=20, spacing2=3, highlightthickness=0)
        scroll = ttk.Scrollbar(self, command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(fill="both", expand=True)
        text.tag_configure("bold", font=("", 13, "bold"))
        for mark, style in self.STYLES.items():
            text.tag_configure(mark, **style)
        for line in README.read_text(encoding="utf-8").splitlines():
            mark = line.split(" ")[0]
            if mark in self.STYLES:
                line = line[len(mark) + 1:]
                if mark == "-":
                    line = "•  " + line
            line = re.sub(r"\[(.+?)\]\(.+?\)", r"\1", line)   # a link becomes its words
            for number, part in enumerate(line.split("**")):
                text.insert("end", part, (mark, "bold") if number % 2 else mark)
            text.insert("end", "\n")
        text.configure(state="disabled")

class DfuGuide(ttk.Frame):
    """A drawing of the iPhone that shows which buttons to hold, and for how long."""
    PARTS = (("Hold both buttons", 10, ("side", "volume")),
             ("Let go of the Side button.\nKeep holding Volume Down", 5, ("volume",)),
             ("Let go", 0, ()))

    def __init__(self, parent):
        super().__init__(parent)
        self.timer = None
        self.canvas = tk.Canvas(self, width=330, height=236, highlightthickness=0)
        self.canvas.pack()
        self.canvas.create_rectangle(105, 8, 225, 228, outline=TEXT, width=2)
        self.canvas.create_oval(155, 202, 175, 222, outline=TEXT)
        self.number = self.canvas.create_text(165, 110, fill=TEXT, font=("", 44, "bold"))
        self.buttons = {"side": (self.canvas.create_rectangle(226, 62, 232, 96, width=0),
                                 self.canvas.create_text(240, 79, text="Side button", anchor="w")),
                        "volume": (self.canvas.create_rectangle(98, 98, 104, 128, width=0),
                                   self.canvas.create_text(90, 113, text="Volume Down", anchor="e"))}
        self.words = ttk.Label(self, font=("", 15), justify="center")
        self.words.pack(pady=(8, 8))
        self.button = ttk.Button(self, command=lambda: self.count(0, self.PARTS[0][1]))
        self.button.pack()
        self.reset()

    def show(self, words, number, held):
        self.words["text"] = words
        self.canvas.itemconfigure(self.number, text=number)
        for name, items in self.buttons.items():
            for item in items:
                self.canvas.itemconfigure(item, fill=ACCENT if name in held else TEXT)

    def reset(self):
        if self.timer:
            self.after_cancel(self.timer)
            self.timer = None
        self.show("Plug in the iPhone, put your fingers on both\nbuttons, then start the countdown.", "", ("side", "volume"))
        self.button["text"] = "Start the countdown"

    def count(self, part, left):
        if self.timer:
            self.after_cancel(self.timer)
        words, _, held = self.PARTS[part]
        if left:
            self.show(words, left, held)
            self.timer = self.after(1000, self.count, part, left - 1)
        elif part + 1 < len(self.PARTS):
            self.count(part + 1, self.PARTS[part + 1][1])
        else:
            self.timer = None
            self.show("The screen should stay black. If you see an Apple logo,\nor nothing happens here, start the countdown again.", "", ())
        self.button["text"] = "Start the countdown again"

class Window(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("retrora1n")
        self.resizable(False, False)
        self.minsize(WIDTH, HEIGHT)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.process, self.lines = None, queue.Queue()
        self.home, self.working = ttk.Frame(self, padding=28), ttk.Frame(self, padding=28)
        self.make_home()
        self.make_working()
        self.show_home()
        if not README_SEEN.exists():
            self.after(300, self.show_readme)

    def show_readme(self):
        Readme(self).focus()
        README_SEEN.parent.mkdir(exist_ok=True)
        README_SEEN.touch()

    # ---- the three steps
    def make_home(self):
        top = ttk.Frame(self.home)
        top.pack(fill="x")
        ttk.Label(top, text="iOS 6 for the iPhone 7 Plus", font=("", 26, "bold")).pack(side="left")
        ttk.Button(top, text="Read me", command=self.show_readme).pack(side="right")
        self.space = ttk.Label(self.home, font=("", 15, "bold"), justify="left")
        self.space.pack(anchor="w", pady=(14, 2))
        self.space_after = ttk.Label(self.home)
        self.space_after.pack(anchor="w")
        ttk.Separator(self.home).pack(fill="x", pady=(16, 14))
        ttk.Label(self.home, text="Do the steps in order. The first two are only needed once.").pack(anchor="w", pady=(0, 6))
        self.steps = {}
        for number, action, title, words, command in (
            (1, "build", "Get iOS 6 ready", "Downloads iOS and puts iOS 6 together on this Mac.\nThe iPhone isn't needed yet.", self.build),
            (2, "install", "Put it on the iPhone", "Erases everything on the iPhone.\nTakes about half an hour, and several tries are normal.", self.install),
            (3, "boot", "Start the iPhone", "Needed every time the iPhone restarts.\nTurn its passcode off before you restart it.", self.boot)):
            row = ttk.Frame(self.home)
            row.pack(fill="x", pady=10)
            row.columnconfigure(1, weight=1)
            ttk.Label(row, text=number, font=("", 30, "bold"), width=2).grid(row=0, column=0, rowspan=2)
            ttk.Label(row, text=title, font=("", 16, "bold")).grid(row=0, column=1, sticky="w")
            ttk.Label(row, text=words).grid(row=1, column=1, sticky="w")
            self.steps[action] = ttk.Button(row, command=command, width=10)
            self.steps[action].grid(row=0, column=2, rowspan=2, padx=(12, 0))

    def show_home(self):
        self.working.pack_forget()
        self.home.pack(fill="both", expand=True)
        built = build.OUTPUT.is_file()
        installed = any(build.device.phone_dir(build.CACHE).glob("*-iBoot.img4"))
        downloads, missing, needed, free = build.space(build.CACHE, build.OUTPUT)
        self.set_step("build", "Done ✓" if built else "Start", not built and free >= needed)
        self.set_step("install", "Install", built)
        self.set_step("boot", "Start", installed)
        kept = downloads - (missing if built else 0) + build.IMAGE_SPACE
        self.space["text"] = "iOS 6 is ready on this Mac." if built else (
            f"This needs {needed / GB:.1f} GB on your Mac. You have {free / GB:.1f} GB free.")
        self.space["foreground"] = TEXT if free >= needed else RED
        self.space_after["text"] = (f"It uses {kept / GB:.1f} GB." if built else
                                    f"Afterwards {kept / GB:.1f} GB stays in use." if free >= needed else
                                    f"Free up {(needed - free) / GB:.1f} GB more, then open this again.")

    def set_step(self, action, text, enabled):
        self.steps[action].configure(text=text, state="normal" if enabled else "disabled")

    # ---- a step at work
    def make_working(self):
        self.headline = ttk.Label(self.working, font=("", 22, "bold"), wraplength=WIDTH - 56, justify="center")
        self.headline.pack(pady=(10, 6))
        self.detail = ttk.Label(self.working, wraplength=WIDTH - 90, justify="center")
        self.detail.pack(pady=(0, 14))
        self.middle = ttk.Frame(self.working)
        self.middle.pack()
        self.bar = ttk.Progressbar(self.middle, length=360)
        self.guide = DfuGuide(self.middle)
        row = ttk.Frame(self.working)
        row.pack(pady=(22, 0))
        self.skip = ttk.Button(row, text="It's stuck, try again", command=lambda: self.process.send_signal(signal.SIGINT))
        self.stop = ttk.Button(row, command=self.stop_step)
        self.details = ttk.Button(row, text="Details", command=self.toggle_log)
        self.stop.pack(side="left", padx=5)
        self.details.pack(side="left", padx=5)
        self.log = tk.Text(self.working, height=11, width=58, font=("Menlo", 11), state="disabled")

    def can_skip(self, yes):
        if yes:
            self.skip.pack(side="left", padx=5, before=self.stop)
        else:
            self.skip.pack_forget()

    def toggle_log(self):
        if self.log.winfo_manager():
            self.log.pack_forget()
        else:
            self.log.pack(pady=(16, 0))

    def say(self, headline, detail="", dfu=False, percent=None):
        """dfu shows the guide; otherwise a bar, moving on its own unless percent is known."""
        self.headline["text"], self.detail["text"] = headline, detail
        if dfu and not self.guide.winfo_manager():
            self.bar.pack_forget()
            self.guide.reset()
            self.guide.pack()
        elif not dfu:
            self.guide.pack_forget()
            self.bar.pack(pady=24)
            self.progress(percent)

    def progress(self, percent):
        if percent is None:
            self.bar.configure(mode="indeterminate")
            self.bar.start(100)   # not faster: that changes the Mac's USB timing, and checkm8 needs it exact
        else:
            self.bar.stop()
            self.bar.configure(mode="determinate", value=percent)

    def run(self, action, *options):
        self.action, self.error, self.failed_try, self.trying = action, "", False, ""
        self.home.pack_forget()
        self.working.pack(expand=True)
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.can_skip(False)
        self.stop["text"] = "Stop"
        self.say("One moment")
        self.process = subprocess.Popen([sys.executable, "-B", "-u", build.ROOT / "build.py", action, *options],
                                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, errors="replace")
        subprocess.Popen(["caffeinate", "-i", "-w", str(self.process.pid)])   # the Mac stays awake
        threading.Thread(target=self.read, args=(self.process,), daemon=True).start()
        self.after(100, self.poll)

    def read(self, process):
        for line in process.stdout:
            self.lines.put(line.strip())
        self.lines.put(None)

    def poll(self):
        while not self.lines.empty():
            line = self.lines.get()
            if line is None:
                return self.finished(self.process.wait())
            self.understand(line)
        self.after(100, self.poll)

    def understand(self, line):
        percent = re.search(r"(\d+\.\d)%$", line)
        if percent:
            return self.progress(float(percent[1]))
        if set(line) <= set("#=O- "):   # nothing, or a piece of curl's bar
            return
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")
        tries = re.search(r"\(try (\d+) of (\d+)\)", line)
        if tries:
            self.trying = f"Try {tries[1]} of {tries[2]}. "
            self.can_skip(True)   # until this try is over
        if line.startswith("error: "):
            self.error = line[7:]
        elif line == build.device.REPLUG:
            self.failed_try = True
        elif line.startswith("Waiting for DFU"):
            self.trying = ""
            self.can_skip(False)
            self.say("Put the iPhone in DFU mode", "That try didn't work, which is normal. Unplug the cable, plug it back in, "
                     "and do this again." if self.failed_try else "This lets the Mac talk to it directly.", dfu=True)
        elif self.trying and not tries:
            for part, headline, words in TRY_MESSAGES:
                if part in line:
                    self.say(headline, self.trying + words)
        else:
            for start, headline in MESSAGES:
                if line.startswith(start):
                    self.say(headline, self.trying and self.trying + LEAVE_IT)
                    break

    def finished(self, code):
        self.process = None
        if code == 0:
            self.say(*FINISHED[self.action], percent=100)
        elif self.stopping():
            return self.show_home()
        else:
            self.say("That didn't work", f"{self.error or 'Look at the details for the reason.'}\nIt's safe to go back and try again.", percent=0)
        self.can_skip(False)
        self.stop["text"] = "Back"

    # ---- the buttons
    def stopping(self):
        return self.stop["text"] == "Stopping…"

    def stop_step(self):
        if self.process:
            self.stop["text"] = "Stopping…"
            self.process.terminate()
        else:
            self.show_home()

    def build(self):
        self.run("build")

    def install(self):
        if not messagebox.askokcancel(message="Erase everything on the iPhone?", detail="This can't be undone.",
                                      icon="warning", default="cancel"):
            return
        on_1033 = messagebox.askyesno(message="Is iOS 10.3.3 on the iPhone right now?", detail="If you're not sure, choose No.",
                                      default="no")
        self.run("install", "--erase", *(["--on-1033"] if on_1033 else []))

    def boot(self):
        self.run("boot")

    def close(self):
        if self.process:
            if not messagebox.askokcancel(message="It's still working. Stop and close?", default="cancel"):
                return
            self.process.terminate()
        self.destroy()

if __name__ == "__main__":
    Window().mainloop()
