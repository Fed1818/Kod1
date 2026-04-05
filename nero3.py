import cv2
import mss
import numpy as np
import os
import tkinter as tk
from tkinter import scrolledtext
import threading
import time
import json
import ctypes
import pytesseract  # Библиотека для распознавания текста

# УКАЖИ ПУТЬ К ТВОЕМУ TESSERACT (ОБЯЗАТЕЛЬНО)
pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except:
    pass

class StandoffBotOCR:
    def __init__(self):
        self.config_file = 'standoff_config.json'
        self.running = False
        self.config = self.load_config()

        self.root = tk.Tk()
        self.root.title("Standoff OCR Sniper")
        self.root.geometry("500x700")
        self.root.configure(bg='#121212')

        self.setup_ui()

    def load_config(self):
        default = {
            'first_slot': {'top': 440, 'left': 1250, 'width': 220, 'height': 50},
            'slot_count': 5,
            'slot_step': 165
        }
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, 'r') as f:
                    return {**default, **json.load(f)}
            except: return default
        return default

    def save_config(self):
        try:
            self.config['slot_count'] = int(self.slot_count_var.get())
            self.config['slot_step'] = int(self.slot_step_var.get())
            with open(self.config_file, 'w') as f:
                json.dump(self.config, f, indent=2)
        except: pass

    def setup_ui(self):
        main = tk.Frame(self.root, bg='#121212')
        main.pack(fill='both', expand=True, padx=10, pady=10)

        # Настройки
        f_sets = tk.Frame(main, bg='#121212')
        f_sets.pack(fill='x', pady=5)
        
        tk.Label(f_sets, text="Слотов:", fg='white', bg='#121212').grid(row=0, column=0)
        self.slot_count_var = tk.Entry(f_sets, width=5)
        self.slot_count_var.insert(0, str(self.config['slot_count']))
        self.slot_count_var.grid(row=0, column=1, padx=5)

        tk.Label(f_sets, text="Шаг (px):", fg='white', bg='#121212').grid(row=0, column=2)
        self.slot_step_var = tk.Entry(f_sets, width=8)
        self.slot_step_var.insert(0, str(self.config['slot_step']))
        self.slot_step_var.grid(row=0, column=3, padx=5)

        # Кнопки
        tk.Button(main, text="1. ВЫДЕЛИТЬ ОБЛАСТЬ ЦЕНЫ", command=self.calibrate, bg='#2c3e50', fg='white').pack(fill='x', pady=5)
        tk.Button(main, text="🔍 ПРОВЕРИТЬ ЧТЕНИЕ (ТЕСТ)", command=self.test_ocr, bg='#16a085', fg='white').pack(fill='x', pady=5)
        
        self.btn_run = tk.Button(main, text="СТАРТ", bg='#27ae60', fg='white', font=('Arial', 12, 'bold'), command=self.toggle_scan)
        self.btn_run.pack(fill='x', pady=10)

        self.debug_area = scrolledtext.ScrolledText(main, height=20, bg='black', fg='#00ff00', font=('Consolas', 10))
        self.debug_area.pack(fill='both', expand=True)

    def log(self, msg):
        self.debug_area.insert(tk.END, msg + "\n")
        self.debug_area.see(tk.END)

    def preprocess_for_ocr(self, img):
        """Улучшенная подготовка картинки специально для OCR"""
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        # Увеличиваем картинку в 2 раза (OCR лучше видит крупные символы)
        gray = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        # Инвертируем, чтобы текст был черным на белом фоне (стандарт для Tesseract)
        _, thresh = cv2.threshold(gray, 150, 255, cv2.THRESH_BINARY_INV)
        return thresh

    def read_price(self, img):
        processed = self.preprocess_for_ocr(img)
        # Настройки: --psm 7 (одна строка текста), --oem 3 (новый движок), только цифры и точка
        config = r'--psm 7 --oem 3 -c tessedit_char_whitelist=0123456789.'
        text = pytesseract.image_to_string(processed, config=config)
        return text.strip()

    def scan_loop(self):
        with mss.mss() as sct:
            while self.running:
                try:
                    fs = self.config['first_slot']
                    step = int(self.slot_step_var.get())
                    count = int(self.slot_count_var.get())
                    
                    full_region = {"top": fs['top'], "left": fs['left'], "width": fs['width'], "height": (count-1)*step + fs['height']}
                    screen = np.array(sct.grab(full_region))
                    frame = cv2.cvtColor(screen, cv2.COLOR_BGRA2BGR)
                    
                    self.root.after(0, self.log, f"--- {time.strftime('%H:%M:%S')} ---")
                    for i in range(count):
                        y = i * step
                        slot_img = frame[y:y+fs['height'], 0:fs['width']]
                        price = self.read_price(slot_img)
                        self.root.after(0, self.log, f"Слот {i+1}: {price}")
                    
                except Exception as e:
                    self.root.after(0, self.log, f"Ошибка OCR: {e}")
                time.sleep(1) # OCR требует времени, не частим

    def toggle_scan(self):
        self.running = not self.running
        if self.running:
            self.save_config()
            self.btn_run.config(text="СТОП", bg='red')
            threading.Thread(target=self.scan_loop, daemon=True).start()
        else:
            self.btn_run.config(text="СТАРТ", bg='#27ae60')

    def calibrate(self):
        with mss.mss() as sct:
            img = np.array(sct.grab(sct.monitors[1]))
            roi = cv2.selectROI("Выделите область цены", cv2.cvtColor(img, cv2.COLOR_BGRA2BGR), False)
            cv2.destroyAllWindows()
            if roi[2] > 5:
                self.config['first_slot'] = {'left': int(roi[0]), 'top': int(roi[1]), 'width': int(roi[2]), 'height': int(roi[3])}
                self.save_config()

    def test_ocr(self):
        with mss.mss() as sct:
            fs = self.config['first_slot']
            frame = cv2.cvtColor(np.array(sct.grab(fs)), cv2.COLOR_BGRA2BGR)
            processed = self.preprocess_for_ocr(frame)
            price = self.read_price(frame)
            cv2.imshow(f"OCR SEES: {price}", processed)
            cv2.waitKey(0)
            cv2.destroyAllWindows()

if __name__ == "__main__":
    StandoffBotOCR().root.mainloop()



