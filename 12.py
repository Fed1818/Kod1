import pyautogui
import json
import os
import time
import tkinter as tk
from tkinter import messagebox, simpledialog, Listbox
from tkinter import ttk
from PIL import ImageGrab, Image, ImageEnhance, ImageFilter, ImageTk
import cv2
import numpy as np
from pynput import keyboard, mouse
from scipy import ndimage
from scipy.ndimage import generate_binary_structure

PRESETS_FILE = "sticker_detector_presets.json"

# Константы
SLOTS_COUNT = 8
STICKERS_PER_SLOT = 4

def auto_detect_slot_height():
    """Автоматическое определение высоты слота"""
    try:
        positions = []
        
        def on_click(x, y, button, pressed):
            if pressed and button == mouse.Button.left:
                positions.append((x, y))
                print(f"📍 Захвачена позиция: ({x}, {y})")
                return False  # Stop listener after click
        
        # Первая позиция
        messagebox.showinfo("Автоопределение высоты", 
                          "Наведите курсор на ВЕРХНИЙ ЛЕВЫЙ УГОЛ ПЕРВОГО СЛОТА и нажмите ЛКМ")
        
        with mouse.Listener(on_click=on_click) as listener:
            listener.join()
        
        time.sleep(0.5)  # Небольшая пауза
        
        # Вторая позиция  
        messagebox.showinfo("Автоопределение высоты", 
                          "Наведите курсор на ВЕРХНИЙ ЛЕВЫЙ УГОЛ ВТОРОГО СЛОТА и нажмите ЛКМ")
        
        with mouse.Listener(on_click=on_click) as listener:
            listener.join()
        
        if len(positions) < 2:
            messagebox.showwarning("Ошибка", f"Получено только {len(positions)} позиций из 2!")
            return None
        
        # Вычисляем разницу по Y
        height = abs(positions[1][1] - positions[0][1])
        
        messagebox.showinfo("Результат", f"Определена высота слота: {height}px\n\n"
                                       f"Позиция 1: {positions[0]}\n"
                                       f"Позиция 2: {positions[1]}")
        return height
        
    except Exception as e:
        messagebox.showerror("Ошибка", f"Не удалось определить высоту: {e}")
        return None

