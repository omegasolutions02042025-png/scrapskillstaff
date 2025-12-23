import json
import asyncio
import sqlite3
import aiohttp
import re
from datetime import datetime
from pathlib import Path
from playwright.async_api import async_playwright
from dotenv import load_dotenv
import os
from llm import scrap_vacancy

load_dotenv()

# Настройки Telegram бота для уведомлений
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

# Путь к БД
DB_PATH = Path("vacancies.db")

def init_database():
    """Инициализирует базу данных SQLite"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS processed_vacancies (
            vacancy_id TEXT PRIMARY KEY,
            is_active BOOLEAN DEFAULT 1,
            processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    # Добавляем колонку is_active если её нет (для миграции существующей БД)
    try:
        cursor.execute("ALTER TABLE processed_vacancies ADD COLUMN is_active BOOLEAN DEFAULT 1")
    except sqlite3.OperationalError:
        pass  # Колонка уже существует
        
    conn.commit()
    conn.close()

def is_vacancy_processed(vacancy_id):
    """Проверяет, обработана ли вакансия"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT 1 FROM processed_vacancies WHERE vacancy_id = ?", (vacancy_id,))
    result = cursor.fetchone()
    conn.close()
    return result is not None

def mark_vacancy_processed(vacancy_id):
    """Отмечает вакансию как обработанную и активную"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR REPLACE INTO processed_vacancies (vacancy_id, is_active, processed_at) 
        VALUES (?, 1, CURRENT_TIMESTAMP)
    """, (vacancy_id,))
    conn.commit()
    conn.close()

def get_active_vacancies():
    """Возвращает список активных вакансий"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT vacancy_id FROM processed_vacancies WHERE is_active = 1")
    vacancies = [row[0] for row in cursor.fetchall()]
    conn.close()
    return vacancies

def mark_vacancy_inactive(vacancy_id):
    """Помечает вакансию как неактивную"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("UPDATE processed_vacancies SET is_active = 0 WHERE vacancy_id = ?", (vacancy_id,))
    conn.commit()
    conn.close()

async def delete_vacancy_from_api(vacancy_id):
    """Удаляет вакансию через API"""
    url = f"https://omegahire.tech/vacancy/{vacancy_id}?delete_password=Omega2025!"
    try:
        print(f"  → Удаляю вакансию {vacancy_id} из API...")
        async with aiohttp.ClientSession() as session:
            async with session.delete(url) as response:
                status_code = response.status
                print(f"  ✓ Статус удаления: {status_code}")
                return status_code == 200
    except Exception as e:
        print(f"  ⚠ Ошибка при удалении вакансии {vacancy_id}: {e}")
        return False

async def send_telegram_notification(message):
    """Отправляет уведомление в Telegram"""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print(f"⚠ Уведомление (Telegram не настроен): {message}")
        return
    
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    data = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "HTML"
    }
    
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=data) as response:
                if response.status == 200:
                    print(f"✓ Уведомление отправлено в Telegram")
                else:
                    print(f"⚠ Ошибка отправки уведомления: {response.status}")
    except Exception as e:
        print(f"⚠ Ошибка при отправке уведомления: {e}")

def format_vacancy_text(request_data):
    """Форматирует данные запроса в текст вакансии для обработки LLM"""
    data = request_data.get('data', {})
    text_parts = []
    
    # Основная информация
    basic_info = {k: v for k, v in data.items() if k not in ['main_content', 'client_info']}
    if basic_info:
        text_parts.append("=== ОСНОВНАЯ ИНФОРМАЦИЯ ===")
        for key, value in basic_info.items():
            text_parts.append(f"{key}: {value}")
    
    # Основной контент
    main_content = data.get('main_content', {})
    if main_content:
        text_parts.append("\n=== ОСНОВНОЙ КОНТЕНТ ===")
        for key, value in main_content.items():
            if isinstance(value, dict) and 'text' in value:
                text_parts.append(f"\n{key}:")
                text_parts.append(value['text'])
                if 'file' in value:
                    file_info = value['file']
                    text_parts.append(f"Файл: {file_info.get('name', '')} ({file_info.get('size', '')})")
                    text_parts.append(f"Ссылка: {file_info.get('url', '')}")
            else:
                text_parts.append(f"\n{key}:")
                text_parts.append(str(value))
    
    # Информация о клиенте
    client_info = data.get('client_info', {})
    if client_info:
        text_parts.append("\n=== ИНФОРМАЦИЯ О КЛИЕНТЕ ===")
        for key, value in client_info.items():
            text_parts.append(f"{key}: {value}")
    
    return "\n".join(text_parts)

