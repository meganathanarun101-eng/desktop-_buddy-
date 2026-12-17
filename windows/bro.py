
import os
import sys
import json
import time
import glob
import threading
import shutil
import ctypes
import tkinter as tk
from tkinter import messagebox, scrolledtext

try:
    from PIL import Image, ImageTk, ImageDraw
except ImportError:
    Image = ImageTk = ImageDraw = None

APP_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Bro")
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
PID_PATH = os.path.join(APP_DIR, "bro.pid")
STICKERS_DIR = os.path.join(os.path.dirname(__file__), "stickers", "denim")
TRANSPARENT_COLOR = "#010203"
TRANSPARENT_RGB = (1, 2, 3)
os.makedirs(APP_DIR, exist_ok=True)


def cache_dir_for(target_height):
    return os.path.join(APP_DIR, "cache", f"denim_{target_height}")


def prepare_transparent_image(im, target_height=140):
    rgba = im.convert("RGBA")
    alpha = rgba.getchannel("A")
    hard_mask = alpha.point(lambda v: 255 if v >= 160 else 0)
    bbox = hard_mask.getbbox()
    if bbox:
        pad = 2
        x0 = max(0, bbox[0] - pad)
        y0 = max(0, bbox[1] - pad)
        x1 = min(rgba.width, bbox[2] + pad)
        y1 = min(rgba.height, bbox[3] + pad)
        rgba = rgba.crop((x0, y0, x1, y1))
        hard_mask = hard_mask.crop((x0, y0, x1, y1))
    max_w = max(120, int(target_height * 0.85))
    rgba.thumbnail((max_w, target_height))
    hard_mask = hard_mask.resize(rgba.size, Image.Resampling.NEAREST)
    r, g, b, _ = rgba.split()
    b_safe = b.point(lambda v: 4 if v == TRANSPARENT_RGB[2] else v)
    fg = Image.merge("RGB", (r, g, b_safe))
    bg = Image.new("RGB", rgba.size, TRANSPARENT_RGB)
    return Image.composite(fg, bg, hard_mask)


def load_or_cache_frame(src_path, cache_path, target_height=140):
    if os.path.exists(cache_path):
        try:
            if os.path.getmtime(cache_path) >= os.path.getmtime(src_path):
                with Image.open(cache_path) as cached:
                    return cached.convert("RGB")
        except Exception:
            pass
    with Image.open(src_path) as im:
        processed = prepare_transparent_image(im, target_height)
    try:
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        processed.save(cache_path, "PNG")
    except Exception:
        pass
    return processed

