import keyboard
import threading
import time

class KeyRepeater:
    def __init__(self):
        self.active_key = None
        self.is_active = False
        self.is_waiting_for_selection = False
        self.repeat_thread = None
        self.running = True
        
    def start_repeating(self, key):
        """Начинает повторять нажатие клавиши каждую секунду"""
        if self.repeat_thread and self.repeat_thread.is_alive():
            return  # Уже работает
        
        self.active_key = key
        self.is_active = True
        
        def repeat():
            while self.is_active and self.running:
                keyboard.press_and_release(key)
                print(f"Нажата клавиша: {key}")
                time.sleep(1)
        
        self.repeat_thread = threading.Thread(target=repeat, daemon=True)
        self.repeat_thread.start()
        print(f"✓ Начато повторение клавиши: {key}")
    
    def stop_repeating(self):
        """Останавливает повторение"""
        self.is_active = False
        self.active_key = None
        print("⏸ Повторение остановлено")
    
    def on_r_pressed(self):
        """Обработчик нажатия R"""
        if self.is_waiting_for_selection:
            # Если уже ждем выбора - отменяем ожидание
            self.is_waiting_for_selection = False
            self.stop_repeating()
            print("⏸ Режим ожидания отменен")
        elif not self.is_active:
            # Если не активен - начинаем ждать выбора
            self.is_waiting_for_selection = True
            print("⌛ Ожидание выбора клавиши (Q, W или E)...")
        else:
            # Если активен - останавливаем
            self.stop_repeating()
            self.is_waiting_for_selection = True
            print("⌛ Ожидание выбора клавиши (Q, W или E)...")
    
    def on_key_selected(self, key):
        """Обработчик выбора клавиши Q, W или E"""
        if self.is_waiting_for_selection:
            # Если ждем выбора - начинаем повторять
            self.is_waiting_for_selection = False
            self.start_repeating(key)
        elif self.is_active:
            # Если уже активен - меняем клавишу
            self.stop_repeating()
            time.sleep(0.1)  # Небольшая задержка для остановки
            self.start_repeating(key)
    
    def run(self):
        """Запускает скрипт"""
        print("=" * 60)
        print("Скрипт автоматического нажатия клавиш")
        print("=" * 60)
        print("\nИнструкция:")
        print("  R - активировать/деактивировать режим")
        print("  Q, W, E - выбрать клавишу для повторения")
        print("  ESC - выход из программы")
        print("\nНажмите R для начала...\n")
        
        # Регистрируем обработчики
        keyboard.on_press_key('r', lambda _: self.on_r_pressed())
        keyboard.on_press_key('q', lambda _: self.on_key_selected('q'))
        keyboard.on_press_key('w', lambda _: self.on_key_selected('w'))
        keyboard.on_press_key('e', lambda _: self.on_key_selected('e'))
        
        # Ждем ESC для выхода
        keyboard.wait('esc')
        self.running = False
        self.stop_repeating()
        print("\n✓ Программа завершена")

if __name__ == "__main__":
    try:
        repeater = KeyRepeater()
        repeater.run()
    except KeyboardInterrupt:
        print("\n✓ Программа завершена")


