
import os
import sys
import json
import time
import base64
import shutil
import subprocess
import ctypes
import wave
import tempfile
import tkinter as tk
from tkinter import messagebox, scrolledtext

try:
    from PIL import Image, ImageTk, ImageDraw
except ImportError:
    Image = ImageTk = ImageDraw = None

APP_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Bro")
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
STICKERS_DIR = os.path.join(os.path.dirname(__file__), "stickers", "denim")
TRANSPARENT_COLOR = "#010203"
TRANSPARENT_RGB = (1, 2, 3)
os.makedirs(APP_DIR, exist_ok=True)


def prepare_transparent_image(im):
    rgba = im.convert("RGBA")
    rgba.thumbnail((210, 250))
    r, g, b, a = rgba.split()
    mask = a.point(lambda v: 255 if v >= 160 else 0)
    b_safe = b.point(lambda v: 4 if v == TRANSPARENT_RGB[2] else v)
    fg = Image.merge("RGB", (r, g, b_safe))
    bg = Image.new("RGB", rgba.size, TRANSPARENT_RGB)
    return Image.composite(fg, bg, mask)

DEFAULT_CONFIG = {
    "userName": "Meganathan",
    "character": "denim",
    "waterIntervalMinutes": 45,
    "distractingSites": ["youtube.com", "instagram.com"],
    "nagAfterMinutes": 15,
    "closeAfterMinutes": 25,
    "warningSeconds": 60,
    "nagRepeatSeconds": 120,
    "breakResetMinutes": 10,
    "closeMode": "tabs",
    "fps": 24,
    "walking": True
}

def load_config():
    if not os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_CONFIG, f, indent=2)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = DEFAULT_CONFIG.copy()
            cfg.update(json.load(f))
            return cfg
    except Exception:
        return DEFAULT_CONFIG.copy()

CONFIG = load_config()

def active_window_title():
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value
    except Exception:
        return ""

def close_current_tab():
    try:
        ctypes.windll.user32.keybd_event(0x11, 0, 0, 0)  # CTRL down
        ctypes.windll.user32.keybd_event(0x57, 0, 0, 0)  # W down
        ctypes.windll.user32.keybd_event(0x57, 0, 2, 0)
        ctypes.windll.user32.keybd_event(0x11, 0, 2, 0)  # CTRL up
    except Exception as e:
        print("Could not close tab:", e)

def safe_name(name):
    return "".join(c for c in name if c.isalnum() or c in " _-.").strip()

class BroApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Bro")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-transparentcolor", TRANSPARENT_COLOR)
        self.root.configure(bg=TRANSPARENT_COLOR)

        self.w = 230
        self.h = 270
        self.x = 40
        self.y = max(50, root.winfo_screenheight() - self.h - 50)
        self.root.geometry(f"{self.w}x{self.h}+{self.x}+{self.y}")

        self.drag_offset = None
        self.water_count = 0
        self.distraction_start = None
        self.last_nag = 0
        self.warning_started = None
        self.chat_window = None
        self.chat_messages = []
        self.undo_log = []
        self.last_tidy = None

        self.canvas = tk.Canvas(root, width=self.w, height=self.h,
                                bg=TRANSPARENT_COLOR, highlightthickness=0)
        self.canvas.pack()
        self.canvas.bind("<Button-1>", self.on_click)
        self.canvas.bind("<Button-3>", self.menu)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.release)

        self.frames = self.load_frames()
        self.frame_index = 0
        self.show_frame()

        self.root.after(500, self.tick)
        self.root.after(1000, self.water_tick)

    def load_frames(self):
        frames = []
        candidates = [
            os.path.join(STICKERS_DIR, "idle.png"),
            os.path.join(STICKERS_DIR, "idle", "0001.png"),
            os.path.join(STICKERS_DIR, "walk", "0001.png"),
        ]
        for p in candidates:
            if os.path.exists(p) and Image:
                try:
                    with Image.open(p) as im:
                        frames.append(ImageTk.PhotoImage(prepare_transparent_image(im)))
                    break
                except Exception:
                    pass
        return frames

    def fallback_character(self):
        if not Image:
            return None
        im = Image.new("RGBA", (210, 250), (*TRANSPARENT_RGB, 0))
        d = ImageDraw.Draw(im)
        d.ellipse((65, 15, 145, 95), fill=(245, 205, 170, 255))
        d.rounded_rectangle((45, 80, 165, 210), 25, fill=(40, 90, 170, 255))
        d.rectangle((70, 205, 105, 245), fill=(30, 30, 30, 255))
        d.rectangle((105, 205, 140, 245), fill=(30, 30, 30, 255))
        d.ellipse((88, 48, 96, 56), fill=(20,20,20,255))
        d.ellipse((116, 48, 124, 56), fill=(20,20,20,255))
        return ImageTk.PhotoImage(prepare_transparent_image(im))

    def show_frame(self):
        self.canvas.delete("all")
        if self.frames:
            self.canvas.create_image(self.w//2, self.h//2, image=self.frames[self.frame_index], anchor="center")
        else:
            self.fallback = self.fallback_character()
            if self.fallback:
                self.canvas.create_image(self.w//2, self.h//2, image=self.fallback, anchor="center")
            self.canvas.create_text(self.w//2, self.h-15, text="Bro", fill="white", font=("Segoe UI", 10, "bold"))
        self.frame_index = (self.frame_index + 1) % max(1, len(self.frames))

    def on_click(self, event):
        self.open_chat()

    def drag(self, event):
        if self.drag_offset:
            x = self.root.winfo_pointerx() - self.drag_offset[0]
            y = self.root.winfo_pointery() - self.drag_offset[1]
            self.root.geometry(f"+{x}+{y}")

    def release(self, event):
        self.drag_offset = None

    def menu(self, event):
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="Remind me to drink now", command=self.water_reminder)
        m.add_command(label="Tidy Downloads", command=lambda: self.tidy_folder(os.path.join(os.path.expanduser("~"), "Downloads")))
        m.add_command(label="Clear chat", command=self.clear_chat)
        m.add_separator()
        m.add_command(label="Quit", command=self.root.destroy)
        m.tk_popup(event.x_root, event.y_root)

    def clear_chat(self):
        self.chat_messages = []
        if self.chat_window and self.chat_window.winfo_exists():
            for w in self.chat_window.winfo_children():
                w.destroy()
            self.build_chat_ui()

    def water_tick(self):
        interval = max(1, int(CONFIG.get("waterIntervalMinutes", 45))) * 60
        self.root.after(interval * 1000, self.water_reminder)

    def water_reminder(self):
        answer = messagebox.askyesno("Bro 💧", "Time to drink water!\n\nDid you drink water?")
        if answer:
            self.water_count += 1
            messagebox.showinfo("Bro", "Nice! 💧 Keep going, bro.")
        self.water_tick()

    def distraction_tick(self):
        title = active_window_title().lower()
        sites = [str(x).lower() for x in CONFIG.get("distractingSites", [])]
        distracting = any(s.replace(".com","") in title for s in sites)
        now = time.time()
        if distracting:
            if self.distraction_start is None:
                self.distraction_start = now
            elapsed = now - self.distraction_start
            nag = float(CONFIG.get("nagAfterMinutes", 15)) * 60
            close = float(CONFIG.get("closeAfterMinutes", 25)) * 60
            repeat = float(CONFIG.get("nagRepeatSeconds", 120))
            if elapsed >= nag and now - self.last_nag >= repeat:
                self.last_nag = now
                self.root.after(0, lambda: messagebox.showwarning("Bro", "Bro, you've been scrolling for a while. Take a break."))
            if elapsed >= close:
                self.distraction_start = None
                self.last_nag = 0
                self.root.after(0, close_current_tab)
        else:
            reset = float(CONFIG.get("breakResetMinutes", 10)) * 60
            if self.distraction_start and now - self.distraction_start >= reset:
                self.distraction_start = None
                self.last_nag = 0

    def tick(self):
        if CONFIG.get("walking", True):
            self.show_frame()
        self.distraction_tick()
        self.root.after(1000, self.tick)

    def open_chat(self):
        if self.chat_window and self.chat_window.winfo_exists():
            self.chat_window.lift()
            return
        self.chat_window = tk.Toplevel(self.root)
        self.chat_window.title("Bro Chat")
        self.chat_window.geometry("430x520")
        self.chat_window.attributes("-topmost", True)
        self.build_chat_ui()

    def build_chat_ui(self):
        if not self.chat_window:
            return
        frame = tk.Frame(self.chat_window)
        frame.pack(fill="both", expand=True, padx=10, pady=10)
        self.chat_box = scrolledtext.ScrolledText(frame, wrap="word", state="disabled")
        self.chat_box.pack(fill="both", expand=True)
        entry_frame = tk.Frame(frame)
        entry_frame.pack(fill="x", pady=(8,0))
        self.entry = tk.Entry(entry_frame)
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", lambda e: self.send_text())
        tk.Button(entry_frame, text="Send", command=self.send_text).pack(side="right", padx=(5,0))
        tk.Button(frame, text="Clear", command=self.clear_chat).pack(anchor="e", pady=5)
        self.render_chat()

    def render_chat(self):
        if not hasattr(self, "chat_box"):
            return
        self.chat_box.config(state="normal")
        self.chat_box.delete("1.0", "end")
        for who, msg in self.chat_messages:
            self.chat_box.insert("end", f"{who}: {msg}\n\n")
        self.chat_box.config(state="disabled")
        self.chat_box.see("end")

    def send_text(self):
        text = self.entry.get().strip()
        if not text:
            return
        self.entry.delete(0, "end")
        self.chat_messages.append(("You", text))
        self.render_chat()
        self.local_reply(text)

    def local_reply(self, text):
        low = text.lower().strip()
        name = CONFIG.get("userName", "bro")
        if "undo" in low:
            self.undo_tidy()
            self.add_reply(f"Undid the last tidy for you, {name}.")
        elif "tidy" in low or "clean" in low or "sort" in low:
            downloads = os.path.join(os.path.expanduser("~"), "Downloads")
            self.add_reply("Opening tidy for your Downloads folder, bro.")
            self.tidy_folder(downloads)
        elif "water" in low or "drank" in low or "drink" in low:
            self.water_count += 1
            self.add_reply(f"Nice, bro! Water count today: {self.water_count}.")
        elif "help" in low or "command" in low:
            self.add_reply("You can type 'tidy', 'undo', or 'water', bro.")
        elif any(greet in low for greet in ("hi", "hello", "hey", "bro", "vanakkam")):
            self.add_reply(f"Hey {name}! How's it going, bro? Type 'help' if you need commands.")
        else:
            self.add_reply("I'm right here, bro. Try 'tidy', 'undo', 'water', or 'help'.")

    def add_reply(self, reply):
        self.chat_messages.append(("Bro", str(reply)))
        self.render_chat()

    def tidy_folder(self, folder):
        folder = os.path.expandvars(os.path.expanduser(folder))
        if not os.path.isdir(folder):
            messagebox.showerror("Bro", f"Folder not found:\n{folder}")
            return
        files = [os.path.join(folder, f) for f in os.listdir(folder) if os.path.isfile(os.path.join(folder, f))]
        if not files:
            messagebox.showinfo("Bro", "Nothing to tidy here, bro.")
            return
        ok = messagebox.askyesno("Bro", f"I found {len(files)} files.\n\nSort them into Images, Videos, Audio, Documents and Archives?")
        if not ok:
            return
        categories = {
            "Images": {".jpg",".jpeg",".png",".gif",".webp",".bmp"},
            "Videos": {".mp4",".mkv",".mov",".avi",".webm"},
            "Audio": {".mp3",".wav",".flac",".m4a",".aac"},
            "Documents": {".pdf",".doc",".docx",".txt",".ppt",".pptx",".xls",".xlsx",".csv"},
            "Archives": {".zip",".rar",".7z",".tar",".gz"}
        }
        moves = []
        for src in files:
            ext = os.path.splitext(src)[1].lower()
            dest_dir = next((os.path.join(folder, k) for k,v in categories.items() if ext in v), None)
            if not dest_dir:
                continue
            os.makedirs(dest_dir, exist_ok=True)
            dest = os.path.join(dest_dir, os.path.basename(src))
            if os.path.exists(dest):
                stem, ex = os.path.splitext(os.path.basename(src))
                dest = os.path.join(dest_dir, stem + "_" + str(int(time.time()*1000)) + ex)
            try:
                shutil.move(src, dest)
                moves.append((src, dest))
            except Exception:
                pass
        self.last_tidy = moves
        messagebox.showinfo("Bro", f"Done. Moved {len(moves)} files.\nUse the chat command 'undo' or right-click → Clear chat only clears messages.")

    def undo_tidy(self):
        if not self.last_tidy:
            messagebox.showinfo("Bro", "Nothing to undo.")
            return
        count = 0
        for src, dest in reversed(self.last_tidy):
            try:
                if os.path.exists(dest):
                    os.makedirs(os.path.dirname(src), exist_ok=True)
                    shutil.move(dest, src)
                    count += 1
            except Exception:
                pass
        self.last_tidy = None
        messagebox.showinfo("Bro", f"Undo complete. Restored {count} files.")

def ensure_single_instance():
    try:
        mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\BroDesktopCompanionMutex")
        if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return None
        return mutex
    except Exception:
        return True


def relaunch_in_venv_if_needed():
    if Image is not None:
        return
    venv_python = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".venv", "Scripts", "python.exe")
    if os.path.isfile(venv_python) and os.path.normcase(os.path.abspath(sys.executable)) != os.path.normcase(os.path.abspath(venv_python)):
        os.execv(venv_python, [venv_python, os.path.abspath(__file__), *sys.argv[1:]])


if __name__ == "__main__":
    relaunch_in_venv_if_needed()
    _instance_mutex = ensure_single_instance()
    if _instance_mutex is None:
        raise SystemExit(0)
    root = tk.Tk()
    app = BroApp(root)
    root.mainloop()