DEFAULT_CONFIG = {
    "userName": "Meganathan",
    "character": "denim",
    "characterHeight": 140,
    "waterIntervalMinutes": 45,
    "distractingSites": ["youtube.com", "instagram.com"],
    "nagAfterMinutes": 15,
    "closeAfterMinutes": 25,
    "warningSeconds": 60,
    "nagRepeatSeconds": 120,
    "breakResetMinutes": 10,
    "closeMode": "tabs",
    "fps": 24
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

        self.char_height = max(80, min(700, int(CONFIG.get("characterHeight", 140))))
        self.w = max(140, int(self.char_height * 0.85) + 20)
        self.h = self.char_height + 20
        self.screen_w = root.winfo_screenwidth()
        self.screen_h = root.winfo_screenheight()
        self.x = 40
        self.y = max(50, self.screen_h - self.h - 50)
        self.root.geometry(f"{self.w}x{self.h}+{self.x}+{self.y}")

        self.drag_offset = None
        self.drag_start = None
        self.dragging = False
        self.water_count = 0
        self.distraction_start = None
        self.last_nag = 0
        self.warning_started = None
        self.chat_window = None
        self.chat_messages = []
        self.undo_log = []
        self.last_tidy = None

        self.poses = {}
        self.pending_poses = {}
        self.load_gen = 0
        self.pose = "idle"
        self.pose_until = None
        self.pose_loop = True
        self.frame_index = 0
        self.frame_ms = max(20, int(1000 / max(1, int(CONFIG.get("fps", 24)))))

        self.canvas = tk.Canvas(root, width=self.w, height=self.h,
                                bg=TRANSPARENT_COLOR, highlightthickness=0)
        self.canvas.pack()
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.canvas.bind("<Button-3>", self.menu)

        self.load_static_poses()
        self.show_frame()

        threading.Thread(
            target=self.load_animated_poses_bg,
            args=(self.load_gen, self.char_height),
            daemon=True,
        ).start()
        self.root.after(self.frame_ms, self.animate_tick)
        self.root.after(1000, self.distraction_tick_loop)
        self.root.after(1000, self.water_tick)

    def load_static_poses(self):
        if not Image:
            return
        cache_dir = cache_dir_for(self.char_height)
        for name in ("idle", "warn", "angry"):
            p = os.path.join(STICKERS_DIR, f"{name}.png")
            if os.path.exists(p):
                try:
                    c = os.path.join(cache_dir, f"{name}.png")
                    im = load_or_cache_frame(p, c, self.char_height)
                    self.poses[name] = [ImageTk.PhotoImage(im)]
                except Exception:
                    pass
        if "idle" not in self.poses:
            alt = os.path.join(STICKERS_DIR, "idle", "0001.png")
            if os.path.exists(alt):
                try:
                    with Image.open(alt) as im:
                        self.poses["idle"] = [ImageTk.PhotoImage(prepare_transparent_image(im, self.char_height))]
                except Exception:
                    pass

    def load_animated_poses_bg(self, gen=None, target_height=None):
        if not Image:
            return
        if gen is None:
            gen = self.load_gen
        if target_height is None:
            target_height = self.char_height
        cache_dir = cache_dir_for(target_height)
        for pose in ("happy", "water"):
            if gen != self.load_gen:
                return
            folder = os.path.join(STICKERS_DIR, pose)
            files = sorted(glob.glob(os.path.join(folder, "*.png")))
            if not files:
                continue
            loaded = []
            for p in files:
                if gen != self.load_gen:
                    return
                try:
                    c = os.path.join(cache_dir, pose, os.path.basename(p))
                    loaded.append(load_or_cache_frame(p, c, target_height))
                except Exception:
                    pass
            if loaded and gen == self.load_gen:
                self.pending_poses[pose] = (gen, loaded)

    def flush_pending_poses(self):
        if not self.pending_poses:
            return
        for key in list(self.pending_poses.keys()):
            gen, imgs = self.pending_poses.pop(key)
            if gen != self.load_gen:
                continue
            self.poses[key] = [ImageTk.PhotoImage(img) for img in imgs]

    def set_pose(self, pose, duration=None, loop=True):
        if pose not in self.poses:
            return
        if self.pose != pose:
            self.pose = pose
            self.frame_index = 0
        self.pose_loop = loop
        self.pose_until = (time.time() + duration) if duration else None

    def current_frames(self):
        return self.poses.get(self.pose) or self.poses.get("idle") or []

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
        frames = self.current_frames()
        if frames:
            idx = self.frame_index % len(frames)
            self.canvas.create_image(self.w // 2, self.h - 10, image=frames[idx], anchor="s")
            if self.pose_loop:
                self.frame_index = (idx + 1) % len(frames)
            else:
                if idx + 1 < len(frames):
                    self.frame_index = idx + 1
                else:
                    self.set_pose("idle")
        else:
            self.fallback = self.fallback_character()
            if self.fallback:
                self.canvas.create_image(self.w // 2, self.h // 2, image=self.fallback, anchor="center")
            self.canvas.create_text(self.w // 2, self.h - 15, text="Bro", fill="white", font=("Segoe UI", 10, "bold"))

    def on_press(self, event):
        self.drag_start = (event.x_root, event.y_root)
        self.drag_offset = (event.x_root - self.x, event.y_root - self.y)
        self.dragging = False

    def drag(self, event):
        if self.drag_offset and self.drag_start:
            dx = abs(event.x_root - self.drag_start[0])
            dy = abs(event.y_root - self.drag_start[1])
            if dx > 4 or dy > 4:
                self.dragging = True
            if self.dragging:
                self.x = max(0, min(self.screen_w - self.w, event.x_root - self.drag_offset[0]))
                self.y = max(0, min(self.screen_h - self.h, event.y_root - self.drag_offset[1]))
                self.root.geometry(f"+{self.x}+{self.y}")

    def release(self, event):
        was_dragging = self.dragging
        self.drag_offset = None
        self.drag_start = None
        self.dragging = False
        if not was_dragging:
            self.set_pose("happy", loop=False)
            self.open_chat()

    def set_size(self, target_height):
        target_height = max(80, min(700, int(target_height)))
        bottom = self.y + self.h
        self.char_height = target_height
        self.w = max(140, int(target_height * 0.85) + 20)
        self.h = target_height + 20
        self.x = max(0, min(self.screen_w - self.w, self.x))
        self.y = max(0, min(self.screen_h - self.h, bottom - self.h))
        self.canvas.config(width=self.w, height=self.h)
        self.root.geometry(f"{self.w}x{self.h}+{self.x}+{self.y}")

        CONFIG["characterHeight"] = target_height
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(CONFIG, f, indent=2)
        except Exception:
            pass

        self.load_gen += 1
        self.poses.clear()
        self.pending_poses.clear()
        self.pose = "idle"
        self.pose_until = None
        self.frame_index = 0
        self.load_static_poses()
        self.show_frame()
        threading.Thread(
            target=self.load_animated_poses_bg,
            args=(self.load_gen, self.char_height),
            daemon=True,
        ).start()

    def menu(self, event):
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="Remind me to drink now", command=self.water_reminder)
        m.add_command(label="Tidy Downloads", command=lambda: self.tidy_folder(os.path.join(os.path.expanduser("~"), "Downloads")))
        size_menu = tk.Menu(m, tearoff=0)
        size_menu.add_command(label="Tiny (140px)", command=lambda: self.set_size(140))
        size_menu.add_command(label="Small (200px)", command=lambda: self.set_size(200))
        size_menu.add_command(label="Medium (280px)", command=lambda: self.set_size(280))
        size_menu.add_command(label="Large (380px)", command=lambda: self.set_size(380))
        m.add_cascade(label="Size", menu=size_menu)
        react = tk.Menu(m, tearoff=0)
        react.add_command(label="Idle", command=lambda: self.set_pose("idle"))
        react.add_command(label="Happy", command=lambda: self.set_pose("happy", loop=False))
        react.add_command(label="Water", command=lambda: self.set_pose("water", loop=False))
        react.add_command(label="Warn", command=lambda: self.set_pose("warn", duration=4.0))
        react.add_command(label="Angry", command=lambda: self.set_pose("angry", duration=4.0))
        m.add_cascade(label="Reactions", menu=react)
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
        self.set_pose("water", loop=True)
        answer = messagebox.askyesno("Bro 💧", "Time to drink water!\n\nDid you drink water?")
        if answer:
            self.water_count += 1
            self.set_pose("happy", loop=False)
            messagebox.showinfo("Bro", "Nice! 💧 Keep going, bro.")
        else:
            self.set_pose("warn", duration=4.0)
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
            if elapsed >= close:
                self.set_pose("angry", duration=5.0)
                self.distraction_start = None
                self.last_nag = 0
                self.root.after(0, close_current_tab)
            elif elapsed >= nag:
                self.set_pose("warn", duration=5.0)
                if now - self.last_nag >= repeat:
                    self.last_nag = now
                    self.root.after(0, lambda: messagebox.showwarning("Bro", "Bro, you've been scrolling for a while. Take a break."))
        else:
            reset = float(CONFIG.get("breakResetMinutes", 10)) * 60
            if self.distraction_start and now - self.distraction_start >= reset:
                self.distraction_start = None
                self.last_nag = 0

    def distraction_tick_loop(self):
        self.distraction_tick()
        self.root.after(1000, self.distraction_tick_loop)

    def animate_tick(self):
        self.flush_pending_poses()
        now = time.time()
        if self.pose_until and now >= self.pose_until:
            self.set_pose("idle")

        self.show_frame()
        self.root.after(self.frame_ms, self.animate_tick)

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
            self.set_pose("happy", loop=False)
            self.add_reply(f"Undid the last tidy for you, {name}.")
        elif "tidy" in low or "clean" in low or "sort" in low:
            downloads = os.path.join(os.path.expanduser("~"), "Downloads")
            self.add_reply("Opening tidy for your Downloads folder, bro.")
            self.tidy_folder(downloads)
            self.set_pose("happy", loop=False)
        elif "water" in low or "drank" in low or "drink" in low:
            self.water_count += 1
            self.set_pose("water", loop=False)
            self.add_reply(f"Nice, bro! Water count today: {self.water_count}.")
        elif "warn" in low:
            self.set_pose("warn", duration=4.0)
            self.add_reply("Careful bro, focus mode on!")
        elif "angry" in low or "mad" in low:
            self.set_pose("angry", duration=4.0)
            self.add_reply("Hey! Get back to work, bro!")
        elif "help" in low or "command" in low:
            self.add_reply("Try 'happy', 'water', 'warn', 'angry', 'tidy', or 'undo', bro.")
        elif any(word in low for word in ("hi", "hello", "hey", "bro", "vanakkam", "happy", "nice", "super", "thanks")):
            self.set_pose("happy", loop=False)
            self.add_reply(f"Hey {name}! How's it going, bro?")
        else:
            self.set_pose("happy", loop=False)
            self.add_reply("I'm right here, bro. Type 'help' to see reactions and commands.")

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

def replace_previous_instance():
    if os.path.exists(PID_PATH):
        try:
            old_pid = int(open(PID_PATH, "r", encoding="utf-8").read().strip())
            if old_pid > 0 and old_pid != os.getpid():
                handle = ctypes.windll.kernel32.OpenProcess(0x1001, False, old_pid)  # TERMINATE | QUERY_LIMITED_INFORMATION
                if handle:
                    try:
                        buf = ctypes.create_unicode_buffer(512)
                        size = ctypes.c_uint(len(buf))
                        if ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                            if "python" in buf.value.lower():
                                ctypes.windll.kernel32.TerminateProcess(handle, 0)
                    finally:
                        ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            pass
    try:
        with open(PID_PATH, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass


def relaunch_in_venv_if_needed():
    if Image is not None:
        return
    venv_python = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".venv", "Scripts", "python.exe")
    if os.path.isfile(venv_python) and os.path.normcase(os.path.abspath(sys.executable)) != os.path.normcase(os.path.abspath(venv_python)):
        os.execv(venv_python, [venv_python, os.path.abspath(__file__), *sys.argv[1:]])


if __name__ == "__main__":
    relaunch_in_venv_if_needed()
    replace_previous_instance()
    root = tk.Tk()
    app = BroApp(root)
    root.mainloop()
