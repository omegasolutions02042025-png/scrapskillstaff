import json
from pathlib import Path
from playwright.sync_api import sync_playwright

def save_browser_profile():
    """Открывает браузер, переходит на сайт и сохраняет профиль после нажатия Enter"""
    
    # Путь к профилю браузера
    profile_dir = Path("browser_profile")
    
    with sync_playwright() as p:
        # Запускаем браузер с постоянным профилем (user_data_dir)
        # Это сохранит все состояние браузера, включая cookies, localStorage, IndexedDB и т.д.
        # Профиль автоматически сохраняется при закрытии контекста
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=False
        )
        
        
        if len(context.pages) > 0:
            page = context.pages[0]
        else:
            page = context.new_page()
        
        # Переходим на сайт
        print("Открываю сайт https://skillstaff.ru/")
        page.goto("https://skillstaff.ru/")
        
        print("\n" + "="*50)
        print("Браузер открыт. Пожалуйста, выполните вход вручную.")
        print("После успешного входа нажмите Enter в этой консоли для сохранения профиля.")
        print("="*50 + "\n")
        
        # Ждем нажатия Enter от пользователя
        input("Нажмите Enter после входа...")
        
        # Получаем localStorage через JavaScript
        localStorage = page.evaluate("() => { return {...localStorage}; }")
        
        # Сохраняем localStorage
        with open("localstorage.json", "w", encoding="utf-8") as f:
            json.dump(localStorage, f, indent=2, ensure_ascii=False)
        
        print("\n✓ LocalStorage сохранен в localstorage.json")
        print(f"✓ Профиль браузера сохранен в папке: {profile_dir.absolute()}")
        print("  (включая cookies, сессии и другие данные браузера)")
        print("\nПрофиль браузера успешно сохранен!")
        
        
        context.close()



if __name__ == "__main__":
    save_browser_profile()