def strip_md_link(text):
    """Удаляет markdown ссылки из текста"""
    text = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', text)
    return text

async def process_and_send_vacancy(request_data):
    """Обрабатывает вакансию через LLM и отправляет на API"""
    try:
        # Формируем текст вакансии
        vacancy_text = format_vacancy_text(request_data)
        
        if not vacancy_text:
            print("  ⚠ Не удалось сформировать текст вакансии")
            return False
        
        # Вызываем LLM для обработки
        print("  → Обрабатываю через LLM...")
        vacancy_scraping_json = await scrap_vacancy(vacancy_text)
        
        if not vacancy_scraping_json:
            print("  ⚠ LLM не вернул данные")
            return False
        
        # Парсим JSON ответ
        vacancy_scraping = json.loads(vacancy_scraping_json)
        
        # Извлекаем данные
        vac_id = request_data.get('request_id', '')
        title = vacancy_scraping.get('title', '')
        work_format = vacancy_scraping.get('work_format', 'unspecified')
        employment_type = vacancy_scraping.get('employment_type', 'unspecified')
        english_level = vacancy_scraping.get('english_level', 'unspecified')
        grade = vacancy_scraping.get('grade', 'unspecified')
        company_type = vacancy_scraping.get('company_type', 'unspecified')
        specialization = vacancy_scraping.get('specializations', [])
        skills = vacancy_scraping.get('skills', [])
        domains = vacancy_scraping.get('domains', [])
        location = vacancy_scraping.get('location', [])
        manager_username = vacancy_scraping.get('manager_username', 'unspecified')
        customer = vacancy_scraping.get('customer', 'SkillStaff')
        categories = vacancy_scraping.get('categories', [])
        subcategories = vacancy_scraping.get('subcategories', [])
        salary = vacancy_scraping.get('salary', 'Не указана')
        
        # Преобразуем массивы в строки
        specialization_str = ', '.join(specialization) if specialization else None
        skills_str = ', '.join(skills) if skills else None
        domains_str = ', '.join(domains) if domains else None
        location_str = ', '.join(location) if location else None
        categories_str = ', '.join(categories) if categories else None
        subcategories_str = ', '.join(subcategories) if subcategories else None
        
        # Формируем данные для отправки
        data = [{
            'vacancy_id': vac_id,
            'title': title if title else f"Запрос {vac_id}",
            'vacancy_text': strip_md_link(vacancy_text),
            'vacancy_scrap': vacancy_scraping,
            'work_format': work_format,
            'employment_type': employment_type,
            'english_level': english_level,
            'grade': grade,
            'company_type': company_type,
            'specializations': specialization_str,
            'skills': skills_str,
            'domains': domains_str,
            'location': location_str,
            'manager_username': manager_username,
            'customer': customer,
            'categories': categories_str,
            'subcategories': subcategories_str,
            'created_at': datetime.now().isoformat(),
            'salary': salary
        }]
        
        # Отправляем на API
        print("  → Отправляю на API...")
        async with aiohttp.ClientSession() as session:
            async with session.post('https://omegahire.tech/vacancy_create', json=data) as response:
                status_code = response.status
                print(f"  ✓ Статус отправки: {status_code}")
                
                if status_code == 200:
                    return True
                else:
                    text = await response.text()
                    print(f"  ⚠ Ошибка отправки: {status_code} - {text}")
                    return False
            
    except json.JSONDecodeError as e:
        print(f"  ⚠ Ошибка парсинга JSON от LLM: {e}")
        return False
    except Exception as e:
        print(f"  ⚠ Ошибка при обработке вакансии: {e}")
        import traceback
        traceback.print_exc()
        return False

async def get_actual_requests_links(page):
    """Находит все ссылки /actual-requests/ на странице"""
    await page.wait_for_load_state("networkidle")
    
    links = await page.evaluate("""
        () => {
            const allLinks = Array.from(document.querySelectorAll('a[href*="/actual-requests/"]'));
            const uniqueLinks = new Set();
            
            allLinks.forEach(link => {
                const href = link.getAttribute('href');
                if (href && href.includes('/actual-requests/')) {
                    const fullUrl = link.href;
                    const relativePath = new URL(fullUrl).pathname;
                    uniqueLinks.add(relativePath);
                }
            });
            
            return Array.from(uniqueLinks).sort();
        }
    """)
    
    return links

