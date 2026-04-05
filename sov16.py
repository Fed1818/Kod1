import pyautogui
import json
import os
import time
import tkinter as tk
from tkinter import messagebox, ttk, scrolledtext, filedialog
from PIL import ImageGrab
import cv2
import numpy as np
import threading
import mss
import pytesseract
import subprocess
import keyboard
import ctypes
import urllib.request
import urllib.parse
import json as json_lib
from collections import deque
from datetime import datetime
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
import sys
import traceback

# Путь к Tesseract
pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

# DPI Fix
ctypes.windll.user32.SetProcessDPIAware()

# Константы
ADB = r"C:\adb\platform-tools\adb.exe"
EMU_W, EMU_H = 3840, 3000
PRESETS_FILE = "advanced_settings.json"

# Проверяем доступность файла настроек
try:
    # Пробуем создать файл если его нет
    if not os.path.exists(PRESETS_FILE):
        with open(PRESETS_FILE, 'w', encoding='utf-8') as f:
            json.dump({}, f)
except Exception as e:
    # Если не можем создать в текущей папке, используем temp
    temp_dir = tempfile.gettempdir()
    PRESETS_FILE = os.path.join(temp_dir, "advanced_settings.json")
    print(f"Используем временный файл: {PRESETS_FILE}")

class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

class StickerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Sticker Vision Pro")
        self.root.geometry("420x780")
        self.root.configure(bg='#2c3e50')
        
        self.is_running = False
        self.stop_loop = threading.Event()
        self.purchase_in_progress = False
        self.purchase_completed = False
        self.waiting_for_confirm = False
        self.current_purchase_slot = -1
        self.sticker_areas = []
        self.slot_height = tk.IntVar(value=85)
        
        # ADB пайп для мгновенных команд
        self.adb_pipe = None
        self.adb_lock = threading.Lock()
        
        # Тредпул для параллельного OCR
        self.ocr_executor = None
        
        # Настройки OCR и цикла
        self.ocr_config = {
            'top': 440, 'left': 1250, 'width': 220, 'height': 50,
            'slot_count': 5, 'ocr_step': 165
        }
        
        # Кэш цветов
        self.color_cache = {}
        self.cache_duration = 0.02
        
        # Макросы
        self.calib = {"x": None, "y": None, "w": None, "h": None}
        self.macro_steps = []
        self.active_macro_idx = None
        self.macro_slots_count = self.ocr_config['slot_count']
        
        # Настройки условий для наклеек
        self.conditions = {
            'enabled': tk.BooleanVar(value=False),
            'sticker_1': {'enabled': tk.BooleanVar(value=False), 'price_max': tk.StringVar(value='100')},
            'sticker_2': {'enabled': tk.BooleanVar(value=False), 'price_max': tk.StringVar(value='100')},
            'sticker_3': {'enabled': tk.BooleanVar(value=False), 'price_max': tk.StringVar(value='100')},
            'sticker_4': {'enabled': tk.BooleanVar(value=False), 'price_max': tk.StringVar(value='100')},
            'use_confirm': tk.BooleanVar(value=True)
        }
        
        # Настройки скорости
        self.loop_speed = tk.DoubleVar(value=1.0)
        
        # Telegram настройки
        self.telegram_config = {
            'enabled': tk.BooleanVar(value=False),
            'token': tk.StringVar(value=''),
            'chat_id': tk.StringVar(value=''),
            'notify_purchases': tk.BooleanVar(value=True),
            'notify_errors': tk.BooleanVar(value=True)
        }
        
        # Флаги
        self.test_mode = False
        self.last_click_result = ""
        
        # Создаем UI
        self.setup_ui()
        
        self.log("🔄 Инициализация приложения...")
        
        self.load_settings()
        self.update_thread_pool()
        self.setup_hotkeys()
        
        # ADB инициализация с задержкой
        self.root.after(1000, self.init_adb_pipe)
        
        # Прошивка эмулятора через 3 секунды
        self.root.after(3000, self.flash_emulator)
    
    def check_all_slots_simultaneously(self, frame):
        """Мониторинг всех слотов одновременно через потоки"""
        with ThreadPoolExecutor(max_workers=5) as executor:
            # Запускаем проверку каждого слота как отдельную задачу
            futures = [executor.submit(self.process_single_slot, i, frame) for i in range(5)]
            for future in as_completed(futures):
                future.result() # Получаем результат (или ошибку) каждого потока

    def fix_stuck_checkbox(self, frame):
        """Проверка и снятие зависшей галочки"""
        # Задайте координаты вашей галочки (x1, y1, x2, y2)
        check_area = frame[100:150, 200:250] 
        
        # Считаем среднюю яркость или ищем конкретный цвет
        avg_color = np.mean(check_area) 
        
        if avg_color > 200: # Условие: если область слишком светлая (галочка стоит)
            self.log("Обнаружена зависшая галочка! Снимаю...")
            self.tap_adb(225, 125) # Координаты клика по галочке
            time.sleep(0.2) # Пауза, чтобы игра успела отреагировать
    
    def update_thread_pool(self):
        """Обновление тредпула при изменении количества слотов"""
        if self.ocr_executor:
            self.ocr_executor.shutdown(wait=False)
        self.ocr_executor = ThreadPoolExecutor(max_workers=self.ocr_config['slot_count'])
        self.log(f"✅ Тредпул обновлен: {self.ocr_config['slot_count']} workers")
    
    def check_adb_available(self):
        """Проверка доступности ADB"""
        try:
            if not os.path.exists(ADB):
                self.log(f"❌ ADB не найден по пути: {ADB}")
                return False
            
            self.log("🔄 Проверка ADB...")
            result = subprocess.run([ADB, "version"], 
                                   capture_output=True, 
                                   text=True, 
                                   timeout=5)
            if result.returncode == 0:
                version_line = result.stdout.splitlines()[0] if result.stdout else "OK"
                self.log(f"✅ ADB найден: {version_line}")
                return True
            else:
                self.log(f"❌ ADB не отвечает")
                return False
        except subprocess.TimeoutExpired:
            self.log("❌ ADB таймаут")
            return False
        except Exception as e:
            self.log(f"❌ Ошибка проверки ADB: {e}")
            return False
    
    def init_adb_pipe(self):
        """Инициализация постоянного ADB пайпа"""
        with self.adb_lock:
            try:
                self.log("🔄 Инициализация ADB...")
                
                if not self.check_adb_available():
                    self.log("⚠ ADB не доступен, некоторые функции будут ограничены")
                    return
                
                try:
                    subprocess.run([ADB, "kill-server"], 
                                 capture_output=True, 
                                 timeout=5)
                    time.sleep(1)
                    self.log("✅ ADB сервер остановлен")
                except:
                    pass
                
                self.log("🔄 Запуск ADB сервера...")
                result = subprocess.run([ADB, "start-server"], 
                                      capture_output=True, 
                                      text=True, 
                                      timeout=10)
                
                if result.returncode != 0:
                    self.log(f"❌ Ошибка запуска ADB: {result.stderr}")
                    return
                
                self.log("✅ ADB сервер запущен")
                time.sleep(1)
                
                devices = subprocess.run([ADB, "devices"], 
                                       capture_output=True, 
                                       text=True, 
                                       timeout=5)
                
                if "device" not in devices.stdout:
                    self.log("⚠ Нет подключенных устройств ADB")
                else:
                    lines = devices.stdout.strip().split('\n')
                    device_count = sum(1 for line in lines if 'device' in line and 'devices' not in line)
                    self.log(f"✅ Найдено устройств: {device_count}")
                
                self.adb_pipe = subprocess.Popen(
                    [ADB, 'shell'],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    bufsize=0
                )
                self.log("✅ ADB пайп открыт")
                
            except subprocess.TimeoutExpired:
                self.log("❌ Таймаут ADB сервера. Проверьте:")
                self.log("   1. Подключен ли эмулятор")
                self.log("   2. Правильный ли путь к ADB")
                self.log("   3. Не запущен ли другой процесс ADB")
                self.adb_pipe = None
            except Exception as e:
                self.log(f"❌ Ошибка ADB пайп: {e}")
                self.adb_pipe = None
    
    def flash_emulator(self):
        """Создает ультра-быстрый скрипт и прошивает в эмулятор"""
        try:
            self.log("🔄 Подготовка к прошивке эмулятора...")
            
            if not self.check_adb_available():
                self.log("⚠ ADB не доступен, пропускаем прошивку")
                return
                
            buy_steps = []
            confirm_step = None
            ok_step = None
            cross_step = None
            check_step = None
            
            for step in self.macro_steps:
                if not step.get("valid", True):
                    continue
                name = step.get("name", "")
                if "КУПИТЬ СЛОТ" in name and step["coords"][0]:
                    buy_steps.append(step)
                elif "ПОДТВЕРДИТЬ" in name and step["coords"][0]:
                    confirm_step = step
                elif "ОК" in name and step["coords"][0]:
                    ok_step = step
                elif "КРЕСТ" in name and step["coords"][0]:
                    cross_step = step
                elif "ГАЛОЧКА" in name and step["coords"][0]:
                    check_step = step
            
            if not buy_steps:
                self.log("⚠ Нет координат для покупки, флеш отложен")
                return
            
            self.log(f"✅ Найдено шагов для прошивки: {len(buy_steps)}")
            
            script_lines = []
            
            for step in buy_steps:
                script_lines.append(f"input tap {step['coords'][0]} {step['coords'][1]}")
                script_lines.append("sleep 0.02")
            
            if confirm_step:
                script_lines.append(f"input tap {confirm_step['coords'][0]} {confirm_step['coords'][1]}")
                script_lines.append("sleep 0.03")
            
            if ok_step:
                script_lines.append(f"input tap {ok_step['coords'][0]} {ok_step['coords'][1]}")
                script_lines.append("sleep 0.02")
            
            if cross_step:
                script_lines.append(f"input tap {cross_step['coords'][0]} {cross_step['coords'][1]}")
                script_lines.append("sleep 0.02")
            
            if check_step:
                script_lines.append(f"input tap {check_step['coords'][0]} {check_step['coords'][1]}")
            
            script_content = "\n".join(script_lines)
            
            temp_dir = tempfile.gettempdir()
            local_script = os.path.join(temp_dir, "buy_ultra.sh")
            
            with open(local_script, "w", encoding="utf-8") as f:
                f.write(script_content)
            
            self.log("📤 Загрузка скрипта в эмулятор...")
            
            result = subprocess.run([ADB, "push", local_script, "/data/local/tmp/buy.sh"], 
                                   capture_output=True, text=True, timeout=10)
            
            if result.returncode != 0:
                self.log(f"❌ Ошибка push: {result.stderr}")
                return
            
            self.log("✅ Скрипт загружен")
            
            subprocess.run([ADB, "shell", "chmod", "777", "/data/local/tmp/buy.sh"], 
                         capture_output=True, timeout=5)
            
            self.log("⚡ ЭМУЛЯТОР ПРОШИТ: скрипт готов к мгновенным выкупам")
            
        except subprocess.TimeoutExpired:
            self.log("❌ Таймаут при прошивке эмулятора")
        except Exception as e:
            self.log(f"❌ Ошибка прошивки: {e}")
            traceback.print_exc()
    
    def fast_purchase(self):
        """Мгновенный выкуп через открытый пайп"""
        with self.adb_lock:
            if not self.adb_pipe or self.adb_pipe.poll() is not None:
                return self.fast_purchase_fallback()
            
            try:
                self.adb_pipe.stdin.write("sh /data/local/tmp/buy.sh\n")
                self.adb_pipe.stdin.flush()
                return True
            except Exception as e:
                self.log(f"⚠ Ошибка быстрой покупки: {e}")
                self.adb_pipe = None
                return self.fast_purchase_fallback()
    
    def fast_purchase_fallback(self):
        """Запасной метод покупки через отдельный процесс"""
        try:
            subprocess.Popen([ADB, "shell", "sh", "/data/local/tmp/buy.sh"], 
                           stdout=subprocess.DEVNULL, 
                           stderr=subprocess.DEVNULL)
            return True
        except:
            return False
    
    def get_full_region(self):
        """Получает область для всех слотов без масштаба"""
        c = self.ocr_config
        total_height = (c['slot_count'] - 1) * c['ocr_step'] + c['height']
        return {
            "top": c['top'],
            "left": c['left'],
            "width": c['width'],
            "height": total_height
        }
    
    def extract_prices_parallel(self, frame):
        """Параллельное OCR для всех слотов"""
        c = self.ocr_config
        prices = ["---"] * c['slot_count']
        futures = []
        
        for i in range(c['slot_count']):
            y_start = i * c['ocr_step']
            y_end = i * c['ocr_step'] + c['height']
            
            if y_end > frame.shape[0]:
                continue
                
            slot_img = frame[y_start:y_end, 0:c['width']]
            
            if slot_img.size == 0:
                continue
                
            futures.append(self.ocr_executor.submit(self.ocr_slot, slot_img, i))
        
        for future in as_completed(futures, timeout=0.5):
            try:
                idx, price = future.result(timeout=0.1)
                if idx < len(prices):
                    prices[idx] = price
            except Exception as e:
                pass
        
        return prices
    
    def ocr_slot(self, slot_img, idx):
        """OCR для одного слота"""
        try:
            gray = cv2.cvtColor(slot_img, cv2.COLOR_BGR2GRAY)
            gray = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            _, thresh = cv2.threshold(gray, 150, 255, cv2.THRESH_BINARY_INV)
            price = pytesseract.image_to_string(
                thresh, 
                config=r'--psm 7 --oem 3 -c tessedit_char_whitelist=0123456789. -c tessedit_pageseg_mode=7'
            )
            return idx, price.strip() if price.strip() else "---"
        except Exception as e:
            return idx, "---"
    
    def fast_ui_cleanup(self):
        """Быстрая очистка UI от лишних окон"""
        try:
            for step in self.macro_steps:
                if not step.get("valid", True):
                    continue
                name = step.get("name", "")
                
                if "КРЕСТ" in name and step["color_check"].get("enabled"):
                    if self.check_color_fast(step):
                        self.click_fast(step)
                        self.log("🧹 Закрыт крестик инспекта")
                
                if "ОК" in name and step["color_check"].get("enabled"):
                    if self.check_color_fast(step):
                        self.click_fast(step)
                        self.log("🧹 Закрыто ОК")
                        
        except Exception as e:
            pass
    
    def check_button_color(self, step):
        """Проверка цвета кнопки (аналог buyColor < 16000000 из FAST DIGIT)"""
        try:
            if not step or not step.get("color_check", {}).get("enabled"):
                return True
            
            color_check = step["color_check"]
            
            if "screen_coords" in color_check:
                x, y = color_check["screen_coords"]
            else:
                if self.calib["w"]:
                    x = int(color_check["coords"][0] * self.calib["w"] / EMU_W + self.calib["x"])
                    y = int(color_check["coords"][1] * self.calib["h"] / EMU_H + self.calib["y"])
                else:
                    x, y = color_check["coords"]
            
            with mss.mss() as sct:
                img = np.array(sct.grab({"top": y, "left": x, "width": 1, "height": 1}))
                pixel = img[0, 0][:3]
                
                color_int = (int(pixel[0]) << 16) | (int(pixel[1]) << 8) | int(pixel[2])
                
                return color_int < 16000000
                
        except Exception as e:
            return True
    
    def check_purchase_result_fast(self, start_time, timeout_ms=850):
        """Быстрая проверка результата покупки"""
        deadline = start_time + (timeout_ms / 1000.0)
        
        ok_step = None
        cross_step = None
        
        for step in self.macro_steps:
            if not step.get("valid", True):
                continue
            name = step.get("name", "")
            if "ОК" in name:
                ok_step = step
            elif "КРЕСТ" in name:
                cross_step = step
        
        while time.time() < deadline:
            try:
                if ok_step and self.check_color_fast(ok_step):
                    self.click_fast(ok_step)
                    self.log("✅ Покупка успешна (нажат ОК)")
                    return True
                
                if cross_step and self.check_color_fast(cross_step):
                    self.click_fast(cross_step)
                    self.log("❌ Покупка не удалась (нажат крестик)")
                    return True
                    
            except Exception as e:
                pass
            time.sleep(0.02)
        
        self.log("⚠ Таймаут проверки результата, считаем что куплено")
        return True
    
    def count_stickers_fast(self, slot_index):
        """Подсчет наклеек методом из FAST DIGIT"""
        if not self.sticker_areas:
            return 0
            
        h = self.slot_height.get()
        offset_y = slot_index * h
        sticker_count = 0
        
        for i, area in enumerate(self.sticker_areas):
            x1, y1, x2, y2 = area
            y1 += offset_y
            y2 += offset_y
            
            try:
                with mss.mss() as sct:
                    img = np.array(sct.grab({
                        "top": y1, "left": x1,
                        "width": x2 - x1, "height": y2 - y1
                    }))
                
                gray = cv2.cvtColor(img, cv2.COLOR_BGRA2GRAY)
                _, thresh = cv2.threshold(gray, 127, 255, cv2.THRESH_BINARY)
                contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                
                if len(contours) < 4:
                    continue
                
                cx = (x1 + x2) // 2
                cy = (y1 + y2) // 2
                
                with mss.mss() as sct2:
                    center_pixel = np.array(sct2.grab({"top": cy, "left": cx, "width": 1, "height": 1}))
                    center_color = center_pixel[0, 0][:3]
                
                color_int = (int(center_color[0]) << 16) | (int(center_color[1]) << 8) | int(center_color[2])
                
                COLOR_PRICE = 217035
                COLOR_BG = 14144198
                COLOR_TOLERANCE = 30000
                
                def color_close(c1, c2, tol):
                    return abs(c1 - c2) <= tol
                
                if not (color_close(color_int, COLOR_PRICE, COLOR_TOLERANCE) or 
                       color_close(color_int, COLOR_BG, COLOR_TOLERANCE)):
                    sticker_count += 1
                    
            except Exception as e:
                continue
        
        return sticker_count
    
    def work_loop(self):
        """Главный цикл с параллельным OCR и проверкой наклеек"""
        with mss.mss() as sct:
            region = self.get_full_region()
            last_requests_update = time.time()
            
            while self.is_running and not self.stop_loop.is_set():
                cycle_start = time.time()
                
                if not self.purchase_in_progress:
                    self.fast_ui_cleanup()
                
                if not self.purchase_in_progress:
                    for step in self.macro_steps:
                        if not step.get("valid", True):
                            continue
                        if "ГАЛОЧКА" in step.get("name", "") and self.should_click_timer(step):
                            self.click_fast(step)
                            self.log(f"⏱️ [ТАЙМЕР] {step.get('name', '')}")
                
                if self.purchase_in_progress:
                    self.check_purchase_progress()
                    time.sleep(0.05)
                    continue
                
                try:
                    screen = np.array(sct.grab(region))
                    frame = cv2.cvtColor(screen, cv2.COLOR_BGRA2BGR)
                except Exception as e:
                    time.sleep(0.02)
                    continue
                
                # prices = self.extract_prices_parallel(frame) # Старый вариант
                try:
                    # Устанавливаем жесткий таймаут для OCR
                    prices = self.extract_prices_parallel(frame)
                except Exception:
                    prices = ["---"] * self.ocr_config['slot_count']
                    time.sleep(0.1) # Даем системе "продышаться"
                
                if self.sticker_areas:
                    self.log(f"> {time.strftime('%H:%M:%S')}")
                    
                    for i in range(self.ocr_config['slot_count']):
                        found = self.count_stickers_fast(i)
                        
                        price_raw = prices[i] if i < len(prices) else "---"
                        price_clean = ''.join(c for c in price_raw if c.isdigit() or c == '.')
                        
                        should_buy = self.check_purchase_conditions(found, price_clean)
                        
                        status_symbol = "💰" if should_buy else " "
                        self.log(f" {status_symbol} Слот {i+1}: {price_raw} | Накл: {found}")
                        
                        if should_buy and not self.purchase_in_progress:
                            self.log(f"  → ПОКУПКА! Цена: {price_raw}, Наклеек: {found}")
                            
                            self.purchase_in_progress = True
                            self.current_purchase_slot = i
                            self.waiting_for_confirm = False
                            self.purchase_completed = False
                            
                            # Вызываем функцию покупки
                            self.execute_purchase_sequence_async(i, price_raw, found)
                            break
                
                # Обновление запросов каждую секунду
                if time.time() - last_requests_update > 1.0:
                    for step in self.macro_steps:
                        if "ГАЛОЧКА" in step.get("name", ""):
                            self.click_fast(step)
                            time.sleep(0.006)
                            self.click_fast(step)
                            last_requests_update = time.time()
                            break
                
                elapsed = time.time() - cycle_start
                target = self.loop_speed.get()
                if elapsed < target and not self.purchase_in_progress:
                    time.sleep(target - elapsed)
    
    def check_purchase_progress(self):
        """Проверка прогресса покупки"""
        if self.purchase_completed:
            self.purchase_in_progress = False
            self.waiting_for_confirm = False
            self.current_purchase_slot = -1
            self.log("✅ Процесс покупки завершен")
            return
        
        if self.waiting_for_confirm:
            confirm_step = None
            for step in self.macro_steps:
                if not step["valid"]:
                    continue
                if "ПОДТВЕРДИТЬ" in step.get("name", ""):
                    confirm_step = step
                    break
            
            if confirm_step and self.check_color_fast(confirm_step):
                self.log(f"    Обнаружена кнопка подтверждения, нажимаем...")
                self.click_fast(confirm_step)
                self.waiting_for_confirm = False
                
                start_time = time.time()
                result = self.check_purchase_result_fast(start_time, 850)
                if result:
                    self.purchase_completed = True
                    
                    self.notify_purchase(self.current_purchase_slot + 1, "?", "?")
    
    def execute_purchase_sequence_async(self, slot_index, price, stickers):
        """
        АСИНХРОННАЯ ЛОГИКА ПОКУПКИ
        Каждая функция ждет своего сигнала и контролирует его постоянно
        """
        if not self.macro_steps:
            self.purchase_in_progress = False
            self.log("❌ Нет макросов")
            return

        # 1. Выводим все доступные имена шагов для отладки
        available_steps = []
        for s in self.macro_steps:
            if s.get("valid"):
                name = s.get("name", "")
                available_steps.append(name)
                self.log(f"📌 Доступный шаг: '{name}'")
        
        # 2. Ищем шаг покупки - пробуем разные варианты имени
        buy_step = None
        buy_key_variants = [
            f"КУПИТЬ СЛОТ {slot_index + 1}",
            f"🛒 КУПИТЬ СЛОТ {slot_index + 1}",
            f"КУПИТЬ СЛОТ{slot_index + 1}",
            f"BUY SLOT {slot_index + 1}"
        ]
        
        for step in self.macro_steps:
            if not step.get("valid"):
                continue
            step_name = step.get("name", "")
            for variant in buy_key_variants:
                if variant in step_name:
                    buy_step = step
                    self.log(f"✅ Найден шаг покупки: '{step_name}'")
                    break
            if buy_step:
                break
        
        # 3. Ищем остальные шаги
        confirm_step = None
        ok_step = None
        cross_step = None
        toggle_step = None
        
        for step in self.macro_steps:
            if not step.get("valid"):
                continue
            step_name = step.get("name", "")
            if "ПОДТВЕРДИТЬ" in step_name:
                confirm_step = step
            elif "ОК" in step_name:
                ok_step = step
            elif "КРЕСТ" in step_name:
                cross_step = step
            elif "ГАЛОЧКА" in step_name:
                toggle_step = step
        
        if not buy_step:
            self.log(f"❌ Ошибка: Не найден шаг покупки для слота {slot_index + 1}")
            self.log(f"   Доступные шаги: {available_steps}")
            self.purchase_in_progress = False
            return

        try:
            # --- ЭТАП 1: КЛИК КУПИТЬ (без ожидания) ---
            self.log(f"🛒 Клик: {buy_step.get('name', '')}")
            self.click_fast(buy_step)
            
            # Небольшая пауза после клика
            time.sleep(0.1)
            
            # --- ЭТАП 2: ЕСЛИ ЕСТЬ ПОДТВЕРЖДЕНИЕ, ПРОВЕРЯЕМ И КЛИКАЕМ ---
            if confirm_step:
                self.log(f"🔄 Проверка кнопки ПОДТВЕРДИТЬ...")
                confirm_checked = False
                confirm_check_start = time.time()
                
                while time.time() - confirm_check_start < 1.0:  # Проверяем 1 секунду
                    if self.check_color_fast(confirm_step):
                        self.click_fast(confirm_step)
                        self.log(f"✅ Клик: ПОДТВЕРДИТЬ")
                        confirm_checked = True
                        break
                    time.sleep(0.05)
                
                if not confirm_checked:
                    self.log(f"⚠️ Кнопка ПОДТВЕРДИТЬ не найдена")
            
            # --- ЭТАП 3: ПРОВЕРКА РЕЗУЛЬТАТА (ОК ИЛИ КРЕСТ) ---
            self.log(f"🔄 Проверка результата...")
            result_checked = False
            success = False
            result_check_start = time.time()
            
            while time.time() - result_check_start < 1.5:  # Проверяем 1.5 секунды
                # Проверяем ОК (успех)
                if ok_step and self.check_color_fast(ok_step):
                    self.click_fast(ok_step)
                    self.log(f"💰 ТОВАР КУПЛЕН! (нажат ОК)")
                    result_checked = True
                    success = True
                    break
                
                # Проверяем КРЕСТ (неудача или уже куплено)
                if cross_step and self.check_color_fast(cross_step):
                    self.click_fast(cross_step)
                    self.log(f"❌ Окно закрыто (крестик)")
                    result_checked = True
                    success = True
                    break
                
                time.sleep(0.05)
            
            if not result_checked:
                self.log(f"⚠️ Результат не обнаружен")
            
            # --- ЭТАП 4: ОБНОВЛЕНИЕ СПИСКА ---
            if toggle_step:
                self.log(f"🔄 Обновление списка...")
                self.click_fast(toggle_step)
                time.sleep(0.05)
                self.click_fast(toggle_step)
                self.log(f"✅ Список обновлен")
            
            # --- ЭТАП 5: УВЕДОМЛЕНИЕ ---
            if success:
                self.notify_purchase(slot_index + 1, price, stickers)
                self.log(f"✅ Уведомление отправлено")
                
        except Exception as e:
            self.log(f"❌ Ошибка в процессе покупки: {e}")
            traceback.print_exc()
        finally:
            self.purchase_in_progress = False
            self.purchase_completed = True
            self.log(f"🏁 Процесс покупки завершен")
    
    def check_sticker_advanced(self, area):
        """Проверка наличия наклейки в области"""
        try:
            img = ImageGrab.grab(bbox=area)
            img_cv = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
            hsv = cv2.cvtColor(img_cv, cv2.COLOR_BGR2HSV)
            hsv[:,:,1] = cv2.multiply(hsv[:,:,1], 1.5) 
            gray = cv2.cvtColor(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), cv2.COLOR_BGR2GRAY)
            laplacian = cv2.Laplacian(gray, cv2.CV_64F).var()
            edges = cv2.Canny(gray, 20, 80)
            return (laplacian > 45) or (np.sum(edges > 0) / edges.size > 0.02 and np.std(gray) > 25)
        except Exception as e:
            return False
    
    def check_purchase_conditions(self, sticker_count, price_str):
        """Проверка условий покупки"""
        if not self.conditions['enabled'].get():
            return False
            
        try:
            if price_str and price_str != "---" and price_str != "Err" and price_str:
                price = float(price_str) if price_str else 999999
            else:
                return False
            
            if sticker_count == 1 and self.conditions['sticker_1']['enabled'].get():
                threshold = float(self.conditions['sticker_1']['price_max'].get() or 999999)
                return price < threshold
                
            elif sticker_count == 2 and self.conditions['sticker_2']['enabled'].get():
                threshold = float(self.conditions['sticker_2']['price_max'].get() or 999999)
                return price < threshold
                
            elif sticker_count == 3 and self.conditions['sticker_3']['enabled'].get():
                threshold = float(self.conditions['sticker_3']['price_max'].get() or 999999)
                return price < threshold
                
            elif sticker_count == 4 and self.conditions['sticker_4']['enabled'].get():
                threshold = float(self.conditions['sticker_4']['price_max'].get() or 999999)
                return price < threshold
                
            return False
            
        except Exception as e:
            return False
    
    def should_click_timer(self, step):
        """Проверка таймера"""
        try:
            interval = float(step["interval"].get())
            current = time.time()
            if current - step.get("last_click", 0) >= interval:
                step["last_click"] = current
                return True
        except:
            pass
        return False
    
    def notify_purchase(self, slot, price, stickers):
        """Telegram уведомление о покупке"""
        if (self.telegram_config['enabled'].get() and 
            self.telegram_config['notify_purchases'].get()):
            
            msg = f"""🛍 <b>ВЫКУП</b>
📦 Слот {slot}
💵 {price}
🏷 {stickers} накл.
⚡ {datetime.now().strftime('%H:%M:%S')}"""
            
            self.send_telegram_message(msg)
    
    def send_telegram_message(self, message):
        """Отправка Telegram сообщения"""
        if not self.telegram_config['enabled'].get():
            return False
            
        token = self.telegram_config['token'].get().strip()
        chat_id = self.telegram_config['chat_id'].get().strip()
        
        if not token or not chat_id:
            return False
        
        try:
            url = f"https://api.telegram.org/bot{token}/sendMessage"
            data = urllib.parse.urlencode({
                "chat_id": chat_id,
                "text": message,
                "parse_mode": "HTML"
            }).encode('utf-8')
            
            req = urllib.request.Request(url, data=data, method='POST')
            with urllib.request.urlopen(req, timeout=2) as response:
                return True
        except Exception as e:
            return False
    
    def toggle_work(self):
        """Запуск/остановка"""
        self.is_running = not self.is_running
        if self.is_running:
            self.stop_loop.clear()
            self.status_label.config(text="АКТИВЕН", fg="#00ff00")
            self.draw_pause()
            self.log(f"▶ Запуск цикла {self.loop_speed.get()} сек")
            threading.Thread(target=self.work_loop, daemon=True).start()
        else:
            self.stop_loop.set()
            self.purchase_in_progress = False
            self.waiting_for_confirm = False
            self.purchase_completed = False
            self.current_purchase_slot = -1
            self.status_label.config(text="СТОП", fg="#ff4444")
            self.draw_play()
            self.log("⏹ Цикл остановлен")
    
    def test_ocr_speed(self):
        """Тест скорости OCR"""
        self.log(f"=== ТЕСТ СКОРОСТИ OCR ({self.ocr_config['slot_count']} СЛОТОВ) ===")
        start = time.time()
        
        with mss.mss() as sct:
            region = self.get_full_region()
            screen = np.array(sct.grab(region))
            frame = cv2.cvtColor(screen, cv2.COLOR_BGRA2BGR)
            prices = self.extract_prices_parallel(frame)
        
        elapsed = time.time() - start
        self.log(f"⏱ Время: {elapsed*1000:.1f}ms")
        for i, p in enumerate(prices):
            self.log(f"  Слот {i+1:2d}: {p}")
        self.log("=" * 30)
    
    def test_click(self):
        """Тест клика"""
        self.test_mode = True
        self.log("🧪 Тест: нажми F8 для тестового клика")
        messagebox.showinfo("Тест клика", "Нажмите F8 для тестового клика в текущей позиции мыши")
        self.test_mode = False
    
    def setup_ui(self):
        """Полная настройка UI"""
        style = ttk.Style()
        style.theme_use('clam')
        
        nav_frame = tk.Frame(self.root, bg="#34495e", height=50)
        nav_frame.pack(fill="x", padx=5, pady=5)
        
        buttons = [
            ("🏠 ГЛАВНАЯ", self.show_main),
            ("⚙ OCR/СКОРОСТЬ", self.show_ocr_settings),
            ("📦 МАКРОС", self.show_macro),
            ("🎯 УСЛОВИЯ", self.show_conditions),
            ("🏷 НАКЛЕЙКИ", self.show_settings),
            ("📱 TELEGRAM", self.show_telegram)
        ]
        
        for i, (txt, cmd) in enumerate(buttons):
            btn = tk.Button(nav_frame, text=txt, command=cmd, 
                          bg="#3498db", fg="white", relief="flat",
                          font=("Arial", 8, "bold"), padx=5)
            btn.grid(row=0, column=i, padx=2, sticky="ew")
            nav_frame.grid_columnconfigure(i, weight=1)
        
        self.container = tk.Frame(self.root, bg="#2c3e50")
        self.container.pack(expand=True, fill="both", padx=5, pady=5)
        
        self.create_main_screen()
        self.create_settings_screen()
        self.create_ocr_settings_screen()
        self.create_macro_screen()
        self.create_conditions_screen()
        self.create_telegram_screen()
        
        self.show_main()
    
    def create_main_screen(self):
        """Главный экран"""
        self.main_frame = tk.Frame(self.container, bg="#2c3e50")
        
        self.status_label = tk.Label(self.main_frame, text="ГОТОВ", 
                                     font=("Arial", 16, "bold"), 
                                     bg="#2c3e50", fg="#3498db")
        self.status_label.pack(pady=10)
        
        self.canvas = tk.Canvas(self.main_frame, width=80, height=80, 
                               bg="#2c3e50", highlightthickness=0)
        self.canvas.pack()
        self.draw_play()
        
        btn_frame = tk.Frame(self.main_frame, bg="#2c3e50")
        btn_frame.pack(pady=10)
        
        tk.Button(btn_frame, text="⚡ СТАРТ/СТОП", command=self.toggle_work,
                 bg="#2ecc71", fg="white", font=("Arial", 11, "bold"),
                 width=12, height=2).pack(side="left", padx=3)
        
        tk.Button(btn_frame, text="🔍 ТЕСТ OCR", command=self.test_ocr_speed,
                 bg="#3498db", fg="white", font=("Arial", 10),
                 width=10, height=2).pack(side="left", padx=3)
        
        tk.Button(btn_frame, text="📱 ПРОШИТЬ", command=self.flash_emulator,
                 bg="#9b59b6", fg="white", font=("Arial", 10),
                 width=10, height=2).pack(side="left", padx=3)
        
        tk.Button(btn_frame, text="🧪 ТЕСТ КЛИКА", command=self.test_click,
                 bg="#ff9800", fg="white", font=("Arial", 8, "bold"),
                 width=10, height=2).pack(side="left", padx=3)
        
        self.click_indicator = tk.Label(self.main_frame, text="", 
                                       font=("Arial", 9), bg="#2c3e50", fg="#ecf0f1")
        self.click_indicator.pack(pady=5)
        
        log_frame = tk.Frame(self.main_frame, bg="#2c3e50")
        log_frame.pack(fill="both", expand=True, padx=5, pady=5)
        
        tk.Label(log_frame, text="📋 ЛОГ СКАНЕРА:", font=("Arial", 10, "bold"),
                bg="#2c3e50", fg="#ecf0f1").pack(anchor="w")
        
        self.log_area = scrolledtext.ScrolledText(log_frame, height=20,
                                                  bg="#1a1a1a", fg="#00ff00",
                                                  font=("Consolas", 9))
        self.log_area.pack(fill="both", expand=True)
    
    def create_settings_screen(self):
        """Экран настроек зон наклеек"""
        self.settings_frame = tk.Frame(self.container, bg="#2c3e50")
        
        tk.Label(self.settings_frame, text="🏷 НАСТРОЙКИ ЗОН НАКЛЕЕК", 
                font=("Arial", 12, "bold"), bg="#2c3e50", fg="#ecf0f1").pack(pady=10)
        
        main_frame = tk.Frame(self.settings_frame, bg="#34495e", padx=10, pady=10)
        main_frame.pack(fill="x", padx=10, pady=5)
        
        tk.Label(main_frame, text="Высота слота:", bg="#34495e", fg="white").pack(anchor="w")
        
        height_frame = tk.Frame(main_frame, bg="#34495e")
        height_frame.pack(fill="x", pady=5)
        
        tk.Scale(height_frame, from_=50, to=200, orient="horizontal",
                variable=self.slot_height, length=200, bg="#34495e", fg="white").pack(side="left")
        tk.Label(height_frame, textvariable=self.slot_height, bg="#34495e",
                fg="#f1c40f", font=("Arial", 10, "bold"), width=5).pack(side="left")
        
        tk.Label(main_frame, text="Высота одной зоны наклейки", 
                bg="#2c3e50", fg="#ecf0f1", font=("Arial", 8)).pack(pady=5)
        
        btn_frame = tk.Frame(self.settings_frame, bg="#2c3e50")
        btn_frame.pack(pady=10)
        
        tk.Button(btn_frame, text="🎯 ЗАХВАТИТЬ 4 ЗОНЫ", command=self.capture_zones,
                 bg="#3498db", fg="white", width=20, height=2).pack(pady=5)
        
        tk.Button(btn_frame, text="🧪 ТЕСТ НАКЛЕЕК", command=self.run_test,
                 bg="#f39c12", fg="white", width=20, height=2).pack(pady=5)
        
        tk.Button(self.settings_frame, text="🏠 НА ГЛАВНУЮ", command=self.show_main,
                 bg="#e74c3c", fg="white", width=20).pack(pady=10)
    
    def create_ocr_settings_screen(self):
        """Экран настроек OCR + скорость"""
        self.ocr_frame = tk.Frame(self.container, bg="#2c3e50")
        
        tk.Label(self.ocr_frame, text="⚙ НАСТРОЙКИ OCR", 
                font=("Arial", 14, "bold"), bg="#2c3e50", fg="#ecf0f1").pack(pady=10)
        
        settings = tk.Frame(self.ocr_frame, bg="#34495e", padx=10, pady=10)
        settings.pack(fill="x", padx=10, pady=5)
        
        tk.Label(settings, text="Количество слотов:", bg="#34495e", fg="white").grid(row=0, column=0, sticky="w", pady=5)
        self.ocr_count_ent = tk.Entry(settings, width=10)
        self.ocr_count_ent.insert(0, str(self.ocr_config['slot_count']))
        self.ocr_count_ent.grid(row=0, column=1, pady=5)
        
        tk.Label(settings, text="Шаг (высота):", bg="#34495e", fg="white").grid(row=1, column=0, sticky="w", pady=5)
        self.ocr_step_ent = tk.Entry(settings, width=10)
        self.ocr_step_ent.insert(0, str(self.ocr_config['ocr_step']))
        self.ocr_step_ent.grid(row=1, column=1, pady=5)
        
        ttk.Separator(settings, orient='horizontal').grid(row=2, column=0, columnspan=2, sticky="ew", pady=10)
        
        tk.Label(settings, text="Скорость цикла (сек):", bg="#34495e", fg="white",
                font=("Arial", 10, "bold")).grid(row=3, column=0, sticky="w", pady=5)
        
        speed_frame = tk.Frame(settings, bg="#34495e")
        speed_frame.grid(row=4, column=0, columnspan=2, sticky="ew", pady=5)
        
        tk.Scale(speed_frame, from_=0.2, to=3.0, resolution=0.1,
                orient="horizontal", variable=self.loop_speed,
                length=200, bg="#34495e", fg="white").pack(side="left")
        
        tk.Label(speed_frame, textvariable=self.loop_speed, bg="#34495e",
                fg="#f1c40f", font=("Arial", 12, "bold"), width=5).pack(side="left")
        tk.Label(speed_frame, text="сек", bg="#34495e", fg="white").pack(side="left")
        
        btn_frame = tk.Frame(self.ocr_frame, bg="#2c3e50")
        btn_frame.pack(pady=10)
        
        tk.Button(btn_frame, text="🎯 ВЫДЕЛИТЬ ОБЛАСТЬ", command=self.calibrate_ocr,
                 bg="#3498db", fg="white", width=20).pack(pady=3)
        
        tk.Button(btn_frame, text="💾 СОХРАНИТЬ", command=self.save_ocr_action,
                 bg="#27ae60", fg="white", width=20).pack(pady=3)
        
        tk.Button(self.ocr_frame, text="🏠 НА ГЛАВНУЮ", command=self.show_main,
                 bg="#e74c3c", fg="white", width=20).pack(pady=10)
    
    def create_macro_screen(self):
        """Экран макросов"""
        self.macro_frame = tk.Frame(self.container, bg="#2c3e50")
        
        tk.Label(self.macro_frame, text="📦 НАСТРОЙКА МАКРОСОВ", 
                font=("Arial", 14, "bold"), bg="#2c3e50", fg="#ecf0f1").pack(pady=10)
        
        top = tk.Frame(self.macro_frame, bg="#34495e", padx=10, pady=10)
        top.pack(fill="x", padx=10, pady=5)
        
        tk.Button(top, text="🎯 КАЛИБРОВКА (F1)", command=self.start_calibration,
                 bg="#3498db", fg="white").pack(side="left", padx=3)
        
        tk.Button(top, text="➕ ДОБАВИТЬ ШАГ", command=self.add_macro_step,
                 bg="#2ecc71", fg="white").pack(side="left", padx=3)
        
        tk.Button(top, text="🔄 ADB RESTART", command=self.restart_adb,
                 bg="#e67e22", fg="white").pack(side="left", padx=3)
        
        info = tk.Frame(self.macro_frame, bg="#f39c12", padx=5, pady=5)
        info.pack(fill="x", padx=10, pady=5)
        
        tk.Label(info, text="F1 - калибровка | F8 - сохранить точку | F10 - тест макроса", 
                bg="#f39c12", fg="black", font=("Arial", 8)).pack()
        
        canvas_frame = tk.Frame(self.macro_frame)
        canvas_frame.pack(fill="both", expand=True, padx=10, pady=5)
        
        self.macro_canvas = tk.Canvas(canvas_frame, bg="#34495e", highlightthickness=0)
        scrollbar = ttk.Scrollbar(canvas_frame, orient="vertical", command=self.macro_canvas.yview)
        
        self.macro_container = tk.Frame(self.macro_canvas, bg="#34495e")
        self.macro_container.bind("<Configure>", lambda e: self.macro_canvas.configure(scrollregion=self.macro_canvas.bbox("all")))
        
        self.macro_canvas.create_window((0, 0), window=self.macro_container, anchor="nw")
        self.macro_canvas.configure(yscrollcommand=scrollbar.set)
        
        self.macro_canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        
        tk.Button(self.macro_frame, text="▶ ТЕСТ МАКРОСА (F10)", command=self.run_macro_thread,
                 bg="#e67e22", fg="white", font=("Arial", 10, "bold"), height=2).pack(fill="x", padx=10, pady=10)
        
        tk.Button(self.macro_frame, text="🏠 НА ГЛАВНУЮ", command=self.show_main,
                 bg="#e74c3c", fg="white").pack(pady=5)
        
        self.rebuild_macro_buttons()
    
    def create_conditions_screen(self):
        """Экран условий"""
        self.conditions_frame = tk.Frame(self.container, bg="#2c3e50")
        
        tk.Label(self.conditions_frame, text="🎯 УСЛОВИЯ ПОКУПКИ", 
                font=("Arial", 14, "bold"), bg="#2c3e50", fg="#ecf0f1").pack(pady=10)
        
        enable_frame = tk.Frame(self.conditions_frame, bg="#34495e", padx=10, pady=10)
        enable_frame.pack(fill="x", padx=10, pady=5)
        
        tk.Checkbutton(enable_frame, text="ВКЛЮЧИТЬ УСЛОВИЯ", 
                      variable=self.conditions['enabled'],
                      bg="#34495e", fg="white", selectcolor="#34495e",
                      font=("Arial", 10, "bold")).pack(anchor="w")
        
        colors = ["#3498db", "#2ecc71", "#e74c3c", "#f39c12"]
        
        for i in range(1, 5):
            frame = tk.Frame(self.conditions_frame, bg=colors[i-1], padx=10, pady=10)
            frame.pack(fill="x", padx=10, pady=5)
            
            tk.Checkbutton(frame, text=f"{i} НАКЛЕЙКИ", 
                          variable=self.conditions[f'sticker_{i}']['enabled'],
                          bg=colors[i-1], fg="black", selectcolor=colors[i-1],
                          font=("Arial", 9, "bold")).pack(anchor="w")
            
            price_frame = tk.Frame(frame, bg=colors[i-1])
            price_frame.pack(fill="x", pady=5)
            
            tk.Label(price_frame, text="Цена ниже:", bg=colors[i-1], fg="black").pack(side="left")
            tk.Entry(price_frame, textvariable=self.conditions[f'sticker_{i}']['price_max'],
                    width=10).pack(side="left", padx=5)
        
        confirm_frame = tk.Frame(self.conditions_frame, bg="#34495e", padx=10, pady=10)
        confirm_frame.pack(fill="x", padx=10, pady=5)
        
        tk.Checkbutton(confirm_frame, text="Использовать подтверждение", 
                      variable=self.conditions['use_confirm'],
                      bg="#34495e", fg="white", selectcolor="#34495e").pack(anchor="w")
        
        btn_frame = tk.Frame(self.conditions_frame, bg="#2c3e50")
        btn_frame.pack(pady=10)
        
        tk.Button(btn_frame, text="💾 СОХРАНИТЬ", command=self.save_conditions,
                 bg="#27ae60", fg="white", width=20).pack(pady=3)
        
        tk.Button(btn_frame, text="🏠 НА ГЛАВНУЮ", command=self.show_main,
                 bg="#e74c3c", fg="white", width=20).pack(pady=10)
    
    def create_telegram_screen(self):
        """Экран Telegram"""
        self.telegram_frame = tk.Frame(self.container, bg="#2c3e50")
        
        tk.Label(self.telegram_frame, text="📱 TELEGRAM БОТ", 
                font=("Arial", 14, "bold"), bg="#2c3e50", fg="#ecf0f1").pack(pady=10)
        
        enable_frame = tk.Frame(self.telegram_frame, bg="#34495e", padx=10, pady=10)
        enable_frame.pack(fill="x", padx=10, pady=5)
        
        tk.Checkbutton(enable_frame, text="Включить Telegram уведомления", 
                      variable=self.telegram_config['enabled'],
                      bg="#34495e", fg="white", selectcolor="#34495e",
                      font=("Arial", 10, "bold")).pack(anchor="w")
        
        settings_frame = tk.Frame(self.telegram_frame, bg="#34495e", padx=10, pady=10)
        settings_frame.pack(fill="x", padx=10, pady=5)
        
        tk.Label(settings_frame, text="Токен бота:", bg="#34495e", fg="white").pack(anchor="w", pady=2)
        tk.Entry(settings_frame, textvariable=self.telegram_config['token'],
                width=40, bg="white").pack(fill="x", pady=2)
        
        tk.Label(settings_frame, text="Chat ID:", bg="#34495e", fg="white").pack(anchor="w", pady=2)
        tk.Entry(settings_frame, textvariable=self.telegram_config['chat_id'],
                width=40, bg="white").pack(fill="x", pady=2)
        
        notify_frame = tk.Frame(self.telegram_frame, bg="#34495e", padx=10, pady=10)
        notify_frame.pack(fill="x", padx=10, pady=5)
        
        tk.Label(notify_frame, text="Уведомления:", bg="#34495e", fg="white",
                font=("Arial", 9, "bold")).pack(anchor="w", pady=5)
        
        tk.Checkbutton(notify_frame, text="О покупках", 
                      variable=self.telegram_config['notify_purchases'],
                      bg="#34495e", fg="white", selectcolor="#34495e").pack(anchor="w", padx=10)
        
        tk.Checkbutton(notify_frame, text="Об ошибках", 
                      variable=self.telegram_config['notify_errors'],
                      bg="#34495e", fg="white", selectcolor="#34495e").pack(anchor="w", padx=10)
        
        btn_frame = tk.Frame(self.telegram_frame, bg="#2c3e50")
        btn_frame.pack(pady=10)
        
        tk.Button(btn_frame, text="📨 ТЕСТ", command=self.test_telegram,
                 bg="#3498db", fg="white", width=15).pack(side="left", padx=3)
        
        tk.Button(btn_frame, text="🔄 GET UPDATES", command=self.get_telegram_updates,
                 bg="#9b59b6", fg="white", width=15).pack(side="left", padx=3)
        
        tk.Button(self.telegram_frame, text="💾 СОХРАНИТЬ", command=self.save_telegram_settings,
                 bg="#27ae60", fg="white", width=20).pack(pady=5)
        
        tk.Button(self.telegram_frame, text="🏠 НА ГЛАВНУЮ", command=self.show_main,
                 bg="#e74c3c", fg="white", width=20).pack(pady=5)
    
    def show_main(self):
        """Показать главный экран"""
        if hasattr(self, 'ocr_frame') and self.ocr_frame.winfo_ismapped():
            self.ocr_frame.pack_forget()
        if hasattr(self, 'macro_frame') and self.macro_frame.winfo_ismapped():
            self.macro_frame.pack_forget()
        if hasattr(self, 'conditions_frame') and self.conditions_frame.winfo_ismapped():
            self.conditions_frame.pack_forget()
        if hasattr(self, 'telegram_frame') and self.telegram_frame.winfo_ismapped():
            self.telegram_frame.pack_forget()
        if hasattr(self, 'settings_frame') and self.settings_frame.winfo_ismapped():
            self.settings_frame.pack_forget()
        
        self.main_frame.pack(expand=True, fill="both")
    
    def show_ocr_settings(self):
        """Показать настройки OCR"""
        if self.main_frame.winfo_ismapped():
            self.main_frame.pack_forget()
        if hasattr(self, 'macro_frame') and self.macro_frame.winfo_ismapped():
            self.macro_frame.pack_forget()
        if hasattr(self, 'conditions_frame') and self.conditions_frame.winfo_ismapped():
            self.conditions_frame.pack_forget()
        if hasattr(self, 'telegram_frame') and self.telegram_frame.winfo_ismapped():
            self.telegram_frame.pack_forget()
        if hasattr(self, 'settings_frame') and self.settings_frame.winfo_ismapped():
            self.settings_frame.pack_forget()
        
        self.ocr_frame.pack(expand=True, fill="both")
    
    def show_macro(self):
        """Показать макросы"""
        if self.main_frame.winfo_ismapped():
            self.main_frame.pack_forget()
        if hasattr(self, 'ocr_frame') and self.ocr_frame.winfo_ismapped():
            self.ocr_frame.pack_forget()
        if hasattr(self, 'conditions_frame') and self.conditions_frame.winfo_ismapped():
            self.conditions_frame.pack_forget()
        if hasattr(self, 'telegram_frame') and self.telegram_frame.winfo_ismapped():
            self.telegram_frame.pack_forget()
        if hasattr(self, 'settings_frame') and self.settings_frame.winfo_ismapped():
            self.settings_frame.pack_forget()
        
        self.macro_frame.pack(expand=True, fill="both")
    
    def show_conditions(self):
        """Показать условия"""
        if self.main_frame.winfo_ismapped():
            self.main_frame.pack_forget()
        if hasattr(self, 'ocr_frame') and self.ocr_frame.winfo_ismapped():
            self.ocr_frame.pack_forget()
        if hasattr(self, 'macro_frame') and self.macro_frame.winfo_ismapped():
            self.macro_frame.pack_forget()
        if hasattr(self, 'telegram_frame') and self.telegram_frame.winfo_ismapped():
            self.telegram_frame.pack_forget()
        if hasattr(self, 'settings_frame') and self.settings_frame.winfo_ismapped():
            self.settings_frame.pack_forget()
        
        self.conditions_frame.pack(expand=True, fill="both")
    
    def show_settings(self):
        """Показать настройки наклеек"""
        if self.main_frame.winfo_ismapped():
            self.main_frame.pack_forget()
        if hasattr(self, 'ocr_frame') and self.ocr_frame.winfo_ismapped():
            self.ocr_frame.pack_forget()
        if hasattr(self, 'macro_frame') and self.macro_frame.winfo_ismapped():
            self.macro_frame.pack_forget()
        if hasattr(self, 'conditions_frame') and self.conditions_frame.winfo_ismapped():
            self.conditions_frame.pack_forget()
        if hasattr(self, 'telegram_frame') and self.telegram_frame.winfo_ismapped():
            self.telegram_frame.pack_forget()
        
        self.settings_frame.pack(expand=True, fill="both")
    
    def show_telegram(self):
        """Показать Telegram"""
        if self.main_frame.winfo_ismapped():
            self.main_frame.pack_forget()
        if hasattr(self, 'ocr_frame') and self.ocr_frame.winfo_ismapped():
            self.ocr_frame.pack_forget()
        if hasattr(self, 'macro_frame') and self.macro_frame.winfo_ismapped():
            self.macro_frame.pack_forget()
        if hasattr(self, 'conditions_frame') and self.conditions_frame.winfo_ismapped():
            self.conditions_frame.pack_forget()
        if hasattr(self, 'settings_frame') and self.settings_frame.winfo_ismapped():
            self.settings_frame.pack_forget()
        
        self.telegram_frame.pack(expand=True, fill="both")
    
    def rebuild_macro_buttons(self):
        """Перестроение кнопок макросов"""
        for step in self.macro_steps:
            if step.get("frame"):
                step["frame"].destroy()
        self.macro_steps.clear()
        
        self.add_macro_step_with_label("ПОДТВЕРДИТЬ", "purchase")
        self.add_macro_step_with_label("КРЕСТ", "purchase")
        self.add_macro_step_with_label("ОК", "purchase")
        self.add_macro_step_with_label("ГАЛОЧКА", "timer")
        
        for i in range(self.macro_slots_count):
            self.add_macro_step_with_label(f"КУПИТЬ СЛОТ {i+1}", "purchase")
    
    def add_macro_step_with_label(self, label_text, step_type="purchase"):
        """Добавление шага с меткой"""
        idx = len(self.macro_steps)
        frame = tk.Frame(self.macro_container, bg="#2c3e50", relief="raised", bd=2)
        frame.pack(fill="x", padx=5, pady=3)
        
        tk.Label(frame, text=f"#{idx+1}", bg="#2c3e50", fg="white",
                font=("Arial", 8, "bold"), width=3).pack(side="left")
        
        tk.Label(frame, text=label_text, bg="#2c3e50", fg="white",
                width=16, anchor="w").pack(side="left")
        
        lbl_status = tk.Label(frame, text="⚪", bg="#2c3e50", fg="gray", width=12)
        lbl_status.pack(side="left")
        
        tk.Label(frame, text="П:", bg="#2c3e50", fg="white").pack(side="left")
        ent_delay = tk.Entry(frame, width=3)
        ent_delay.insert(0, "0.1")
        ent_delay.pack(side="left", padx=1)
        
        if step_type == "timer":
            tk.Label(frame, text="И:", bg="#2c3e50", fg="white").pack(side="left")
            ent_interval = tk.Entry(frame, width=3)
            ent_interval.insert(0, "1.0")
            ent_interval.pack(side="left", padx=1)
        else:
            ent_interval = tk.Entry(frame, width=3)
            ent_interval.insert(0, "0.1")
            ent_interval.pack(side="left", padx=1)
            ent_interval.config(state="disabled")
        
        btn_all = tk.Button(frame, text="🎯🎨", font=("Arial", 8), width=3,
                           bg="#9b59b6", fg="white",
                           command=lambda i=idx: self.save_point_and_color_fast(i))
        btn_all.pack(side="left", padx=1)
        
        btn_test = tk.Button(frame, text="🧪", font=("Arial", 8), width=2,
                            bg="#f39c12", fg="white",
                            command=lambda i=idx: self.test_macro_click_fast(i))
        btn_test.pack(side="left", padx=1)
        
        btn_del = tk.Button(frame, text="🗑", font=("Arial", 8), width=2,
                           command=lambda f=frame, i=idx: self.delete_macro_step(i, f))
        btn_del.pack(side="right")
        
        self.macro_steps.append({
            "frame": frame,
            "coords": [None, None],
            "image_path": None,
            "type": step_type,
            "color_check": {
                "enabled": False,
                "coords": [None, None],
                "color": [None, None, None],
                "tolerance": 10
            },
            "delay": ent_delay,
            "interval": ent_interval,
            "label": lbl_status,
            "btn": btn_all,
            "valid": True,
            "name": label_text,
            "last_click": 0
        })
    
    def add_macro_step(self):
        """Добавление нового шага"""
        idx = len(self.macro_steps)
        frame = tk.Frame(self.macro_container, bg="#2c3e50", relief="raised", bd=2)
        frame.pack(fill="x", padx=5, pady=3)
        
        tk.Label(frame, text=f"#{idx+1}", bg="#2c3e50", fg="white",
                font=("Arial", 8, "bold"), width=3).pack(side="left")
        
        lbl_status = tk.Label(frame, text="⚪", bg="#2c3e50", fg="gray", width=12)
        lbl_status.pack(side="left")
        
        tk.Label(frame, text="П:", bg="#2c3e50", fg="white").pack(side="left")
        ent_delay = tk.Entry(frame, width=3)
        ent_delay.insert(0, "0.1")
        ent_delay.pack(side="left", padx=1)
        
        tk.Label(frame, text="И:", bg="#2c3e50", fg="white").pack(side="left")
        ent_interval = tk.Entry(frame, width=3)
        ent_interval.insert(0, "0.1")
        ent_interval.pack(side="left", padx=1)
        ent_interval.config(state="disabled")
        
        btn_all = tk.Button(frame, text="🎯🎨", font=("Arial", 8), width=3,
                           bg="#9b59b6", fg="white",
                           command=lambda i=idx: self.save_point_and_color_fast(i))
        btn_all.pack(side="left", padx=1)
        
        btn_test = tk.Button(frame, text="🧪", font=("Arial", 8), width=2,
                            bg="#f39c12", fg="white",
                            command=lambda i=idx: self.test_macro_click_fast(i))
        btn_test.pack(side="left", padx=1)
        
        btn_del = tk.Button(frame, text="🗑", font=("Arial", 8), width=2,
                           command=lambda f=frame, i=idx: self.delete_macro_step(i, f))
        btn_del.pack(side="right")
        
        self.macro_steps.append({
            "frame": frame,
            "coords": [None, None],
            "image_path": None,
            "type": "purchase",
            "color_check": {
                "enabled": False,
                "coords": [None, None],
                "color": [None, None, None],
                "tolerance": 10
            },
            "delay": ent_delay,
            "interval": ent_interval,
            "label": lbl_status,
            "btn": btn_all,
            "valid": True,
            "name": f"Шаг {idx+1}",
            "last_click": 0
        })
        self.set_macro_active(idx)
    
    def save_point_and_color_fast(self, idx):
        """Быстрое сохранение точки и цвета"""
        try:
            self.set_macro_active(idx)
            step = self.macro_steps[idx]
            
            mx, my = self.get_mouse()
            
            if self.calib["w"]:
                ax = int((mx - self.calib["x"]) * EMU_W / self.calib["w"])
                ay = int((my - self.calib["y"]) * EMU_H / self.calib["h"])
            else:
                ax, ay = mx, my
            
            step["coords"] = [ax, ay]
            
            with mss.mss() as sct:
                monitor = {"top": my, "left": mx, "width": 1, "height": 1}
                img = np.array(sct.grab(monitor))
                color = img[0, 0][:3]
                color = [int(color[0]), int(color[1]), int(color[2])]
            
            step["color_check"] = {
                "enabled": True,
                "coords": [ax, ay],
                "screen_coords": [mx, my],
                "color": color,
                "tolerance": 10
            }
            
            if step["type"] == "timer":
                step["label"].config(text=f"⏱️ {ax},{ay}", fg="#f39c12")
            else:
                step["label"].config(text=f"🎯 {ax},{ay}", fg="#2ecc71")
            
            self.log(f"✅ Сохранено: шаг {idx+1} - {step['name']} - XY({ax},{ay}) RGB{color}")
            
            if self.test_mode:
                self.test_macro_click_fast(idx)
                
            self.save_settings()
        except Exception as e:
            self.log(f"❌ Ошибка сохранения точки: {e}")
    
    def test_macro_click_fast(self, idx):
        """Тест клика макроса"""
        step = self.macro_steps[idx]
        
        if step["type"] == "timer":
            self.click_fast(step)
            self.last_click_result = f"✓ {step.get('name', '')} (таймер)"
            self.click_indicator.config(text=self.last_click_result, fg="#f39c12")
            self.log(f"🧪 {self.last_click_result}")
        else:
            if self.check_color_fast(step):
                self.click_fast(step)
                if step["color_check"].get("enabled"):
                    self.last_click_result = f"✓ {step.get('name', '')} (цвет совпал)"
                else:
                    self.last_click_result = f"✓ {step.get('name', '')}"
                self.click_indicator.config(text=self.last_click_result, fg="#2ecc71")
                self.log(f"🧪 {self.last_click_result}")
            else:
                self.last_click_result = f"✗ {step.get('name', '')} (цвет не совпал)"
                self.click_indicator.config(text=self.last_click_result, fg="#e74c3c")
                self.log(f"🧪 {self.last_click_result}")
    
    def check_color_fast(self, step):
        """Быстрая проверка цвета"""
        if not step.get("color_check") or not step["color_check"].get("enabled"):
            return True
            
        color_check = step["color_check"]
        if not color_check["coords"][0] or not color_check["color"][0]:
            return True
            
        try:
            cache_key = f"{id(step)}_{color_check['coords'][0]}_{color_check['coords'][1]}"
            
            if cache_key in self.color_cache:
                t, res = self.color_cache[cache_key]
                if time.time() - t < self.cache_duration:
                    return res
            
            if "screen_coords" in color_check:
                x, y = color_check["screen_coords"]
            else:
                if self.calib["w"]:
                    x = int(color_check["coords"][0] * self.calib["w"] / EMU_W + self.calib["x"])
                    y = int(color_check["coords"][1] * self.calib["h"] / EMU_H + self.calib["y"])
                else:
                    x, y = color_check["coords"]
            
            with mss.mss() as sct:
                img = np.array(sct.grab({"top": y, "left": x, "width": 1, "height": 1}))
                pixel = img[0, 0][:3]
                
                target = color_check["color"]
                diff = (abs(int(pixel[0]) - target[0]) + 
                       abs(int(pixel[1]) - target[1]) + 
                       abs(int(pixel[2]) - target[2])) / 7.65
                
                result = diff <= color_check["tolerance"]
                self.color_cache[cache_key] = (time.time(), result)
                return result
                
        except Exception as e:
            return True
    
    def check_color_for_step(self, step):
        """Проверка цвета для шага"""
        if not step.get("color_check") or not step["color_check"].get("enabled"):
            return True
            
        color_check = step["color_check"]
        if not color_check["coords"][0] or not color_check["color"][0]:
            return True
            
        try:
            if "screen_coords" in color_check:
                check_x, check_y = color_check["screen_coords"]
            else:
                if self.calib["w"]:
                    check_x = int(color_check["coords"][0] * self.calib["w"] / EMU_W + self.calib["x"])
                    check_y = int(color_check["coords"][1] * self.calib["h"] / EMU_H + self.calib["y"])
                else:
                    check_x, check_y = color_check["coords"]
            
            with mss.mss() as sct:
                monitor = {"top": check_y-2, "left": check_x-2, "width": 5, "height": 5}
                img = np.array(sct.grab(monitor))
                
                avg_color = np.mean(img, axis=(0, 1))[:3]
                
                target = color_check["color"]
                diff_r = abs(avg_color[0] - target[0]) / 255 * 100
                diff_g = abs(avg_color[1] - target[1]) / 255 * 100
                diff_b = abs(avg_color[2] - target[2]) / 255 * 100
                
                avg_diff = (diff_r + diff_g + diff_b) / 3
                
                result = avg_diff <= color_check["tolerance"]
                if not result:
                    self.log(f"    Цвет не совпадает (отклонение {avg_diff:.1f}% > {color_check['tolerance']}%)")
                return result
                
        except Exception as e:
            self.log(f"    Ошибка проверки цвета: {e}")
            return True
    
    def click_fast(self, step):
        """Быстрый клик через ADB"""
        try:
            if step["coords"][0] is not None:
                x, y = step["coords"]
                
                if not isinstance(x, int) or not isinstance(y, int):
                    self.log(f"⚠ Неверные координаты: {x}, {y}")
                    return
                
                with self.adb_lock:
                    if self.adb_pipe and self.adb_pipe.poll() is None:
                        try:
                            self.adb_pipe.stdin.write(f"input tap {x} {y}\n")
                            self.adb_pipe.stdin.flush()
                            self.log(f"   Клик через ADB пайп: ({x}, {y})")
                        except:
                            subprocess.Popen([ADB, "shell", "input", "tap", str(x), str(y)], 
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                            self.log(f"   Клик через Popen: ({x}, {y})")
                    else:
                        subprocess.Popen([ADB, "shell", "input", "tap", str(x), str(y)], 
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        self.log(f"   Клик через Popen: ({x}, {y})")
                
                if "ГАЛОЧКА" in step.get("name", ""):
                    time.sleep(0.05)
                    with self.adb_lock:
                        if self.adb_pipe and self.adb_pipe.poll() is None:
                            try:
                                self.adb_pipe.stdin.write(f"input tap {x} {y}\n")
                                self.adb_pipe.stdin.flush()
                                self.log(f"   Двойной клик через ADB пайп: ({x}, {y})")
                            except:
                                subprocess.Popen([ADB, "shell", "input", "tap", str(x), str(y)],
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                                self.log(f"   Двойной клик через Popen: ({x}, {y})")
                        else:
                            subprocess.Popen([ADB, "shell", "input", "tap", str(x), str(y)],
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                            self.log(f"   Двойной клик через Popen: ({x}, {y})")
        except Exception as e:
            self.log(f"⚠ Ошибка клика: {e}")
    
    def set_macro_active(self, idx):
        """Установка активного шага"""
        for s in self.macro_steps:
            if s["valid"] and s["btn"]:
                s["btn"].config(bg="#9b59b6")
        if idx < len(self.macro_steps):
            self.active_macro_idx = idx
            self.macro_steps[idx]["btn"].config(bg="#f1c40f")
            self.log(f"🎯 Выбран шаг {idx+1}: {self.macro_steps[idx]['name']}")
    
    def delete_macro_step(self, idx, frame):
        """Удаление шага"""
        self.macro_steps[idx]["valid"] = False
        frame.destroy()
        self.log(f"🗑 Удален шаг {idx+1}")
    
    def run_macro_thread(self):
        """Запуск макроса в потоке"""
        if not self.calib["w"]:
            messagebox.showwarning("Предупреждение", "Сначала выполните калибровку (F1)")
            return
        threading.Thread(target=self.execute_macro, daemon=True).start()
    
    def execute_macro(self):
        """Выполнение макроса"""
        self.log("▶ Запуск макроса")
        for step in self.macro_steps:
            if not step["valid"]:
                continue
            
            step_name = step.get("name", "Шаг")
            
            if step["type"] == "timer":
                if self.should_click_timer(step):
                    self.click_fast(step)
                    self.log(f"  {step_name}: выполнено (таймер)")
            else:
                if self.check_color_fast(step):
                    self.click_fast(step)
                    self.log(f"  {step_name}: выполнено")
                else:
                    self.log(f"  {step_name}: цвет не совпал, пропуск")
            
            try:
                wait = float(step["delay"].get())
                if wait > 0:
                    time.sleep(wait)
            except:
                pass
        self.log("✓ Макрос завершен")
    
    def start_calibration(self):
        """Калибровка эмулятора"""
        messagebox.showinfo("Калибровка", "Наведи на ЛЕВЫЙ ВЕРХНИЙ угол эмулятора и нажми ОК")
        x1, y1 = self.get_mouse()
        messagebox.showinfo("Калибровка", "Наведи на ПРАВЫЙ НИЖНИЙ угол эмулятора и нажми ОК")
        x2, y2 = self.get_mouse()
        self.calib = {"x": x1, "y": y1, "w": max(1, x2-x1), "h": max(1, y2-y1)}
        self.log(f"Калибровка: ({x1},{y1})-({x2},{y2})")
        self.save_settings()
    
    def get_mouse(self):
        """Получение позиции мыши"""
        pt = POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y
    
    def restart_adb(self):
        """Перезапуск ADB"""
        try:
            self.log("🔄 Перезапуск ADB...")
            with self.adb_lock:
                if self.adb_pipe:
                    try:
                        self.adb_pipe.terminate()
                    except:
                        pass
                    self.adb_pipe = None
                
                subprocess.run([ADB, "kill-server"], capture_output=True, timeout=5)
                time.sleep(1)
                subprocess.run([ADB, "start-server"], capture_output=True, timeout=10)
                time.sleep(1)
                self.init_adb_pipe()
            self.log("✅ ADB перезапущен")
        except Exception as e:
            self.log(f"❌ Ошибка ADB: {e}")
    
    def calibrate_ocr(self):
        """Калибровка области OCR"""
        with mss.mss() as sct:
            img = np.array(sct.grab(sct.monitors[1]))
            roi = cv2.selectROI("Выделите область цены", cv2.cvtColor(img, cv2.COLOR_BGRA2BGR), False)
            cv2.destroyAllWindows()
            if roi[2] > 5:
                self.ocr_config.update({
                    'left': int(roi[0]), 'top': int(roi[1]),
                    'width': int(roi[2]), 'height': int(roi[3])
                })
                self.save_settings()
                self.log("✅ Область OCR сохранена")
    
    def save_ocr_action(self):
        """Сохранение настроек OCR"""
        try:
            old_count = self.ocr_config['slot_count']
            new_count = int(self.ocr_count_ent.get())
            new_step = int(self.ocr_step_ent.get())
            
            self.ocr_config['slot_count'] = new_count
            self.ocr_config['ocr_step'] = new_step
            
            if old_count != new_count:
                self.macro_slots_count = new_count
                self.update_thread_pool()
                self.rebuild_macro_buttons()
                
            self.save_settings()
            messagebox.showinfo("Успех", f"Настройки OCR сохранены\nСлотов: {new_count}")
        except Exception as e:
            messagebox.showerror("Ошибка", f"Введите числа: {e}")
    
    def save_conditions(self):
        """Сохранение условий"""
        self.save_settings()
        messagebox.showinfo("Успех", "Условия сохранены")
    
    def save_telegram_settings(self):
        """Сохранение Telegram"""
        self.save_settings()
        messagebox.showinfo("Успех", "Настройки Telegram сохранены")
    
    def test_telegram(self):
        """Тест Telegram"""
        msg = f"""🤖 <b>Sticker Vision Pro</b>
✅ Тест
🕐 {datetime.now().strftime('%H:%M:%S')}"""
        
        if self.send_telegram_message(msg):
            messagebox.showinfo("Успех", "Сообщение отправлено")
        else:
            messagebox.showerror("Ошибка", "Не удалось отправить")
    
    def get_telegram_updates(self):
        """Получение обновлений Telegram"""
        token = self.telegram_config['token'].get().strip()
        if not token:
            messagebox.showerror("Ошибка", "Введите токен")
            return
        
        try:
            url = f"https://api.telegram.org/bot{token}/getUpdates"
            with urllib.request.urlopen(url, timeout=5) as response:
                data = json_lib.loads(response.read().decode('utf-8'))
                if data.get("ok") and data.get("result"):
                    msg = "Найденные chat_id:\n\n"
                    for update in data["result"]:
                        if "message" in update and "chat" in update["message"]:
                            chat = update["message"]["chat"]
                            msg += f"📌 {chat.get('username', 'Unknown')}: {chat['id']}\n"
                    messagebox.showinfo("Chat ID", msg)
                else:
                    messagebox.showinfo("Инфо", "Нет новых сообщений")
        except Exception as e:
            messagebox.showerror("Ошибка", str(e))
    
    def setup_hotkeys(self):
        """Настройка горячих клавиш"""
        try:
            keyboard.add_hotkey("F1", self.start_calibration)
            keyboard.add_hotkey("F8", self.save_point)
            keyboard.add_hotkey("F10", self.run_macro_thread)
            self.log("⌨️ Горячие клавиши: F1 - калибровка, F8 - сохранить точку, F10 - тест макроса")
        except:
            pass
    
    def save_point(self):
        """Сохранение точки (F8)"""
        if self.active_macro_idx is not None:
            self.log(f"📌 F8 нажат, сохранение точки для шага {self.active_macro_idx + 1}")
            self.save_point_and_color_fast(self.active_macro_idx)
        else:
            self.log("⚠ Сначала выберите шаг макроса")
    
    def run_test(self):
        """Тест наклеек"""
        if not self.sticker_areas:
            messagebox.showwarning("!", "Сначала захватите зоны в настройках зон!")
            return
        res = []
        h = self.slot_height.get()
        count = self.ocr_config['slot_count']
        for i in range(count):
            found = 0
            for a in self.sticker_areas:
                if self.check_sticker_advanced((a[0], a[1] + i * h, a[2], a[3] + i * h)):
                    found += 1
            res.append(f"Слот {i+1}: {found} накл.")
        messagebox.showinfo("Тест наклеек", f"Проверено слотов: {count}\n" + "\n".join(res))
    
    def capture_zones(self):
        """Захват зон наклеек"""
        messagebox.showinfo("Инструкция", "Выделите 4 зоны наклеек.")
        captured = []
        for i in range(4):
            area = self.draw_selector()
            if area:
                captured.append(area)
        if len(captured) == 4:
            self.sticker_areas = captured
            self.save_settings()
            self.log("✅ 4 зоны наклеек сохранены")
    
    def draw_selector(self):
        """Окно выбора области"""
        selector = tk.Toplevel()
        selector.attributes("-fullscreen", True, "-alpha", 0.3, "-topmost", True)
        canvas = tk.Canvas(selector, bg="grey", cursor="cross")
        canvas.pack(fill="both", expand=True)
        data = {"res": None, "x": 0, "y": 0, "rect": None}
        
        def start(e):
            data["x"], data["y"] = e.x, e.y
            data["rect"] = canvas.create_rectangle(e.x, e.y, e.x, e.y, outline="lime", width=2)
        
        def move(e):
            if data["rect"]:
                canvas.coords(data["rect"], data["x"], data["y"], e.x, e.y)
        
        def end(e):
            data["res"] = (min(data["x"], e.x), min(data["y"], e.y), max(data["x"], e.x), max(data["y"], e.y))
            selector.destroy()
        
        canvas.bind("<Button-1>", start)
        canvas.bind("<B1-Motion>", move)
        canvas.bind("<ButtonRelease-1>", end)
        
        self.root.wait_window(selector)
        return data["res"]
    
    def select_macro_image(self, idx):
        """Выбор изображения для макроса"""
        path = filedialog.askopenfilename(filetypes=[("Images", "*.png *.jpg *.bmp")])
        if path:
            self.macro_steps[idx]["image_path"] = path
            self.macro_steps[idx]["label"].config(text=os.path.basename(path), fg="blue")
            self.macro_steps[idx]["coords"] = [None, None]
    
    def save_settings(self):
        """Сохранение всех настроек"""
        try:
            macro_data = []
            for step in self.macro_steps:
                if step["valid"]:
                    macro_data.append({
                        "coords": step["coords"],
                        "image_path": step["image_path"],
                        "type": step["type"],
                        "delay": step["delay"].get(),
                        "interval": step["interval"].get(),
                        "name": step.get("name", ""),
                        "color_check": step.get("color_check", {
                            "enabled": False,
                            "coords": [None, None],
                            "color": [None, None, None],
                            "tolerance": 10
                        })
                    })
            
            conditions_data = {
                'enabled': self.conditions['enabled'].get(),
                'sticker_1': {
                    'enabled': self.conditions['sticker_1']['enabled'].get(),
                    'price_max': self.conditions['sticker_1']['price_max'].get()
                },
                'sticker_2': {
                    'enabled': self.conditions['sticker_2']['enabled'].get(),
                    'price_max': self.conditions['sticker_2']['price_max'].get()
                },
                'sticker_3': {
                    'enabled': self.conditions['sticker_3']['enabled'].get(),
                    'price_max': self.conditions['sticker_3']['price_max'].get()
                },
                'sticker_4': {
                    'enabled': self.conditions['sticker_4']['enabled'].get(),
                    'price_max': self.conditions['sticker_4']['price_max'].get()
                },
                'use_confirm': self.conditions['use_confirm'].get()
            }
            
            speed_data = {
                'loop_speed': self.loop_speed.get()
            }
            
            telegram_data = {
                'enabled': self.telegram_config['enabled'].get(),
                'token': self.telegram_config['token'].get(),
                'chat_id': self.telegram_config['chat_id'].get(),
                'notify_purchases': self.telegram_config['notify_purchases'].get(),
                'notify_errors': self.telegram_config['notify_errors'].get()
            }
            
            data = {
                "areas": self.sticker_areas,
                "h": self.slot_height.get(),
                "ocr": self.ocr_config,
                "calib": self.calib,
                "macro_steps": macro_data,
                "conditions": conditions_data,
                "speed": speed_data,
                "telegram": telegram_data
            }
            
            try:
                with open(PRESETS_FILE, "w", encoding='utf-8') as f:
                    json.dump(data, f, indent=2, ensure_ascii=False)
                self.log("✓ Настройки сохранены")
            except PermissionError:
                temp_file = os.path.join(tempfile.gettempdir(), "advanced_settings_backup.json")
                with open(temp_file, "w", encoding='utf-8') as f:
                    json.dump(data, f, indent=2, ensure_ascii=False)
                self.log(f"✓ Настройки сохранены во временный файл: {temp_file}")
                messagebox.showinfo("Инфо", f"Настройки сохранены во временный файл:\n{temp_file}")
                
        except Exception as e:
            self.log(f"✗ Ошибка сохранения: {e}")
            traceback.print_exc()
    
    def load_settings(self):
        """Загрузка настроек"""
        if os.path.exists(PRESETS_FILE):
            try:
                with open(PRESETS_FILE, "r", encoding='utf-8') as f:
                    d = json.load(f)
                    self._apply_loaded_settings(d)
                    return
            except Exception as e:
                print(f"Ошибка загрузки из основного файла: {e}")
        
        temp_file = os.path.join(tempfile.gettempdir(), "advanced_settings_backup.json")
        if os.path.exists(temp_file):
            try:
                with open(temp_file, "r", encoding='utf-8') as f:
                    d = json.load(f)
                    self._apply_loaded_settings(d)
                    self.log("✓ Настройки загружены из временного файла")
            except Exception as e:
                print(f"Ошибка загрузки из временного файла: {e}")
                self.rebuild_macro_buttons()
        else:
            self.rebuild_macro_buttons()
    
    def _apply_loaded_settings(self, d):
        """Применение загруженных настроек"""
        try:
            self.sticker_areas = d.get("areas", [])
            self.slot_height.set(d.get("h", 85))
            self.ocr_config.update(d.get("ocr", {}))
            self.calib = d.get("calib", {"x": None, "y": None, "w": None, "h": None})
            
            self.update_thread_pool()
            self.macro_slots_count = self.ocr_config['slot_count']
            
            cond = d.get("conditions", {})
            if cond:
                self.conditions['enabled'].set(cond.get('enabled', False))
                
                for i in range(1, 5):
                    key = f'sticker_{i}'
                    if key in cond:
                        self.conditions[key]['enabled'].set(cond[key].get('enabled', False))
                        self.conditions[key]['price_max'].set(cond[key].get('price_max', '100'))
                
                self.conditions['use_confirm'].set(cond.get('use_confirm', True))
            
            speed = d.get("speed", {})
            if speed:
                self.loop_speed.set(speed.get('loop_speed', 1.0))
            
            telegram = d.get("telegram", {})
            if telegram:
                self.telegram_config['enabled'].set(telegram.get('enabled', False))
                self.telegram_config['token'].set(telegram.get('token', ''))
                self.telegram_config['chat_id'].set(telegram.get('chat_id', ''))
                self.telegram_config['notify_purchases'].set(telegram.get('notify_purchases', True))
                self.telegram_config['notify_errors'].set(telegram.get('notify_errors', True))
            
            macro_data = d.get("macro_steps", [])
            if macro_data:
                for step in self.macro_steps:
                    if step.get("frame"):
                        step["frame"].destroy()
                self.macro_steps.clear()
                
                for step_data in macro_data:
                    self.add_macro_step_with_label(step_data.get("name", "Шаг"), step_data.get("type", "purchase"))
                    idx = len(self.macro_steps) - 1
                    if idx >= 0:
                        self.macro_steps[idx]["coords"] = step_data.get("coords", [None, None])
                        self.macro_steps[idx]["image_path"] = step_data.get("image_path")
                        self.macro_steps[idx]["type"] = step_data.get("type", "purchase")
                        self.macro_steps[idx]["delay"].delete(0, tk.END)
                        self.macro_steps[idx]["delay"].insert(0, step_data.get("delay", "0.1"))
                        self.macro_steps[idx]["interval"].delete(0, tk.END)
                        self.macro_steps[idx]["interval"].insert(0, step_data.get("interval", "1.0"))
                        self.macro_steps[idx]["name"] = step_data.get("name", f"Шаг {idx+1}")
                        
                        color_check = step_data.get("color_check", {})
                        if color_check and color_check.get("enabled"):
                            self.macro_steps[idx]["color_check"] = color_check
                            if color_check.get("color") and color_check["color"][0] is not None:
                                c = color_check["color"]
                                if step_data.get("type") == "timer":
                                    self.macro_steps[idx]["label"].config(text=f"⏱️ RGB{c[0]},{c[1]},{c[2]}", fg="#f39c12")
                                else:
                                    self.macro_steps[idx]["label"].config(text=f"🎨 RGB{c[0]},{c[1]},{c[2]}", fg="#9b59b6")
                        elif step_data.get("image_path"):
                            self.macro_steps[idx]["label"].config(text=os.path.basename(step_data["image_path"]), fg="blue")
                        elif step_data.get("coords") and step_data["coords"][0] is not None:
                            if step_data.get("type") == "timer":
                                self.macro_steps[idx]["label"].config(text=f"⏱️ {step_data['coords'][0]},{step_data['coords'][1]}", fg="#f39c12")
                            else:
                                self.macro_steps[idx]["label"].config(text=f"🎯 {step_data['coords'][0]},{step_data['coords'][1]}", fg="#2ecc71")
            else:
                self.rebuild_macro_buttons()
                
        except Exception as e:
            print(f"Ошибка применения настроек: {e}")
            self.rebuild_macro_buttons()
    
    def log(self, message):
        """Логирование с автоматической очисткой старых записей"""
        try:
            timestamp = datetime.now().strftime('%H:%M:%S')
            self.log_area.insert(tk.END, f"[{timestamp}] {message}\n")
            
            # Очистка лога: оставляем только последние 100 строк
            line_count = int(self.log_area.index('end-1c').split('.')[0])
            if line_count > 105: # Небольшой запас перед очисткой
                self.log_area.delete('1.0', f'{line_count - 100}.0')
            
            self.log_area.see(tk.END)
        except Exception as e:
            print(f"Ошибка логирования: {e}")
    
    def draw_play(self):
        """Рисуем Play"""
        self.canvas.delete("all")
        self.canvas.create_polygon(25, 20, 25, 60, 55, 40, fill="#2ecc71")
    
    def draw_pause(self):
        """Рисуем Pause"""
        self.canvas.delete("all")
        self.canvas.create_rectangle(25, 20, 35, 60, fill="#e74c3c")
        self.canvas.create_rectangle(45, 20, 55, 60, fill="#e74c3c")

if __name__ == "__main__":
    root = tk.Tk()
    app = StickerApp(root)
    root.mainloop()