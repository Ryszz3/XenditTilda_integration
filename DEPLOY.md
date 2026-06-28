# Деплой на PythonAnywhere

## Шаг 1: Загрузить проект

### Способ А — Git (рекомендую)
В консоли PythonAnywhere (вкладка Consoles → Bash):

```bash
git clone https://github.com/твой-репозиторий/TildaXendit_Integration.git
cd TildaXendit_Integration
```

### Способ Б — ZIP
1. На компе заархивируй папку проекта в .zip
2. PythonAnywhere → вкладка Files → Upload
3. В консоли:
```bash
unzip TildaXendit_Integration.zip -d TildaXendit_Integration
cd TildaXendit_Integration
```

---

## Шаг 2: Виртуальное окружение и зависимости

В Bash-консоли PythonAnywhere:

```bash
# Создать venv
python3.12 -m venv .venv

# Активировать
source .venv/bin/activate

# Установить зависимости
pip install -r requirements.txt
```

---

## Шаг 3: Создать .env для production

В Bash-консоли:

```bash
nano .env
```

Вставь (поменяй SECRET_KEY на новый):

```
DJANGO_SECRET_KEY=сгенерируй-новый-через-get_random_secret_key
DJANGO_DEBUG=False
XENDIT_API_KEY=xnd_development_Lt1lHUlR9PoUY7T4vBKrwvK29zh9kksBZ8pXBVcxaKEokRYj8qLlDGCxb9CyUxVk
XENDIT_WEBHOOK_VERIFICATION_TOKEN=jx44HcnTfobc5xZBj6ZLGn8vl5FMniIrTj4A3piXkrRTY6DQ
YOUR_DOMAIN=https://minnimonokini.pythonanywhere.com
DEFAULT_CURRENCY=IDR
ALLOWED_HOSTS=minnimonokini.pythonanywhere.com,pay.minimonokini.com
CORS_ORIGINS=https://minimonokini.com
CSRF_ORIGINS=https://minnimonokini.pythonanywhere.com
```

Нажми Ctrl+X, Y, Enter.

> Когда подключишь кастомный домен — поменяй YOUR_DOMAIN на `https://pay.minimonokini.com` и добавь в ALLOWED_HOSTS.

---

## Шаг 4: Миграции и статика

```bash
# Миграции
python manage.py migrate

# Статика
python manage.py collectstatic --noinput

# Создать суперпользователя для админки
python manage.py createsuperuser
```

---

## Шаг 5: Настроить Web App

1. PythonAnywhere → вкладка **Web** → Add a new web app
2. **Manual configuration** (не Django automatic!)
3. Python 3.12
4. Нажми на ссылку **WSGI configuration file**
5. Удали всё содержимое и вставь:

```python
import os
import sys

path = '/home/minnimonokini/TildaXendit_Integration'
if path not in sys.path:
    sys.path.insert(0, path)

from dotenv import load_dotenv
load_dotenv(os.path.join(path, '.env'))

os.environ['DJANGO_SETTINGS_MODULE'] = 'TildaXendit_Integration.settings'

from django.core.wsgi import get_wsgi_application
application = get_wsgi_application()
```

6. Сохрани (кнопка Save вверху)
7. Вернись на вкладку Web, нажми **Reload**

---

## Шаг 6: Проверить

Открой в браузере: `https://minnimonokini.pythonanywhere.com/admin/`

Должна открыться админка. Войди с логином/паролем суперпользователя.

Проверь API:
```bash
curl -X POST https://minnimonokini.pythonanywhere.com/api/checkout/xendit/ \
  -H "Content-Type: application/json" \
  -d '{"cart":[{"name":"Prod test","price":50000,"quantity":1}],"customer":{"email":"test@test.com","phone":"+628"},"delivery":{"method":"Test","address":"Test"}}'
```

---

## Шаг 7: Настроить webhook в Xendit

В Xendit Dashboard поменяй Webhook URL на:
```
https://minnimonokini.pythonanywhere.com/api/webhooks/xendit/
```

И нажми Test and Save.

---

## Шаг 8 (опционально): Привязать кастомный домен

1. PythonAnywhere → Web → добавить `pay.minimonokini.com`
2. Bluehost → cPanel → Zone Editor → добавить CNAME:
   ```
   pay  →  CNAME  →  webapp-XXXX.pythonanywhere.com
   ```
   (точный webapp-адрес будет на вкладке Web в PythonAnywhere)
3. Обновить .env:
   ```
   YOUR_DOMAIN=https://pay.minimonokini.com
   ALLOWED_HOSTS=minnimonokini.pythonanywhere.com,pay.minimonokini.com
   ```
4. Reload Web App
5. Обновить Webhook URL в Xendit на `https://pay.minimonokini.com/api/webhooks/xendit/`
6. Обновить `DJANGO_CHECKOUT_URL` в Tilda JS-блоке на `https://pay.minimonokini.com/api/checkout/xendit/`