async def check_login_required(page):
    """Проверяет, требуется ли вход (наличие элемента логина)"""
    try:
        login_element = page.locator('div.login_7pNB6')
        count = await login_element.count()
        return count > 0
    except Exception:
        return False

async def parse_request_page(page, url):
    """Парсит данные со страницы запроса"""
    request_id = url.strip('/').split('/')[-1] if url.strip('/') else None
    
    try:
        full_url = f"https://skillstaff.ru{url}"
        await page.goto(full_url, wait_until="networkidle", timeout=30000)
        await page.wait_for_timeout(2000)
        
        all_data = {}
        basic_info = {}
        main_content = {}
        client_info = {}
        
        # Парсим данные из body_VzWNJ (основная информация)
        body_div = page.locator('div.body_VzWNJ')
        if await body_div.count() > 0:
            field_elements = body_div.locator('div.root_aside_MU-r4.field_mKcHH')
            count = await field_elements.count()
            
            for i in range(count):
                field = field_elements.nth(i)
                name_element = field.locator('div.colName_V1wiE')
                
                if await name_element.count() > 0:
                    field_name = await name_element.inner_text()
                    field_name = field_name.strip()
                    
                    value_spans = field.locator('span.colValueText_a7Tj8')
                    if await value_spans.count() > 0:
                        field_value = await value_spans.first.inner_text()
                        field_value = field_value.strip()
                        
                        tooltip = value_spans.first.locator('div.tooltip_ta6AO')
                        if await tooltip.count() > 0:
                            tooltip_text = await tooltip.inner_text()
                            tooltip_text = tooltip_text.strip()
                            if tooltip_text:
                                field_value += f" ({tooltip_text})"
                    else:
                        value_div = field.locator('div.colValue_xXtW4')
                        if await value_div.count() > 0:
                            field_value = await value_div.inner_text()
                            field_value = field_value.strip()
                        else:
                            field_value = ""
                    
                    if field_name and field_value:
                        basic_info[field_name] = field_value
        
        # Парсим данные из main_qG8P2 (основной контент)
        main_div = page.locator('div.main_qG8P2')
        if await main_div.count() > 0:
            blocks = main_div.locator('div.block_U-OQg')
            blocks_count = await blocks.count()
            
            for i in range(blocks_count):
                block = blocks.nth(i)
                title_element = block.locator('h3.title_cFnnt')
                content_element = block.locator('div.blockContent_sGh1D')
                
                if await title_element.count() > 0 and await content_element.count() > 0:
                    title = await title_element.inner_text()
                    title = title.strip()
                    content = await content_element.inner_text()
                    content = content.strip()
                    
                    if 'Тестовое задание' in title or 'Скрининг' in title:
                        file_link = content_element.locator('a[href]')
                        if await file_link.count() > 0:
                            file_url = await file_link.get_attribute('href')
                            file_name_elem = file_link.locator('span.fileName_hzK1b')
                            file_size_elem = file_link.locator('span.link-file__size_SYaba')
                            
                            file_name = await file_name_elem.inner_text() if await file_name_elem.count() > 0 else ""
                            file_name = file_name.strip()
                            file_size = await file_size_elem.inner_text() if await file_size_elem.count() > 0 else ""
                            file_size = file_size.strip()
                            
                            if file_url:
                                main_content[title] = {
                                    "text": content,
                                    "file": {
                                        "url": file_url,
                                        "name": file_name,
                                        "size": file_size
                                    }
                                }
                            else:
                                main_content[title] = content
                        else:
                            main_content[title] = content
                    else:
                        main_content[title] = content
            
            conditions_block = main_div.locator('div.blockConditions_GU2Ol')
            if await conditions_block.count() > 0:
                title_element = conditions_block.locator('h3.title_cFnnt')
                content_element = conditions_block.locator('div.blockContent_sGh1D')
                
                if await title_element.count() > 0 and await content_element.count() > 0:
                    title = await title_element.inner_text()
                    title = title.strip()
                    content = await content_element.inner_text()
                    content = content.strip()
                    main_content[title] = content
        
        # Парсим данные из cardContent_uZoGw (информация о клиенте)
        card_content = page.locator('div.cardContent_uZoGw')
        if await card_content.count() > 0:
            warning_element = card_content.locator('div.warning_4zwE0')
            if await warning_element.count() > 0:
                payment_terms = await warning_element.inner_text()
                client_info['payment_terms'] = payment_terms.strip()
            
            info_rows = card_content.locator('div.rowInfo_s9pWJ')
            rows_count = await info_rows.count()
            
            for i in range(rows_count):
                row = info_rows.nth(i)
                title_element = row.locator('div[class*="title_"]')
                info_element = row.locator('div.info_jBEM9')
                
                if await title_element.count() > 0 and await info_element.count() > 0:
                    title = await title_element.inner_text()
                    title = title.strip()
                    info = await info_element.inner_text()
                    info = info.strip()
                    client_info[title] = info
        
        all_data.update(basic_info)
        if main_content:
            all_data['main_content'] = main_content
        if client_info:
            all_data['client_info'] = client_info
        
        if all_data:
            return {
                "request_id": request_id,
                "url": url,
                "data": all_data
            }
        else:
            return {
                "request_id": request_id,
                "url": url,
                "data": {},
                "error": "Не удалось найти данные на странице"
            }
            
    except Exception as e:
        return {
            "request_id": request_id,
            "url": url,
            "data": {},
            "error": str(e)
        }

