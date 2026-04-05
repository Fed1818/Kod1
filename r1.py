import subprocess
import keyboard
import ctypes
import threading
import time
import os
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import cv2
import numpy as np

# DPI FIX - чтобы координаты на экране совпадали с реальностью
ctypes.windll.user32.SetProcessDPIAware()

# ПУТЬ К ADB (Убедитесь, что он верный или ADB добавлен в PATH системы)
ADB = r"C:\adb\platform-tools\adb.exe"
EMU_W, EMU_H = 3840, 3000  # Внутреннее разрешение вашего эмулятора

class MacroApp:
    def __init__(self, root):
        self.root = root
        self.root.title("ADB AI-Macro Builder v4.1")
        self.root.geometry("500x700")
        self.root.attributes("-topmost", True)
        
        self.calib = {"x": None, "y": None, "w": None, "h": None}
        self.steps = []
        self.active_idx = None
        
        self._setup_ui()
        self._setup_hotkeys()

    def _setup_ui(self):
        top = tk.Frame(self.root, bg="#f0f0f0", pady=10)
        top.pack(fill="x")
        
        tk.Button(top, text="🎯 КАЛИБРОВКА (F1)", bg="#3498db", fg="white", 
                  command=self.start_calibration).pack(side="left", padx=10)
        
        tk.Button(top, text="➕ ДОБАВИТЬ ШАГ", bg="#2ecc71", fg="white", 
                  command=self.add_step).pack(side="left", padx=5)

        self.main_container = tk.Frame(self.root)
        self.main_container.pack(fill="both", expand=True, padx=5, pady=5)

        self.canvas = tk.Canvas(self.main_container, highlightthickness=0)
        self.scroll_y = ttk.Scrollbar(self.main_container, orient="vertical", command=self.canvas.yview)
        self.container = tk.Frame(self.canvas)
        
        self.canvas.create_window((0, 0), window=self.container, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scroll_y.set)
        
        self.scroll_y.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        
        self.container.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))

        bottom = tk.Frame(self.root, pady=10)
        bottom.pack(fill="x")
        tk.Button(bottom, text="▶ ЗАПУСТИТЬ ЦЕПОЧКУ (F10)", bg="#e67e22", fg="white", 
                  font=("Arial", 12, "bold"), command=self.run_macro_thread).pack(fill="x", padx=20)

    def add_step(self):
        idx = len(self.steps)
        frame = tk.Frame(self.container, relief="groove", bd=2, pady=5, padx=5)
        frame.pack(fill="x", padx=5, pady=3)
        
        tk.Label(frame, text=f"#{idx+1}", font=("Arial", 10, "bold")).pack(side="left")
        lbl_status = tk.Label(frame, text="Пусто", fg="gray", width=20)
        lbl_status.pack(side="left")
        
        tk.Label(frame, text="Пауза:").pack(side="left")
        ent_delay = tk.Entry(frame, width=5)
        ent_delay.insert(0, "1.0")
        ent_delay.pack(side="left", padx=5)
        
        btn_img = tk.Button(frame, text="🖼", command=lambda i=idx: self.select_image(i))
        btn_img.pack(side="left", padx=2)
        btn_sel = tk.Button(frame, text="🎯", command=lambda i=idx: self.set_active(i))
        btn_sel.pack(side="left", padx=2)
        btn_del = tk.Button(frame, text="🗑", command=lambda f=frame, i=idx: self.delete_step(i, f))
        btn_del.pack(side="right")
        
        self.steps.append({
            "coords": [None, None], "image_path": None, "delay": ent_delay,
            "label": lbl_status, "btn": btn_sel, "valid": True
        })
        self.set_active(idx)

    def select_image(self, idx):
        path = filedialog.askopenfilename(filetypes=[("Images", "*.png *.jpg *.bmp")])
        if path:
            self.steps[idx]["image_path"] = path
            self.steps[idx]["label"].config(text=os.path.basename(path), fg="blue")
            self.steps[idx]["coords"] = [None, None]

    def set_active(self, idx):
        for s in self.steps:
            if s["valid"]: s["btn"].config(bg="SystemButtonFace")
        if idx < len(self.steps):
            self.active_idx = idx
            self.steps[idx]["btn"].config(bg="#f1c40f")

    def delete_step(self, idx, frame):
        self.steps[idx]["valid"] = False
        frame.destroy()

    def get_adb_screenshot(self):
        try:
            # -p выводит данные в stdout, что позволяет не писать файл на диск
            process = subprocess.Popen([ADB, "shell", "screencap", "-p"], 
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            out, err = process.communicate()
            if not out or err:
                print("ОШИБКА: Эмулятор не отвечает. Проверьте ADB соединение.")
                return None
            
            img_array = np.frombuffer(out, dtype=np.uint8)
            if img_array.size == 0: return None
            return cv2.imdecode(img_array, cv2.IMREAD_COLOR)
        except Exception as e:
            print(f"Ошибка захвата: {e}")
            return None

    def find_and_click(self, step):
        if step["image_path"]:
            screen = self.get_adb_screenshot()
            if screen is None: return False
            
            template = cv2.imread(step["image_path"])
            if template is None: return False
            
            res = cv2.matchTemplate(screen, template, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            
            if max_val >= 0.8:
                h, w = template.shape[:2]
                ax, ay = max_loc[0] + w // 2, max_loc[1] + h // 2
                subprocess.run([ADB, "shell", "input", "tap", str(ax), str(ay)])
                print(f"Найдено: {os.path.basename(step['image_path'])} ({max_val:.2f})")
                return True
            return False
        
        elif step["coords"][0] is not None:
            ax, ay = step["coords"]
            subprocess.run([ADB, "shell", "input", "tap", str(ax), str(ay)])
            return True
        return False

    def execute_macro(self):
        print("Запуск цикла...")
        for step in self.steps:
            if not step["valid"]: continue
            self.find_and_click(step)
            try: wait = float(step["delay"].get())
            except: wait = 1.0
            time.sleep(wait)
        print("Цикл завершен.")

    def run_macro_thread(self):
        threading.Thread(target=self.execute_macro, daemon=True).start()

    def start_calibration(self):
        messagebox.showinfo("Инфо", "Наведи на ЛЕВЫЙ ВЕРХНИЙ угол и ОК")
        x1, y1 = self.get_mouse()
        messagebox.showinfo("Инфо", "Наведи на ПРАВЫЙ НИЖНИЙ угол и ОК")
        x2, y2 = self.get_mouse()
        self.calib = {"x": x1, "y": y1, "w": max(1, x2-x1), "h": max(1, y2-y1)}

    def get_mouse(self):
        pt = POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    def save_point(self):
        if not self.calib["w"] or self.active_idx is None: return
        mx, my = self.get_mouse()
        ax = int((mx - self.calib["x"]) * EMU_W / self.calib["w"])
        ay = int((my - self.calib["y"]) * EMU_H / self.calib["h"])
        step = self.steps[self.active_idx]
        step["coords"] = [ax, ay]
        step["image_path"] = None
        step["label"].config(text=f"XY: {ax},{ay}", fg="green")

    def _setup_hotkeys(self):
        keyboard.add_hotkey("F1", self.start_calibration)
        keyboard.add_hotkey("F8", self.save_point)
        keyboard.add_hotkey("F10", self.run_macro_thread)

class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

if __name__ == "__main__":
    root = tk.Tk()
    app = MacroApp(root)
    root.mainloop()