def capture_areas_sequentially():
    """Захват 4 областей с зеленым прямоугольником"""
    areas = []
    
    try:
        for i in range(4):
            messagebox.showinfo(f"Захват области {i+1}", 
                              f"Захватите область {i+1} из 4\n\n"
                              f"Область {i+1}: {'Верхняя левая' if i == 0 else 'Верхняя правая' if i == 1 else 'Нижняя левая' if i == 2 else 'Нижняя правая'}\n\n"
                              "Нажмите ЛКМ и тяните для выделения зеленой области")
            
            # Создаем окно для выделения
            overlay = tk.Toplevel()
            overlay.attributes("-fullscreen", True)
            overlay.attributes("-alpha", 0.3)
            overlay.configure(bg='black')
            overlay.attributes("-topmost", True)
            
            canvas = tk.Canvas(overlay, highlightthickness=0, bg='black')
            canvas.pack(fill=tk.BOTH, expand=True)
            
            # Инструкция
            instruction = tk.Label(overlay, 
                                 text="Тяните мышку для выделения зеленой области\nESC - отмена", 
                                 font=("Arial", 16), fg="white", bg="black")
            instruction.place(relx=0.5, rely=0.05, anchor=tk.CENTER)
            
            start_x, start_y = None, None
            current_rect = None
            area_coords = None
            
            def on_click(x, y, button, pressed):
                nonlocal start_x, start_y, current_rect
                if pressed and button == mouse.Button.left:
                    start_x, start_y = x, y
                    # Создаем зеленый прямоугольник
                    current_rect = canvas.create_rectangle(x, y, x, y, outline='lime', width=3, fill='')
                elif not pressed and current_rect:
                    # Завершаем выделение
                    end_x, end_y = x, y
                    x1 = min(start_x, end_x)
                    y1 = min(start_y, end_y)
                    x2 = max(start_x, end_x)
                    y2 = max(start_y, end_y)
                    
                    nonlocal area_coords
                    area_coords = (x1, y1, x2, y2)
                    overlay.destroy()
                    return False
            
            def on_move(x, y):
                nonlocal current_rect, start_x, start_y
                if current_rect is not None and start_x is not None and start_y is not None:
                    # Обновляем зеленый прямоугольник
                    canvas.coords(current_rect, start_x, start_y, x, y)
            
            def on_escape():
                nonlocal area_coords
                area_coords = None
                overlay.destroy()
            
            # Слушатели мыши
            listener_click = mouse.Listener(on_click=on_click)
            listener_move = mouse.Listener(on_move=on_move)
            
            listener_click.start()
            listener_move.start()
            
            # Кнопка отмены
            cancel_btn = tk.Button(overlay, text="ОТМЕНА (ESC)", bg="red", fg="white",
                                  command=on_escape, font=("Arial", 14))
            cancel_btn.place(relx=0.5, rely=0.95, anchor=tk.CENTER)
            
            # Ждем завершения
            overlay.wait_window()
            
            # Останавливаем слушатели
            listener_click.stop()
            listener_move.stop()
            
            if area_coords:
                x1, y1, x2, y2 = area_coords
                # Проверяем что область не слишком маленькая
                if (x2 - x1) > 10 and (y2 - y1) > 10:
                    areas.append(area_coords)
                    print(f"✅ Захвачена область {i+1}: ({x1}, {y1}, {x2}, {y2})")
                    
                    # Показываем превью
                    try:
                        preview_img = ImageGrab.grab(bbox=area_coords)
                        preview_img.thumbnail((150, 100))
                        preview_photo = ImageTk.PhotoImage(preview_img)
                        
                        preview_window = tk.Toplevel()
                        preview_window.title(f"Область {i+1}")
                        preview_window.geometry("250x150")
                        
                        tk.Label(preview_window, text=f"Область {i+1} захвачена", 
                                font=("Arial", 10)).pack(pady=5)
                        img_label = tk.Label(preview_window, image=preview_photo)
                        img_label.image = preview_photo
                        img_label.pack(pady=5)
                        
                        preview_window.after(1000, preview_window.destroy)
                    except:
                        pass
                else:
                    messagebox.showwarning("Маленькая область", "Область слишком маленькая! Попробуйте еще раз.")
                    i -= 1  # Повторяем эту область
            else:
                if i > 0:  # Если не первая область, спрашиваем продолжить
                    continue_capture = messagebox.askyesno("Продолжить?", 
                                                         "Не удалось захватить область. Продолжить захват остальных областей?")
                    if not continue_capture:
                        break
                else:
                    messagebox.showwarning("Ошибка", "Не удалось захватить первую область!")
                    break
            
            time.sleep(0.5)
        
        if areas:
            messagebox.showinfo("Успех", f"Захвачено {len(areas)} областей!")
            return areas
        else:
            messagebox.showwarning("Ошибка", "Не удалось захватить ни одной области!")
            return []
            
    except Exception as e:
        messagebox.showerror("Ошибка", f"Ошибка при захвате областей: {e}")
        return []

def get_contours_count_balanced(region):
    """СБАЛАНСИРОВАННЫЙ подсчет контуров - находит ВСЕ настоящие наклейки"""
    try:
        left_x, top_y, right_x, bottom_y = region
        img = ImageGrab.grab(bbox=(left_x, top_y, right_x, bottom_y))
        
        cv_img = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        gray = cv2.cvtColor(cv_img, cv2.COLOR_BGR2GRAY)
        
        # Адаптивная бинаризация для лучшего обнаружения
        binary = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, 
                                      cv2.THRESH_BINARY, 11, 2)
        
        # Морфологические операции для улучшения контуров
        kernel = np.ones((2,2), np.uint8)
        binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)
        
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        # БАЛАНСИРОВАННЫЕ фильтры контуров
        min_contour_area = 10   # Нормальная минимальная площадь
        max_contour_area = 800  # Увеличенная максимальная площадь
        
        valid_contours = []
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < min_contour_area or area > max_contour_area:
                continue
                
            # Проверка соотношения сторон (более гибкая)
            x, y, w, h = cv2.boundingRect(cnt)
            aspect_ratio = w / (h + 1e-8)
            if aspect_ratio < 0.2 or aspect_ratio > 5.0:  # Более широкий диапазон
                continue
                
            # Проверка компактности контура
            perimeter = cv2.arcLength(cnt, True)
            if perimeter == 0:
                continue
            circularity = 4 * np.pi * area / (perimeter * perimeter)
            if circularity < 0.1:  # Слишком вытянутые контуры отбрасываем
                continue
                
            valid_contours.append(cnt)
        
        return len(valid_contours)
        
    except Exception as e:
        print(f"Ошибка подсчета контуров: {e}")
        return 0