async def parse_actual_requests():
    """Парсит страницу и находит все ссылки на актуальные запросы"""
    profile_dir = Path("browser_profile")
    
    if not profile_dir.exists():
        print(f"❌ Ошибка: Профиль браузера не найден в папке {profile_dir.absolute()}")
        print("   Сначала запустите login.py для создания профиля.")
        return False
    
    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=False
        )
        
        try:
            if len(context.pages) > 0:
                page = context.pages[0]
            else:
                page = await context.new_page()
            
            # Переходим на страницу с актуальными запросами
            print("Открываю страницу с актуальными запросами...")
            await page.goto("https://skillstaff.ru/actual-requests", wait_until="networkidle")
            await page.wait_for_timeout(2000)
            
            # Проверяем, требуется ли вход
            if await check_login_required(page):
                print("❌ Обнаружен элемент входа - сессия истекла!")
                await context.close()
                await send_telegram_notification(
                    "⚠️ <b>ВНИМАНИЕ!</b>\n\n"
                    "Логин на SkillStaff слетел. Требуется повторный вход.\n"
                    "Запустите login.py для восстановления сессии."
                )
                return False
            
            # Проверяем авторизацию
            auth_token = await page.evaluate("() => localStorage.getItem('auth._token.local')")
            if not auth_token:
                print("⚠ Внимание: Токен авторизации не найден.")
                print("   Возможно, требуется повторный вход.")
            
            # Собираем ссылки со всех страниц (пагинация)
            print("\nНачинаю сбор ссылок со всех страниц...")
            all_links = set()
            
            for page_num in range(1, 101):
                print(f"\nСтраница {page_num}...")
                
                if page_num == 1:
                    page_url = "https://skillstaff.ru/actual-requests"
                else:
                    page_url = f"https://skillstaff.ru/actual-requests?page={page_num}"
                
                await page.goto(page_url, wait_until="networkidle", timeout=30000)
                await page.wait_for_timeout(2000)
                
                # Проверяем наличие элемента "Запросов не найдено"
                empty_list = page.locator('div.empty-list_r5qXI')
                if await empty_list.count() > 0:
                    print(f"  ⚠ На странице {page_num} найдено сообщение 'Запросов не найдено'")
                    print("  Прекращаю сбор ссылок и приступаю к обработке...")
                    break
                
                # Собираем ссылки с текущей страницы
                page_links = await get_actual_requests_links(page)
                
                if not page_links:
                    print(f"  ⚠ На странице {page_num} ссылки не найдены")
                    break
                
                filtered_links = [link for link in page_links if link != "/actual-requests/" and link.count('/') >= 3]
                
                if not filtered_links:
                    print(f"  ⚠ На странице {page_num} нет ссылок на конкретные запросы")
                    break
                
                new_links = set(filtered_links) - all_links
                all_links.update(filtered_links)
                
                print(f"  ✓ Найдено ссылок на странице: {len(filtered_links)} (новых: {len(new_links)})")
                
                if len(new_links) == 0:
                    print(f"  ⚠ Новых ссылок не найдено, возможно, достигнут конец списка")
                    break
            
            links = sorted(list(all_links))
            
            # Получаем список ID текущих вакансий с сайта
            current_vacancy_ids = set()
            for link in links:
                req_id = link.strip('/').split('/')[-1] if link.strip('/') else None
                if req_id:
                    current_vacancy_ids.add(req_id)
            
            # Проверяем активные вакансии в БД, которых нет на сайте
            active_db_vacancies = get_active_vacancies()
            vacancies_to_delete = [vid for vid in active_db_vacancies if vid not in current_vacancy_ids]
            
            if vacancies_to_delete:
                print(f"\n⚠ Найдено {len(vacancies_to_delete)} вакансий для удаления (отсутствуют на сайте)")
                deleted_count = 0
                
                for vid in vacancies_to_delete:
                    if await delete_vacancy_from_api(vid):
                        mark_vacancy_inactive(vid)
                        deleted_count += 1
                        print(f"  ✓ Вакансия {vid} помечена как неактивная в БД")
                
                print(f"✓ Удалено вакансий: {deleted_count}")
            
            if not links:
                print("\n⚠ Не найдено ссылок на конкретные запросы.")
                await context.close()
                return True
            
            print(f"\n✓ Всего собрано уникальных ссылок: {len(links)}")
            
            # Парсим данные с каждой страницы и обрабатываем через LLM
            successful_sends = 0
            
            for i, link in enumerate(links, 1):
                print(f"\n[{i}/{len(links)}] Обрабатываю: {link}")
                
                # Извлекаем ID из ссылки
                request_id = link.strip('/').split('/')[-1] if link.strip('/') else None
                
                # Проверяем, обработана ли уже эта вакансия
                if request_id and is_vacancy_processed(request_id):
                    # Если вакансия уже есть в БД, убеждаемся что она активна
                    mark_vacancy_processed(request_id)
                    print(f"  ⚠ Вакансия {request_id} уже обработана, пропускаю...")
                    continue
                
                request_data = await parse_request_page(page, link)
                
                if request_data:
                    if "error" in request_data:
                        print(f"  ⚠ Ошибка: {request_data['error']}")
                    else:
                        data = request_data.get('data', {})
                        basic_count = len([k for k in data.keys() if k not in ['main_content', 'client_info']])
                        main_count = len(data.get('main_content', {}))
                        client_count = len(data.get('client_info', {}))
                        print(f"  ✓ Данные извлечены:")
                        print(f"     - Основная информация: {basic_count} полей")
                        print(f"     - Основной контент: {main_count} секций")
                        print(f"     - Информация о клиенте: {client_count} полей")
                        
                        # Обрабатываем через LLM и отправляем на API
                        success = await process_and_send_vacancy(request_data)
                        if success:
                            successful_sends += 1
                            # Отмечаем вакансию как обработанную и активную
                            if request_id:
                                mark_vacancy_processed(request_id)
                                print(f"  ✓ Вакансия {request_id} отмечена как обработанная")
                else:
                    print(f"  ❌ Не удалось получить данные")
            
            print(f"\n✓ Обработано запросов: {len(links)}")
            print(f"✓ Успешно отправлено на API: {successful_sends}")
            
            await context.close()
            return True
            
        except Exception as e:
            print(f"❌ Ошибка при парсинге: {e}")
            import traceback
            traceback.print_exc()
            await context.close()
            return False

async def main():
    """Главная функция с циклом парсинга каждый час"""
    # Инициализируем БД
    init_database()
    print("✓ База данных инициализирована")
    
    while True:
        try:
            print(f"\n{'='*60}")
            print(f"Начало парсинга: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            print(f"{'='*60}\n")
            
            success = await parse_actual_requests()
            
            if not success:
                print("\n⚠ Парсинг завершился с ошибкой или требуется вход")
                break
            
            print(f"\n✓ Парсинг завершен: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            print("Ожидание 1 час до следующего парсинга...\n")
            
            # Ждем 1 час (3600 секунд)
            await asyncio.sleep(3600)
            
        except KeyboardInterrupt:
            print("\n\n⚠ Получен сигнал прерывания. Завершение работы...")
            break
        except Exception as e:
            print(f"\n❌ Критическая ошибка: {e}")
            import traceback
            traceback.print_exc()
            print("Повтор через 1 час...")
            await asyncio.sleep(3600)

if __name__ == "__main__":
    asyncio.run(main())