def calculate_texture_complexity(region):
    """Вычисляет сложность текстуры изображения"""
    try:
        img = ImageGrab.grab(bbox=region)
        gray = np.array(img.convert("L"))
        
        # Вычисление энтропии текстуры
        hist, _ = np.histogram(gray, bins=256, range=(0, 255))
        hist = hist[hist > 0]  # Убираем нулевые значения
        prob = hist / hist.sum()
        entropy = -np.sum(prob * np.log2(prob))
        
        return entropy
    except:
        return 0

def calculate_color_variety(region):
    """Вычисляет разнообразие цветов"""
    try:
        img = ImageGrab.grab(bbox=region)
        img_array = np.array(img)
        
        # Уменьшаем разрешение для ускорения
        small_img = cv2.resize(img_array, (50, 50))
        
        # Переводим в HSV для лучшего анализа цвета
        hsv = cv2.cvtColor(small_img, cv2.COLOR_RGB2HSV)
        
        # Количество уникальных оттенков
        unique_hues = len(np.unique(hsv[:,:,0]))
        
        return unique_hues
    except:
        return 0

def detect_sticker_comprehensive(region, slot_index, trainer=None, use_ai=False, total_stickers_found=0):
    """КОМПЛЕКСНОЕ определение наклейки - находит ВСЕ настоящие"""
    
    # 1. ОСНОВНОЙ МЕТОД: контуры
    contours_count = get_contours_count_balanced(region)
    
    # БАЛАНСИРОВАННЫЕ пороги
    contour_threshold = 3  # Оптимальный порог для большинства наклеек
    
    if contours_count >= contour_threshold:
        print(f"✅ Слот {slot_index + 1}: {contours_count} контуров = НАКЛЕЙКА")
        return True
    
    # 2. ДОПОЛНИТЕЛЬНЫЕ МЕТОДЫ для сложных случаев
    
    try:
        img = ImageGrab.grab(bbox=region)
        gray = np.array(img.convert("L"))
        img_array = np.array(img)
        
        # Проверка сложности текстуры
        texture_entropy = calculate_texture_complexity(region)
        if texture_entropy > 5.0:  # Высокая энтропия = сложная текстура
            print(f"🎨 Слот {slot_index + 1}: сложная текстура (энтропия {texture_entropy:.2f})")
            return True
        
        # Проверка цветового разнообразия
        color_variety = calculate_color_variety(region)
        if color_variety > 15:  # Много разных цветов
            print(f"🌈 Слот {slot_index + 1}: много цветов ({color_variety})")
            return True
        
        # Проверка контрастности
        contrast = np.std(gray)
        if contrast > 60:  # Высокая контрастность
            bright_pixels = np.sum(gray > 200) / gray.size
            dark_pixels = np.sum(gray < 50) / gray.size
            
            # Если есть и яркие и темные области - вероятно наклейка
            if bright_pixels > 0.2 and dark_pixels > 0.1:
                print(f"⚡ Слот {slot_index + 1}: высокая контрастность {contrast:.1f}")
                return True
        
        # Проверка градиентов (резкие переходы)
        sobelx = cv2.Sobel(gray, cv2.CV_64F, 1, 0, ksize=3)
        sobely = cv2.Sobel(gray, cv2.CV_64F, 0, 1, ksize=3)
        gradient_magnitude = np.sqrt(sobelx**2 + sobely**2)
        strong_gradients = np.sum(gradient_magnitude > 100) / gradient_magnitude.size
        
        if strong_gradients > 0.1:  # Много резких переходов
            print(f"🔍 Слот {slot_index + 1}: резкие переходы ({strong_gradients:.2f})")
            return True
            
    except Exception as e:
        print(f"Ошибка дополнительных проверок: {e}")
    
    # 3. AI проверка если обучен
    if use_ai and trainer:
        result, confidence = trainer.predict_strict(region, total_stickers_found)
        if result and confidence > 0.7:
            print(f"🤖 AI: Слот {slot_index + 1} - уверенность {confidence:.3f}")
            return True
    
    print(f"❌ Слот {slot_index + 1}: не обнаружено (контуров: {contours_count})")
    return False

class UltraStrictStickerTrainer:
    def __init__(self):
        self.positive_samples = []
        self.negative_samples = []
        self.empty_samples = []
        self.is_trained = False
        self.threshold = 0.7
        
    def add_positive_sample(self, region):
        features = self.extract_features(region)
        self.positive_samples.append(features)
        
    def add_negative_sample(self, region):
        features = self.extract_features(region)
        self.negative_samples.append(features)
        
    def add_empty_sample(self, region):
        features = self.extract_features(region)
        self.empty_samples.append(features)
        
    def extract_features(self, region):
        try:
            img = ImageGrab.grab(bbox=region)
            cv_img = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
            
            features = []
            gray = cv2.cvtColor(cv_img, cv2.COLOR_BGR2GRAY)
            
            # Базовые признаки
            hist = cv2.calcHist([gray], [0], None, [16], [0, 256])
            features.extend(hist.flatten() / (np.sum(hist) + 1e-8))
            
            features.append(np.mean(gray) / 255.0)
            features.append(np.std(gray) / 255.0)
            
            edges = cv2.Canny(gray, 50, 150)
            edge_density = np.sum(edges > 0) / (edges.size + 1e-8)
            features.append(edge_density)
            
            # Дополнительные признаки
            features.append(calculate_texture_complexity(region) / 8.0)
            features.append(calculate_color_variety(region) / 50.0)
            
            return np.array(features)
        except Exception as e:
            print(f"Ошибка извлечения признаков: {e}")
            return np.zeros(21)
    
    def train(self):
        if len(self.positive_samples) < 2 or len(self.negative_samples) < 2:
            return False
            
        self.positive_center = np.mean(self.positive_samples, axis=0)
        self.negative_center = np.mean(self.negative_samples, axis=0)
        self.empty_center = np.mean(self.empty_samples, axis=0) if self.empty_samples else self.negative_center
        
        self.is_trained = True
        return True
    
    def predict_strict(self, region, total_stickers_found):
        if not self.is_trained:
            return False, 0.0
            
        features = self.extract_features(region)
        if len(features) == 0:
            return False, 0.0
        
        dist_positive = np.sqrt(np.sum(((features - self.positive_center) ** 2)))
        dist_negative = np.sqrt(np.sum(((features - self.negative_center) ** 2)))
        
        total_dist = dist_positive + dist_negative
        if total_dist == 0:
            return False, 0.0
        
        confidence = 1.0 - (dist_positive / total_dist)
        result = confidence > self.threshold
        
        return result, confidence

def train_detector_comprehensive(trainer, sticker_areas_all_slots):
    """Комплексное обучение детектора"""
    messagebox.showinfo("Обучение детектора", 
                       "Обучим детектор находить ВСЕ настоящие наклейки!")
    
    trained_positive = 0
    trained_negative = 0
    
    # Берем разнообразные области для обучения
    training_areas = []
    
    # Явные наклейки (первые слоты)
    for slot_idx in [0, 1, 2]:
        if slot_idx < len(sticker_areas_all_slots):
            training_areas.extend(sticker_areas_all_slots[slot_idx][:3])
    
    # Сложные случаи (последние слоты)
    for slot_idx in [5, 6, 7]:
        if slot_idx < len(sticker_areas_all_slots):
            training_areas.extend(sticker_areas_all_slots[slot_idx][1:4])
    
    print(f"🎯 Обучаем на {len(training_areas)} областях")
    
    for i, area in enumerate(training_areas):
        try:
            img = ImageGrab.grab(bbox=area)
            img.thumbnail((200, 150))
            photo = ImageTk.PhotoImage(img)
            
            train_window = tk.Toplevel()
            train_window.title("ОБУЧЕНИЕ ДЕТЕКТОРА")
            train_window.geometry("400x300")
            train_window.attributes("-topmost", True)
            
            tk.Label(train_window, text="Это наклейка?", font=("Arial", 12, "bold")).pack(pady=10)
            
            img_label = tk.Label(train_window, image=photo)
            img_label.image = photo
            img_label.pack(pady=10)
            
            user_choice = None
            
            def on_yes():
                nonlocal user_choice
                user_choice = "yes"
                train_window.destroy()
            
            def on_no():
                nonlocal user_choice
                user_choice = "no" 
                train_window.destroy()
            
            btn_frame = tk.Frame(train_window)
            btn_frame.pack(pady=10)
            
            tk.Button(btn_frame, text="✅ ДА, НАКЛЕЙКА", bg="green", fg="white",
                     command=on_yes, font=("Arial", 10)).pack(side="left", padx=5)
            tk.Button(btn_frame, text="❌ НЕТ", bg="red", fg="white",
                     command=on_no, font=("Arial", 10)).pack(side="left", padx=5)
            
            train_window.wait_window()
            
            if user_choice == "yes":
                trainer.add_positive_sample(area)
                trained_positive += 1
                print(f"✅ Наклейка {trained_positive}")
            elif user_choice == "no":
                trainer.add_negative_sample(area)
                trained_negative += 1
                print(f"❌ Не наклейка {trained_negative}")
                
        except Exception as e:
            print(f"❌ Ошибка при обучении: {e}")
            continue
    
    if trainer.train():
        print(f"🎯 Модель обучена: {trained_positive} наклеек, {trained_negative} не-наклеек")
        return True
    else:
        print("❌ Недостаточно данных для обучения")
        return False

class ComprehensiveStickerDetector:
    def __init__(self, root):
        self.root = root
        self.root.title("УМНЫЙ детектор наклеек - находит ВСЕ!")
        self.root.geometry("750x600")
        
        self.sticker_areas = []
        self.slot_height = 85
        self.sticker_areas_all_slots = []
        self.trainer = UltraStrictStickerTrainer()
        self.use_ai = False
        
        self.create_widgets()
        
    def create_widgets(self):
        tk.Label(self.root, text="🎯 УМНЫЙ ДЕТЕКТОР НАКЛЕЕК", 
                font=("Arial", 16, "bold"), fg="blue").pack(pady=10)
        
        tk.Label(self.root, text="Находит ВСЕ настоящие наклейки с помощью 5 методов анализа!", 
                font=("Arial", 11), fg="green").pack(pady=5)
        
        # Режимы работы
        mode_frame = tk.Frame(self.root)
        mode_frame.pack(pady=10)
        
        tk.Label(mode_frame, text="Режим детектирования:", font=("Arial", 12, "bold")).pack()
        
        self.mode_var = tk.StringVar(value="comprehensive")
        modes = [
            ("🎯 КОМПЛЕКСНЫЙ (рекомендуется)", "comprehensive"),
            ("🤖 С AI-помощником", "ai_assisted"),
            ("📊 Только контуры", "contours_only")
        ]
        
        for text, value in modes:
            tk.Radiobutton(mode_frame, text=text, variable=self.mode_var,
                          value=value, font=("Arial", 10)).pack()
        
        # Кнопки управления
        btn_frame = tk.Frame(self.root)
        btn_frame.pack(pady=15)
        
        buttons = [
            ("🎯 Захватить 4 области", self.capture_areas, "blue"),
            ("📏 Автоопределение высоты", self.auto_detect_height, "purple"),
            ("🔄 Дублировать на слоты", self.duplicate_areas, "green"),
            ("🎓 Обучить детектор", self.train_detector, "orange"),
            ("🧪 ТЕСТ 8 СЛОТОВ", self.test_all_slots, "red"),
            ("📈 Статистика", self.show_stats, "gray")
        ]
        
        for text, command, color in buttons:
            tk.Button(btn_frame, text=text, command=command, 
                     bg=color, fg="white", font=("Arial", 10), 
                     width=20, height=2).pack(side="left", padx=5)
        
        # Информация
        self.info_label = tk.Label(self.root, 
                                  text="Захватите 4 области наклеек для начала работы", 
                                  font=("Arial", 11), wraplength=600)
        self.info_label.pack(pady=10)
        
        self.height_label = tk.Label(self.root, text=f"Высота слота: {self.slot_height}px", 
                                   font=("Arial", 10))
        self.height_label.pack()
        
        self.progress = ttk.Progressbar(self.root, orient="horizontal", length=600, mode="determinate")
        self.progress.pack(pady=10)
        
        self.status_label = tk.Label(self.root, text="Готов к работе", 
                                   font=("Arial", 10))
        self.status_label.pack()
        
    def auto_detect_height(self):
        height = auto_detect_slot_height()
        if height:
            self.slot_height = height
            self.height_label.config(text=f"Высота слота: {self.slot_height}px")
            self.info_label.config(text=f"✅ Высота определена: {self.slot_height}px")
    
    def capture_areas(self):
        self.sticker_areas = capture_areas_sequentially()
        if self.sticker_areas:
            self.info_label.config(text=f"✅ Захвачено {len(self.sticker_areas)} областей")
            self.duplicate_areas()
    
    def duplicate_areas(self):
        if not self.sticker_areas:
            messagebox.showwarning("Ошибка", "Сначала захватите области!")
            return
        
        self.sticker_areas_all_slots = []
        for slot_index in range(SLOTS_COUNT):
            slot_areas = []
            for area in self.sticker_areas:
                x1, y1, x2, y2 = area
                offset_y = slot_index * self.slot_height
                new_area = (x1, y1 + offset_y, x2, y2 + offset_y)
                slot_areas.append(new_area)
            self.sticker_areas_all_slots.append(slot_areas)
        
        self.info_label.config(text=f"✅ Области дублированы на {SLOTS_COUNT} слотов")
    
    def train_detector(self):
        if not self.sticker_areas_all_slots:
            messagebox.showwarning("Ошибка", "Сначала дублируйте области!")
            return
        
        if train_detector_comprehensive(self.trainer, self.sticker_areas_all_slots):
            self.use_ai = True
            self.status_label.config(text="AI: Обучен ✅", fg="green")
            self.info_label.config(text="✅ Детектор обучен! Теперь он умнее!")
    
    def test_all_slots(self):
        if not self.sticker_areas_all_slots:
            messagebox.showwarning("Ошибка", "Сначала дублируйте области!")
            return
        
        self.info_label.config(text="🔍 Сканирую 8 слотов...")
        self.root.update()
        
        results = {}
        total_found = 0
        
        self.progress['maximum'] = SLOTS_COUNT * STICKERS_PER_SLOT
        self.progress['value'] = 0
        
        for slot_index, slot_areas in enumerate(self.sticker_areas_all_slots):
            slot_stickers = 0
            
            for area in slot_areas:
                mode = self.mode_var.get()
                use_ai = (mode == "ai_assisted") and self.use_ai
                
                if mode == "contours_only":
                    contours_count = get_contours_count_balanced(area)
                    has_sticker = contours_count >= 3
                else:
                    has_sticker = detect_sticker_comprehensive(area, slot_index, self.trainer, use_ai, total_found)
                
                if has_sticker:
                    slot_stickers += 1
                
                self.progress['value'] += 1
                self.root.update()
                time.sleep(0.03)
            
            results[slot_index] = slot_stickers
            total_found += slot_stickers
        
        self.show_results(results, total_found)
        self.info_label.config(text=f"✅ Найдено {total_found}/32 наклеек")
    
    def show_results(self, results, total_found):
        result_window = tk.Toplevel(self.root)
        result_window.title("Результаты поиска")
        result_window.geometry("500x400")
        
        tk.Label(result_window, text="🎯 РЕЗУЛЬТАТЫ ПОИСКА", 
                font=("Arial", 16, "bold")).pack(pady=10)
        
        tk.Label(result_window, text=f"Всего найдено: {total_found}/32 наклеек", 
                font=("Arial", 14), fg="blue").pack(pady=5)
        
        # Детали по слотам
        details_frame = tk.Frame(result_window)
        details_frame.pack(pady=10)
        
        for slot, count in results.items():
            slot_frame = tk.Frame(details_frame)
            slot_frame.pack(fill="x", padx=20, pady=2)
            
            color = "red" if count > 0 else "green"
            tk.Label(slot_frame, text=f"Слот {slot+1}:", width=8, anchor="w").pack(side="left")
            tk.Label(slot_frame, text=f"{count} наклеек", fg=color, font=("Arial", 10, "bold")).pack(side="left")
    
    def show_stats(self):
        stats_text = """
📊 УМНЫЙ ДЕТЕКТОР использует 5 методов:

1. 📐 Анализ контуров
2. 🎨 Сложность текстуры  
3. 🌈 Разнообразие цветов
4. ⚡ Контрастность
5. 🔍 Резкие переходы

+ 🤖 AI-помощник (если обучен)

🎯 Цель: найти ВСЕ настоящие наклейки!
"""
        messagebox.showinfo("Статистика детектора", stats_text)

# Запуск приложения
if __name__ == "__main__":
    root = tk.Tk()
    app = ComprehensiveStickerDetector(root)
    root.mainloop()