# План разработки: Tilda + PayPal + Xendit Integration

Сайт: [minimonokini.com](https://minimonokini.com)
Задача: сохранить существующую оплату через PayPal (внутри Tilda) и добавить оплату через Xendit (индонезийские банки, QRIS, e-wallets) через Django.

---

## Общая картина: что мы строим

Сейчас на сайте minimonokini.com используется встроенная корзина Tilda с оплатой через
PayPal. Пользователь наполняет корзину, заполняет адрес доставки, жмёт «PLACE AN ORDER» —
Tilda создаёт заказ и отправляет пользователя в PayPal.

Мы добавляем альтернативу: оплату через Xendit. Для этого на той же странице корзины
появится переключатель способа оплаты. Если выбран Xendit — данные уходят на наш
Django-сервер, который создаёт инвойс в Xendit и перенаправляет пользователя на
платёжную страницу Xendit. После оплаты Xendit стучится webhook-ом на наш сервер,
мы обновляем статус заказа.

PayPal при этом продолжает работать как раньше — Tilda обрабатывает его сама,
наш Django-сервер в PayPal-заказах вообще не участвует.

```
Пользователь на странице корзины Tilda
│
├── Выбрал PayPal
│   └── Tilda сама создаёт заказ и ведёт в PayPal (без изменений)
│
└── Выбрал Xendit
    └── Наш JS на странице:
        1. Читает корзину (через tcart) и поля формы
        2. Отправляет POST на наш Django: /api/checkout/xendit/
        3. Django создаёт Order в БД, дёргает Xendit API, получает invoice_url
        4. JS редиректит пользователя на invoice_url (страница оплаты Xendit)
        5. Пользователь платит на Xendit
        6. Xendit шлёт webhook на /api/webhooks/xendit/
        7. Django обновляет статус заказа на "paid"
```

---

## Этап 1: Подготовка Django-проекта

### Что делаем

Устанавливаем недостающие библиотеки и настраиваем переменные окружения.

### 1.1. Создаём `requirements.txt`

Этот файл нужен, чтобы зафиксировать зависимости проекта. Когда ты или другой
разработчик скачает проект, команда `pip install -r requirements.txt` установит
все нужные библиотеки разом.

В корне проекта (рядом с `manage.py`) создай файл `requirements.txt`:

```
django>=6.0,<7.0
djangorestframework>=3.15,<4.0
python-dotenv>=1.0,<2.0
requests>=2.32,<3.0
django-cors-headers>=4.0,<5.0
```

Зачем каждая библиотека:
- **django** — сам фреймворк
- **djangorestframework** (DRF) — для создания API (принимать запросы от Tilda и от Xendit)
- **python-dotenv** — читать `.env` файл с настройками (чтобы не хранить ключи в коде)
- **requests** — слать HTTP-запросы в Xendit API (создание инвойса)
- **django-cors-headers** — разрешить Tilda отправлять запросы на наш сервер (браузеры блокируют кросс-доменные запросы без настройки CORS)

Установка:
```bash
pip install -r requirements.txt
```

### 1.2. Создаём `.env.example` и `.env`

В корне проекта создай **`.env.example`** — образец настроек без реальных ключей
(его можно коммитить в git). И **`.env`** — реальный файл с твоими ключами
(он в `.gitignore` и НИКОГДА не коммитится).

**`.env.example`:**
```
DJANGO_SECRET_KEY=сгенерируй-новый-ключ
DJANGO_DEBUG=True
XENDIT_API_KEY=xnd_development_...
XENDIT_WEBHOOK_VERIFICATION_TOKEN=...
YOUR_DOMAIN=http://localhost:8000
```

**`.env`** — скопируй содержимое `.env.example` и замени значения на реальные.

Где взять значения:
- `DJANGO_SECRET_KEY` — сгенерируй новый. Из терминала Python: `python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"`
- `XENDIT_API_KEY` — Xendit Dashboard → Settings → API Keys. Для разработки используй ключ, который начинается с `xnd_development_`. Для продакшена позже переключишь на `xnd_production_`.
- `XENDIT_WEBHOOK_VERIFICATION_TOKEN` — Xendit Dashboard → Settings → Webhooks. Ты сам придумываешь этот токен (любая строка), вписываешь туда и сюда. Xendit будет присылать его в заголовке каждого webhook-запроса — так мы проверяем, что запрос реально от Xendit.
- `YOUR_DOMAIN` — твой домен. На локалхосте `http://localhost:8000`, на проде `https://твой-домен.com`.

> **Почему success_url и failure_url не в .env?** Они не секретные, а технические.
> Мы будем генерировать их динамически на основе домена текущего запроса.
> Подробнее — в этапе 4.

### 1.3. Настраиваем `settings.py`

В файле `TildaXendit_Integration/settings.py` нужно сделать три вещи.

**А) В самое начало файла добавить загрузку .env:**

```python
import os
from dotenv import load_dotenv

load_dotenv()  # читает файл .env и загружает переменные в os.environ
```

Это нужно ДО объявления переменных. После этого любую переменную из .env можно
читать через `os.getenv('ИМЯ_ПЕРЕМЕННОЙ')`.

**Б) Заменить захардкоженные значения на чтение из .env:**

```python
SECRET_KEY = os.getenv('DJANGO_SECRET_KEY')
DEBUG = os.getenv('DJANGO_DEBUG', 'False').lower() == 'true'
ALLOWED_HOSTS = ['localhost', '127.0.0.1', '.ngrok.io', '.ngrok-free.app']
# Позже добавишь сюда свой реальный домен
```

`.ngrok.io` и `.ngrok-free.app` нужны для тестирования webhook-ов (этап 7).
Точка в начале означает "любой поддомен".

**В) Добавить DRF и corsheaders в INSTALLED_APPS:**

```python
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # Наши приложения:
    'rest_framework',     # Django REST Framework
    'corsheaders',        # CORS-заголовки
    'payments',           # наше приложение (создадим в шаге 1.4)
]
```

**Г) Добавить CORS-мидлварь в MIDDLEWARE и настройки CORS:**

```python
MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',  # должно быть ПЕРЕД CommonMiddleware
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

# CORS: разрешаем запросы с нашего сайта на Tilda и ngrok
CORS_ALLOWED_ORIGINS = [
    'https://minimonokini.com',
    'http://localhost:8000',
]
```

Зачем: когда JavaScript на странице `minimonokini.com` отправляет POST-запрос на
`твой-сервер.com/api/checkout/xendit/`, браузер считает это кросс-доменным запросом
и блокирует его. `django-cors-headers` добавляет заголовок `Access-Control-Allow-Origin`,
который разрешает браузеру выполнить запрос.

**Д) Добавить наши переменные в конец settings.py:**

```python
# Xendit settings (читаются один раз при старте сервера)
XENDIT_API_KEY = os.getenv('XENDIT_API_KEY')
XENDIT_WEBHOOK_VERIFICATION_TOKEN = os.getenv('XENDIT_WEBHOOK_VERIFICATION_TOKEN')

# Базовый URL нашего сервера (для формирования success/failure URL)
YOUR_DOMAIN = os.getenv('YOUR_DOMAIN', 'http://localhost:8000').rstrip('/')
```

### 1.4. Создаём Django-приложение `payments`

В терминале, в папке с `manage.py`:
```bash
python manage.py startapp payments
```

Это создаст папку `payments/` с файлами `__init__.py`, `admin.py`, `apps.py`,
`models.py`, `tests.py`, `views.py`.

### 1.5. Подключаем `payments/urls.py` в главный `urls.py`

В `TildaXendit_Integration/urls.py`:
```python
from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('payments.urls')),
]
```

Всё, что мы напишем в `payments/urls.py`, будет доступно по корню сайта:
- `/api/checkout/xendit/` — создание Xendit-инвойса
- `/api/webhooks/xendit/` — приём webhook от Xendit
- `/payment/success/` — страница успешной оплаты
- `/payment/failed/` — страница неуспешной оплаты

### 1.6. Проверка

```bash
python manage.py runserver
```

Открой http://localhost:8000/admin/ — должна открыться страница логина в админку.
Если ошибок нет — этап готов.

---

## Этап 2: Модели (таблицы в базе данных)

### Что делаем

Создаём две таблицы в БД через Django ORM. Модель = класс Python, который Django
превращает в SQL-таблицу.

### 2.1. Модель `Order` — заказ

Заменяем содержимое `payments/models.py`:

```python
import uuid
from django.conf import settings
from django.db import models


class Order(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Ожидает оплаты'
        PAID = 'paid', 'Оплачен'
        EXPIRED = 'expired', 'Просрочен'
        FAILED = 'failed', 'Ошибка'

    # Идентификаторы
    external_id = models.CharField(
        max_length=100, unique=True, db_index=True,
        help_text='Наш ID, передаётся в Xendit как external_id. Нужен чтобы '
                  'найти заказ когда придёт webhook.'
    )
    xendit_invoice_id = models.CharField(
        max_length=100, blank=True,
        help_text='ID инвойса в Xendit. Приходит в ответе на создание инвойса.'
    )
    xendit_invoice_url = models.URLField(
        blank=True,
        help_text='Ссылка на страницу оплаты. Пользователь редиректится сюда.'
    )
    xendit_payment_method = models.CharField(
        max_length=50, blank=True,
        help_text='Чем заплатил: BCA, BNI, QRIS, GOPAY и т.д. Приходит в webhook.'
    )

    # Статус
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True
    )

    # Деньги
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default='USD')

    # Клиент
    payer_email = models.EmailField()
    payer_name = models.CharField(max_length=255)
    payer_phone = models.CharField(max_length=50)

    # Доставка
    delivery_method = models.CharField(max_length=100)
    delivery_address = models.TextField()

    # Корзина
    cart_snapshot = models.JSONField(
        help_text='Копия корзины на момент заказа: [{name, sku, price, qty}, ...]'
    )

    # Связь с пользователем (закладка под будущую CRM)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        help_text='Пока все заказы гостевые (user=None). '
                  'Позже — привязка к зарегистрированному пользователю.'
    )

    # Даты (автоматически)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'Order {self.external_id} — {self.status}'

    def generate_external_id(self):
        """Генерирует уникальный ID для заказа."""
        return f'order-{uuid.uuid4().hex[:12]}'

    def save(self, *args, **kwargs):
        """Автоматически генерирует external_id при создании."""
        if not self.external_id:
            self.external_id = self.generate_external_id()
        super().save(*args, **kwargs)
```

**Пояснения к ключевым моментам:**

- `external_id` — наш внутренний ID заказа. Мы передаём его в Xendit при создании
  инвойса. Когда Xendit присылает webhook, он указывает `external_id` — мы по нему
  находим заказ в БД и обновляем статус.

- `xendit_invoice_id` и `xendit_invoice_url` — заполняются ПОСЛЕ создания инвойса.
  `blank=True` потому что на момент создания Order мы ещё не дёрнули Xendit API.

- `cart_snapshot` (JSONField) — хранит копию корзины в виде словаря/списка.
  JSONField удобен тем, что можно хранить произвольную структуру без создания
  дополнительных таблиц. Пример данных: `[{"name": "Mini Dress", "sku": "MD001", "price": 75.00, "qty": 2}]`.

- `Status` (TextChoices) — гарантирует, что в поле `status` могут быть только
  значения из заданного списка. Это лучше, чем обычные строки — Django будет
  валидировать при сохранении.

- `save()` — переопределён, чтобы автоматически генерировать `external_id`
  при первом сохранении. Не нужно помнить об этом в коде вьюх.

### 2.2. Модель `WebhookLog` — журнал входящих webhook-ов

Добавляем в тот же `payments/models.py`, ниже класса Order:

```python
class WebhookLog(models.Model):
    source = models.CharField(max_length=20)
    event_type = models.CharField(max_length=50)
    payload = models.JSONField(
        help_text='Полное тело запроса — для отладки если что-то пошло не так'
    )
    processed = models.BooleanField(default=False)
    error_message = models.TextField(blank=True)
    received_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.source} / {self.event_type} / {self.received_at}'
```

Зачем эта модель: когда Xendit присылает webhook, мы сохраняем сырой JSON.
Если что-то пойдёт не так (например, не нашёлся заказ по external_id) —
мы можем открыть админку Django и посмотреть, что именно прислал Xendit.

### 2.3. Создаём миграции и применяем их

```bash
python manage.py makemigrations payments
python manage.py migrate
```

Что происходит:
1. `makemigrations` — Django сравнивает модели с текущим состоянием БД и генерирует SQL-файл миграции (в `payments/migrations/0001_initial.py`)
2. `migrate` — применяет миграцию (создаёт таблицы `payments_order`, `payments_webhooklog` и служебные таблицы Django)

### 2.4. Проверка

```bash
python manage.py runserver
```

Зайди в http://localhost:8000/admin/ — слева должно появиться приложение "Payments"
с моделями Order и WebhookLog. Открой Order, попробуй создать тестовый заказ —
external_id должен сгенерироваться автоматически при сохранении.

---

## Этап 3: XenditService — работа с Xendit API

### Что делаем

Создаём отдельный класс, который общается с Xendit API. Он не знает про HTTP-запросы,
сериализаторы и прочее — только чистая логика: создать инвойс, проверить webhook.

### 3.1. Структура файлов

Создай папку и файлы:
```
payments/
└── services/
    ├── __init__.py      # пустой файл
    └── xendit.py        # код ниже
```

`__init__.py` может быть пустым — он нужен чтобы Python считал папку `services/`
пакетом (можно было делать `from payments.services.xendit import XenditService`).

### 3.2. Код `payments/services/xendit.py`

```python
import base64
import logging

import requests
from django.conf import settings
from django.urls import reverse

logger = logging.getLogger(__name__)


class XenditError(Exception):
    """Ошибка при обращении к Xendit API."""
    pass


class XenditService:
    """Сервис для работы с Xendit Invoice API.

    Документация Xendit: https://developers.xendit.co/api-reference/#invoices
    """

    BASE_URL = 'https://api.xendit.co'
    TIMEOUT = 15  # секунд на запрос

    @classmethod
    def _headers(cls):
        """HTTP-заголовки для Basic Auth с API-ключом."""
        api_key = settings.XENDIT_API_KEY
        encoded = base64.b64encode(f'{api_key}:'.encode()).decode()
        return {
            'Authorization': f'Basic {encoded}',
            'Content-Type': 'application/json',
        }

    @classmethod
    def create_invoice(cls, order):
        """
        Создаёт инвойс в Xendit для переданного заказа.

        Возвращает словарь:
        {
            'id': 'xendit_invoice_id',       # сохраняем в order.xendit_invoice_id
            'invoice_url': 'https://...',    # сохраняем в order.xendit_invoice_url
        }
        """
        # Строим success/failure URL динамически.
        # Когда пользователь заплатит, Xendit вернёт его на наш сайт.
        domain = settings.YOUR_DOMAIN
        success_url = f'{domain}/payment/success/?order={order.external_id}'
        failure_url = f'{domain}/payment/failed/?order={order.external_id}'

        # items: список товаров для Xendit
        items = []
        for item in order.cart_snapshot:
            items.append({
                'name': item.get('name', ''),
                'price': float(item.get('price', 0)),
                'quantity': item.get('quantity', 1),
            })

        body = {
            'external_id': order.external_id,
            'amount': float(order.amount),
            'currency': order.currency,
            'payer_email': order.payer_email,
            'description': f'Minimonokini order {order.external_id}',
            'success_redirect_url': success_url,
            'failure_redirect_url': failure_url,
            'items': items,
            'customer': {
                'given_names': order.payer_name,
                'email': order.payer_email,
                'mobile_number': order.payer_phone,
            },
        }

        try:
            resp = requests.post(
                f'{cls.BASE_URL}/v2/invoices',
                json=body,
                headers=cls._headers(),
                timeout=cls.TIMEOUT,
            )
            resp.raise_for_status()  # бросает исключение если статус не 2xx
            data = resp.json()
        except requests.exceptions.Timeout:
            logger.error(f'Xendit create_invoice timeout for {order.external_id}')
            raise XenditError('Xendit API не отвечает. Попробуйте позже.')
        except requests.exceptions.RequestException as e:
            logger.error(f'Xendit create_invoice error: {e}')
            raise XenditError(f'Ошибка Xendit API: {e}')

        # Сохраняем полученные от Xendit данные в заказ
        order.xendit_invoice_id = data['id']
        order.xendit_invoice_url = data['invoice_url']
        order.save(update_fields=['xendit_invoice_id', 'xendit_invoice_url'])

        return {
            'id': data['id'],
            'invoice_url': data['invoice_url'],
        }

    @classmethod
    def verify_webhook(cls, request):
        """
        Проверяет, что webhook-запрос действительно пришёл от Xendit.

        Аргументы:
            request — Django HttpRequest

        Возвращает True если верификация пройдена.
        """
        callback_token = request.headers.get('x-callback-token', '')
        expected = settings.XENDIT_WEBHOOK_VERIFICATION_TOKEN
        return callback_token == expected

    @classmethod
    def handle_webhook(cls, request):
        """
        Обрабатывает входящий webhook от Xendit.

        1. Верифицирует запрос
        2. Ищет заказ по external_id
        3. Обновляет статус заказа

        Возвращает кортеж:
            (order, webhook_log, error_message)
        где error_message=None если всё прошло успешно.
        """
        from payments.models import Order, WebhookLog

        # 1. Верификация
        if not cls.verify_webhook(request):
            return None, None, 'Invalid callback token'

        payload = request.data  # DRF уже распарсил JSON

        # 2. Сохраняем лог
        webhook_log = WebhookLog.objects.create(
            source='xendit',
            event_type=payload.get('event', 'unknown'),
            payload=payload,
            processed=False,
        )

        # 3. Ищем заказ
        external_id = payload.get('external_id')
        if not external_id:
            webhook_log.error_message = 'No external_id in payload'
            webhook_log.save(update_fields=['error_message'])
            return None, webhook_log, 'No external_id in payload'

        try:
            order = Order.objects.get(external_id=external_id)
        except Order.DoesNotExist:
            webhook_log.error_message = f'Order {external_id} not found'
            webhook_log.save(update_fields=['error_message'])
            return None, webhook_log, f'Order {external_id} not found'

        # 4. Обновляем статус
        event = payload.get('event')

        if event == 'invoice.paid':
            order.status = Order.Status.PAID
            order.xendit_payment_method = payload.get('payment_method', '')
            order.save(update_fields=['status', 'xendit_payment_method'])
        elif event == 'invoice.expired':
            order.status = Order.Status.EXPIRED
            order.save(update_fields=['status'])
        else:
            # Другие события (invoice.sent, invoice.voided и т.д.) — просто логируем
            pass

        webhook_log.processed = True
        webhook_log.save(update_fields=['processed'])

        return order, webhook_log, None
```

**Пояснения:**

- `base64` — Xendit использует HTTP Basic Auth. Логин = API-ключ, пароль = пустая строка.
  Мы кодируем `api_key:` в base64.

- `requests.post(... timeout=...)` — всегда указывай таймаут! Без него сервер может
  зависнуть навсегда, если Xendit API не отвечает.

- `resp.raise_for_status()` — удобный метод библиотеки requests. Если Xendit вернёт
  ошибку (400, 401, 500 и т.д.), он бросит исключение. Мы ловим его и оборачиваем
  в наше исключение `XenditError`.

- `float(order.amount)` — Decimal нельзя передать в json напрямую, преобразуем во float.

- `success_url` и `failure_url` формируются динамически из `settings.YOUR_DOMAIN` +
  `order.external_id`. Так Xendit знает, куда вернуть пользователя после оплаты.
  `external_id` в query-параметре нужен чтобы страница `/payment/success/` знала,
  какой именно заказ показывать.

- `handle_webhook` делает ВСЁ в одном методе. Это паттерн "толстый сервис" —
  логика собрана в одном месте, вьюха остаётся тонкой (только вызывает метод).

### 3.3. Проверка

Напиши временный скрипт для проверки (потом удалишь). В корне проекта создай
`test_xendit.py`:

```python
import os, django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'TildaXendit_Integration.settings')
django.setup()

from payments.services.xendit import XenditService

# Просто проверяем что заголовки формируются
print(XenditService._headers())
# Вывод должен быть типа: {'Authorization': 'Basic eG5kX2RldmVsb3BtZW50Xy4uLjo=', 'Content-Type': 'application/json'}
```

Запусти: `python test_xendit.py`

Если ошибок нет и вывелся словарь с заголовками — сервис работает.
После проверки удали `test_xendit.py`.

---

## Этап 4: API endpoints (вьюхи и сериализаторы)

### Что делаем

Создаём три HTTP-эндпоинта которые будут принимать запросы:
1. Создание инвойса (от JS на Tilda)
2. Приём webhook (от Xendit)
3. Страницы успеха/неудачи (от Xendit, куда он редиректит пользователя)

### 4.1. Сериализатор `payments/serializers.py`

Создай файл `payments/serializers.py`:

```python
from rest_framework import serializers


class CheckoutSerializer(serializers.Serializer):
    """Валидирует данные, пришедшие из JS на Tilda."""

    # Данные корзины
    cart = serializers.ListField(
        child=serializers.DictField(),  # каждый элемент — словарь
        min_length=1,
        error_messages={
            'min_length': 'Корзина не может быть пустой.',
        }
    )

    # Данные клиента
    customer = serializers.DictField()

    # Данные доставки
    delivery = serializers.DictField()

    def validate_customer(self, value):
        """Проверяем что у клиента есть хотя бы email или телефон."""
        if not value.get('email') and not value.get('phone'):
            raise serializers.ValidationError(
                'Нужен email или телефон для связи.'
            )
        return value

    def validate_cart(self, value):
        """Проверяем структуру каждого товара в корзине."""
        for item in value:
            if not item.get('name') or 'price' not in item:
                raise serializers.ValidationError(
                    'Каждый товар должен содержать name и price.'
                )
        return value
```

Зачем сериализатор: DRF-сериализатор — это способ описать, какие данные
мы ожидаем на входе, и проверить их корректность. Если данные невалидны,
DRF сам вернёт ошибку с кодом 400, нам не нужно писать проверки руками.

`Serializer` (не `ModelSerializer`) — потому что формат данных от Tilda
не совпадает с полями модели Order один-к-одному. Данные сначала валидируются
сериализатором, потом вьюха вручную раскладывает их по полям Order.

### 4.2. Вьюхи `payments/views.py`

Создай файл `payments/views.py`:

```python
from django.shortcuts import get_object_or_404, render
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Order, WebhookLog
from .serializers import CheckoutSerializer
from .services.xendit import XenditError, XenditService


class CreateXenditInvoiceView(APIView):
    """
    POST /api/checkout/xendit/

    Принимает данные корзины и клиента от JS на Tilda.
    Создаёт заказ в БД, дёргает Xendit API, возвращает invoice_url.
    """
    permission_classes = [AllowAny]  # Доступно всем (гостевой чекаут)

    def post(self, request):
        # 1. Валидация входных данных
        serializer = CheckoutSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        data = serializer.validated_data
        cart = data['cart']
        customer = data['customer']
        delivery = data['delivery']

        # 2. Считаем сумму заказа (суммируем price * quantity)
        total = sum(
            float(item.get('price', 0)) * int(item.get('quantity', 1))
            for item in cart
        )

        # 3. Создаём Order в БД
        order = Order.objects.create(
            amount=total,
            currency='USD',
            payer_email=customer.get('email', ''),
            payer_name=customer.get('name', ''),
            payer_phone=customer.get('phone', ''),
            delivery_method=delivery.get('method', ''),
            delivery_address=delivery.get('address', ''),
            cart_snapshot=cart,
            status=Order.Status.PENDING,
        )

        # 4. Создаём инвойс в Xendit
        try:
            result = XenditService.create_invoice(order)
        except XenditError as e:
            # Если Xendit не ответил — помечаем заказ как failed
            order.status = Order.Status.FAILED
            order.save(update_fields=['status'])
            return Response(
                {'error': str(e)},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        # 5. Возвращаем URL для редиректа
        return Response({
            'invoice_url': result['invoice_url'],
            'order_id': order.external_id,
        })


class XenditWebhookView(APIView):
    """
    POST /api/webhooks/xendit/

    Принимает webhook от Xendit когда меняется статус инвойса.
    Не требует CSRF-токена (сервер-to-сервер запрос).
    """
    permission_classes = [AllowAny]
    authentication_classes = []  # Отключаем авторизацию (проверяем callback token)

    def post(self, request):
        order, webhook_log, error = XenditService.handle_webhook(request)

        if error:
            return Response(
                {'error': error},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response({'status': 'ok'})


def payment_success(request):
    """
    GET /payment/success/?order=xxx

    Xendit редиректит пользователя сюда после успешной оплаты.
    Показываем сообщение об успехе.
    """
    external_id = request.GET.get('order', '')
    order = None
    if external_id:
        order = Order.objects.filter(external_id=external_id).first()

    return render(request, 'payments/success.html', {
        'order': order,
    })


def payment_failed(request):
    """
    GET /payment/failed/?order=xxx

    Xendit редиректит пользователя сюда если оплата не прошла.
    Показываем сообщение и кнопку "Попробовать снова".
    """
    external_id = request.GET.get('order', '')
    order = None
    invoice_url = None
    if external_id:
        order = Order.objects.filter(external_id=external_id).first()
        if order:
            invoice_url = order.xendit_invoice_url

    return render(request, 'payments/failed.html', {
        'order': order,
        'invoice_url': invoice_url,
    })
```

**Пояснения:**

- `AllowAny` — разрешает доступ без аутентификации. Для гостевого чекаута это
  то, что нужно.

- `authentication_classes = []` в XenditWebhookView — важно! По умолчанию DRF
  требует сессию или токен. Webhook от Xendit приходит без кук и токенов.
  Мы проверяем подлинность через callback_token в заголовке.

- `render(request, 'payments/success.html', context)` — рендерит HTML-шаблон.
  Контекст (`{'order': order}`) передаёт переменные в шаблон.

- `order = Order.objects.filter(...).first()` — `filter().first()` безопаснее чем `.get()`,
  потому что не бросает исключение если заказ не найден, а возвращает None.

### 4.3. HTML-шаблоны для страниц успеха/неудачи

Создай папку `payments/templates/payments/` и два файла в ней:

**`payments/templates/payments/success.html`:**
```html
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Payment Successful — MINIMONOKINI</title>
    <style>
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
            display: flex; justify-content: center; align-items: center;
            min-height: 100vh; margin: 0; background: #f9f9f9;
        }
        .card {
            background: white; padding: 48px; border-radius: 12px;
            text-align: center; max-width: 480px; box-shadow: 0 2px 12px rgba(0,0,0,0.08);
        }
        .checkmark { font-size: 64px; margin-bottom: 16px; }
        h1 { color: #333; margin: 0 0 8px; }
        p { color: #666; line-height: 1.6; }
        a { color: #000; }
    </style>
</head>
<body>
    <div class="card">
        <div class="checkmark">&#10003;</div>
        <h1>Thank you for your order!</h1>
        {% if order %}
            <p>Your order <strong>#{{ order.external_id }}</strong> has been paid successfully.</p>
            <p>We will contact you soon regarding delivery.</p>
        {% else %}
            <p>Your payment has been received.</p>
        {% endif %}
        <p><a href="https://minimonokini.com">Back to minimonokini.com</a></p>
    </div>
</body>
</html>
```

**`payments/templates/payments/failed.html`:**
```html
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Payment Failed — MINIMONOKINI</title>
    <style>
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
            display: flex; justify-content: center; align-items: center;
            min-height: 100vh; margin: 0; background: #f9f9f9;
        }
        .card {
            background: white; padding: 48px; border-radius: 12px;
            text-align: center; max-width: 480px; box-shadow: 0 2px 12px rgba(0,0,0,0.08);
        }
        .cross { font-size: 64px; margin-bottom: 16px; }
        h1 { color: #333; margin: 0 0 8px; }
        p { color: #666; line-height: 1.6; }
        .btn {
            display: inline-block; margin-top: 16px; padding: 12px 32px;
            background: #000; color: #fff; text-decoration: none; border-radius: 6px;
        }
        .btn:hover { opacity: 0.8; }
    </style>
</head>
<body>
    <div class="card">
        <div class="cross">&#10007;</div>
        <h1>Payment unsuccessful</h1>
        <p>Something went wrong with your payment.</p>
        {% if invoice_url %}
            <a href="{{ invoice_url }}" class="btn">Try again</a>
        {% endif %}
        <p><a href="https://minimonokini.com">Back to minimonokini.com</a></p>
    </div>
</body>
</html>
```

### 4.4. URL-маршруты `payments/urls.py`

Создай файл `payments/urls.py`:

```python
from django.urls import path

from . import views

urlpatterns = [
    path('api/checkout/xendit/', views.CreateXenditInvoiceView.as_view(), name='checkout-xendit'),
    path('api/webhooks/xendit/', views.XenditWebhookView.as_view(), name='webhook-xendit'),
    path('payment/success/', views.payment_success, name='payment-success'),
    path('payment/failed/', views.payment_failed, name='payment-failed'),
]
```

**Важно:** в `TildaXendit_Integration/urls.py` у нас уже есть `path('', include('payments.urls'))`.
DRF View (классовые вьюхи) регистрируются через `.as_view()`, обычные функции — просто по имени.

### 4.5. Проверка

Запусти сервер и протестируй создание инвойса через curl.

**Создание инвойса:**
```bash
curl -X POST http://localhost:8000/api/checkout/xendit/ ^
  -H "Content-Type: application/json" ^
  -d "{\"cart\": [{\"name\": \"Test Dress\", \"price\": 50.00, \"quantity\": 1}], \"customer\": {\"email\": \"test@test.com\", \"name\": \"John\", \"phone\": \"+628123456\"}, \"delivery\": {\"method\": \"Worldwide\", \"address\": \"Jakarta, Indonesia\"}}"
```

Ожидаемый ответ: `{"invoice_url": "https://checkout.xendit.co/...", "order_id": "order-..."}`

Если ответ `{"error": "..."}` с кодом 502 — проверь API-ключ и интернет.
Если invoice_url пришёл — открой ссылку, должна открыться тестовая страница оплаты Xendit.

---

## Этап 5: Интеграция на стороне Tilda (HTML + JS)

### Что делаем

Добавляем на страницу корзины Tilda блок с JavaScript-кодом, который:
- показывает переключатель способа оплаты (PayPal / Xendit)
- при выборе Xendit: читает корзину и поля формы, отправляет на наш Django, редиректит на Xendit
- при выборе PayPal: ничего не делает (Tilda работает как обычно)

### 5.1. Где это находится в Tilda

1. Открой админку Tilda → список страниц
2. Найди страницу корзины (обычно `/cart` или системная страница)
3. Нажми «Редактировать» → откроется Zero Block Editor
4. Добавь блок **Т123 (HTML-код)**. Лучше разместить его в самом низу страницы,
   под формой чекаута.

### 5.2. JavaScript-код для блока T123

Вставь этот код в блок T123:

```html
<style>
    #xendit-payment-selector {
        margin: 20px 0;
        padding: 16px;
        border: 1px solid #ddd;
        border-radius: 8px;
        background: #fff;
        font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    }
    #xendit-payment-selector label {
        display: block;
        padding: 10px 14px;
        margin: 6px 0;
        border: 2px solid #eee;
        border-radius: 6px;
        cursor: pointer;
        font-size: 15px;
        transition: border-color 0.2s;
    }
    #xendit-payment-selector label:hover {
        border-color: #aaa;
    }
    #xendit-payment-selector input[type="radio"] {
        margin-right: 8px;
    }
    #xendit-payment-selector label.active {
        border-color: #000;
        background: #fafafa;
    }
    #xendit-pay-btn {
        display: none;
        width: 100%;
        padding: 14px;
        margin-top: 12px;
        background: #000;
        color: #fff;
        border: none;
        border-radius: 6px;
        font-size: 16px;
        cursor: pointer;
        font-weight: 600;
    }
    #xendit-pay-btn:hover {
        opacity: 0.85;
    }
    #xendit-pay-btn:disabled {
        opacity: 0.5;
        cursor: not-allowed;
    }
    #xendit-loading {
        display: none;
        text-align: center;
        padding: 12px;
        color: #666;
    }
    #xendit-error {
        display: none;
        text-align: center;
        padding: 12px;
        color: #d00;
        background: #fff0f0;
        border-radius: 6px;
        margin-top: 8px;
    }
</style>

<div id="xendit-payment-selector">
    <p style="font-weight:600; margin:0 0 8px;">Choose payment method:</p>

    <label class="active">
        <input type="radio" name="xendit-payment-method" value="paypal" checked>
        PayPal (credit/debit card)
    </label>

    <label>
        <input type="radio" name="xendit-payment-method" value="xendit">
        Indonesian Banks / QRIS / E-Wallets (via Xendit)
    </label>

    <button id="xendit-pay-btn" type="button">
        Pay with Indonesian Banks / QRIS
    </button>

    <div id="xendit-loading">Creating invoice, please wait...</div>
    <div id="xendit-error"></div>
</div>

<script>
(function() {
    'use strict';

    // --- Конфигурация (поменять при деплое!) ---
    var DJANGO_CHECKOUT_URL = 'https://YOUR-DOMAIN.com/api/checkout/xendit/';
    // На локалхосте: 'http://localhost:8000/api/checkout/xendit/'
    // На проде:      'https://your-server.com/api/checkout/xendit/'

    // --- DOM-элементы ---
    var selector = document.getElementById('xendit-payment-selector');
    var radioPaypal = selector.querySelector('input[value="paypal"]');
    var radioXendit = selector.querySelector('input[value="xendit"]');
    var xenditBtn = document.getElementById('xendit-pay-btn');
    var loadingDiv = document.getElementById('xendit-loading');
    var errorDiv = document.getElementById('xendit-error');

    // --- Подсветка активного radio ---
    var labels = selector.querySelectorAll('label');
    function updateLabels() {
        labels.forEach(function(l) { l.classList.remove('active'); });
        if (radioXendit.checked) {
            labels[1].classList.add('active');
            xenditBtn.style.display = 'block';
        } else {
            labels[0].classList.add('active');
            xenditBtn.style.display = 'none';
        }
    }
    radioPaypal.addEventListener('change', updateLabels);
    radioXendit.addEventListener('change', updateLabels);

    // --- Функция: читаем корзину из tcart ---
    function getCartData() {
        // tcart — глобальный объект Tilda. Может не существовать если
        // страница не является страницей корзины.
        if (typeof tcart === 'undefined') {
            throw new Error('Cart not available (tcart is undefined)');
        }
        var products = [];
        // tcart.products — объект где ключ = ID товара
        for (var id in tcart.products) {
            if (tcart.products.hasOwnProperty(id)) {
                var p = tcart.products[id];
                products.push({
                    name: p.name || p.title || '',
                    price: parseFloat(p.price) || 0,
                    quantity: parseInt(p.quantity) || 1,
                    sku: p.sku || p.article || '',
                });
            }
        }
        if (products.length === 0) {
            throw new Error('Cart is empty');
        }
        return products;
    }

    // --- Функция: читаем поля формы ---
    function getCustomerData() {
        // Ищем поля на странице. Селекторы могут отличаться —
        // проверь в консоли браузера, какие поля есть на твоей странице.
        var getVal = function(selector) {
            var el = document.querySelector(selector);
            return el ? el.value.trim() : '';
        };
        return {
            email: getVal('input[name="email"]'),
            name: getVal('input[name="name"]'),
            phone: getVal('input[name="phone"]'),
        };
    }

    function getDeliveryData() {
        var getVal = function(selector) {
            var el = document.querySelector(selector);
            return el ? el.value.trim() : '';
        };
        return {
            method: getVal('select[name="delivery"]'),
            address: getVal('textarea[name="address"]') || getVal('input[name="address"]'),
        };
    }

    // --- Кнопка Xendit ---
    xenditBtn.addEventListener('click', function() {
        xenditBtn.disabled = true;
        loadingDiv.style.display = 'block';
        errorDiv.style.display = 'none';

        try {
            var cart = getCartData();
            var customer = getCustomerData();
            var delivery = getDeliveryData();

            var payload = JSON.stringify({
                cart: cart,
                customer: customer,
                delivery: delivery,
            });

            var xhr = new XMLHttpRequest();
            xhr.open('POST', DJANGO_CHECKOUT_URL, true);
            xhr.setRequestHeader('Content-Type', 'application/json');
            xhr.timeout = 15000; // 15 секунд

            xhr.onload = function() {
                loadingDiv.style.display = 'none';

                if (xhr.status >= 200 && xhr.status < 300) {
                    var resp = JSON.parse(xhr.responseText);
                    if (resp.invoice_url) {
                        // Редирект на Xendit!
                        window.location.href = resp.invoice_url;
                    } else {
                        showError('Unexpected response from server.');
                    }
                } else {
                    var msg = 'Server error. Please try again.';
                    try {
                        var err = JSON.parse(xhr.responseText);
                        if (err.error) msg = err.error;
                    } catch(e) {}
                    showError(msg);
                    xenditBtn.disabled = false;
                }
            };

            xhr.onerror = function() {
                loadingDiv.style.display = 'none';
                showError('Network error. Check your connection.');
                xenditBtn.disabled = false;
            };

            xhr.ontimeout = function() {
                loadingDiv.style.display = 'none';
                showError('Request timed out. Please try again.');
                xenditBtn.disabled = false;
            };

            xhr.send(payload);

        } catch (e) {
            loadingDiv.style.display = 'none';
            showError(e.message);
            xenditBtn.disabled = false;
        }
    });

    function showError(msg) {
        errorDiv.textContent = msg;
        errorDiv.style.display = 'block';
    }

    // --- Инициализация ---
    updateLabels();
})();
</script>
```

### 5.3. Настройка полей на Tilda

В JS-коде есть функции `getCustomerData()` и `getDeliveryData()`, которые ищут
поля формы по CSS-селекторам:

```javascript
email:  document.querySelector('input[name="email"]')
name:   document.querySelector('input[name="name"]')
phone:  document.querySelector('input[name="phone"]')
delivery: document.querySelector('select[name="delivery"]')
address: document.querySelector('textarea[name="address"]')
```

**Эти селекторы НУЖНО проверить** на реальной странице корзины Tilda.
Открой страницу корзины в браузере, нажми F12 (инструменты разработчика),
перейди на вкладку Elements (Элементы) и найди поля формы.
Посмотри их атрибуты `name=` и поправь селекторы в JS-коде.

Если поля не имеют атрибута `name`, можно искать по другим атрибутам:
```javascript
// Пример: поиск по placeholder
document.querySelector('input[placeholder*="Email"]')
// Пример: поиск по data-атрибуту
document.querySelector('[data-field="email"]')
```

### 5.4. Проверка на Tilda

1. Опубликуй изменения на Tilda
2. Открой сайт, добавь товар в корзину, перейди на страницу корзины
3. Должен появиться переключатель способа оплаты
4. Выбери Xendit, заполни поля формы
5. Нажми "Pay with Indonesian Banks / QRIS"
6. Должен открыться Xendit invoice (тестовая страница оплаты)

---

## Этап 6: Django Admin

### Что делаем

Настраиваем админку Django для удобного просмотра заказов и webhook-логов.

### 6.1. Код `payments/admin.py`

```python
from django.contrib import admin
from django.utils import timezone

from .models import Order, WebhookLog


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = [
        'external_id', 'status', 'amount', 'currency',
        'payer_name', 'payer_email', 'xendit_payment_method', 'created_at',
    ]
    list_filter = ['status', 'currency', 'created_at']
    search_fields = ['external_id', 'payer_email', 'payer_name', 'xendit_invoice_id']
    readonly_fields = [
        'external_id', 'xendit_invoice_id', 'xendit_invoice_url',
        'xendit_payment_method', 'created_at', 'updated_at',
    ]
    ordering = ['-created_at']
    actions = ['mark_as_paid', 'mark_as_expired']

    fieldsets = (
        ('Order Info', {
            'fields': (
                'external_id', 'status', 'amount', 'currency',
            )
        }),
        ('Xendit', {
            'fields': (
                'xendit_invoice_id', 'xendit_invoice_url',
                'xendit_payment_method',
            )
        }),
        ('Customer', {
            'fields': (
                'payer_name', 'payer_email', 'payer_phone',
            )
        }),
        ('Delivery', {
            'fields': (
                'delivery_method', 'delivery_address',
            )
        }),
        ('Cart', {
            'fields': ('cart_snapshot',),
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
        }),
    )

    @admin.action(description='Mark selected orders as Paid')
    def mark_as_paid(self, request, queryset):
        queryset.update(status=Order.Status.PAID)
        self.message_user(request, f'{queryset.count()} orders marked as paid.')

    @admin.action(description='Mark selected orders as Expired')
    def mark_as_expired(self, request, queryset):
        queryset.update(status=Order.Status.EXPIRED)
        self.message_user(request, f'{queryset.count()} orders marked as expired.')


@admin.register(WebhookLog)
class WebhookLogAdmin(admin.ModelAdmin):
    list_display = ['id', 'source', 'event_type', 'processed', 'received_at']
    list_filter = ['source', 'processed', 'received_at']
    readonly_fields = [
        'source', 'event_type', 'payload', 'processed', 'error_message', 'received_at',
    ]
    ordering = ['-received_at']
```

**Пояснения:**

- `@admin.register(Order)` — декоратор, аналог `admin.site.register(Order, OrderAdmin)`. Удобнее.
- `list_display` — поля, которые видны в списке заказов
- `list_filter` — боковая панель с фильтрами (по статусу, дате и т.д.)
- `search_fields` — поисковая строка. Поиск по external_id и email позволит быстро найти заказ
- `readonly_fields` — поля, которые нельзя менять вручную (Xendit их заполняет сам)
- `actions` — массовые действия. "Mark as paid" пригодится при ручной обработке нестандартных ситуаций
- `fieldsets` — группирует поля на странице редактирования заказа в логические блоки

### 6.2. Проверка

Открой http://localhost:8000/admin/ → Payments → Orders.
Должна быть таблица с заказами, фильтры слева, поисковая строка сверху.
Создай тестовый заказ через админку — external_id должен сгенерироваться автоматически.

---

## Этап 7: Тестирование webhook через ngrok

### Что делаем

Xendit шлёт webhook на публичный URL. На локалхосте (`localhost`) Xendit
не может до нас достучаться. **ngrok** создаёт туннель — временный публичный
URL, который пробрасывает запросы на твой локальный сервер.

### 7.1. Установка и запуск ngrok

1. Скачай ngrok с https://ngrok.com/download (Windows-версия)
2. Зарегистрируйся на ngrok.com (бесплатно) и получи authtoken
3. В терминале:
   ```bash
   ngrok config add-authtoken <твой-токен>
   ```
4. Запусти Django (если ещё не):
   ```bash
   python manage.py runserver
   ```
5. В другом терминале:
   ```bash
   ngrok http 8000
   ```
   Ты увидишь что-то типа:
   ```
   Forwarding  https://abc123.ngrok-free.app -> http://localhost:8000
   ```

6. Открой https://abc123.ngrok-free.app/admin/ в браузере — должна работать админка

### 7.2. Настройка webhook в Xendit Dashboard

1. Xendit Dashboard → Settings → Webhooks
2. **Webhook URL:** `https://abc123.ngrok-free.app/api/webhooks/xendit/`
3. **Verification Token:** придумай строку (например `my-secret-token-2024`) и введи её
4. Сохрани
5. Скопируй этот же Verification Token в `.env`:
   ```
   XENDIT_WEBHOOK_VERIFICATION_TOKEN=my-secret-token-2024
   ```
6. Перезапусти Django сервер (чтобы подхватил новый .env)

### 7.3. Тестирование через Xendit Simulator

1. Xendit Dashboard → Invoices → вкладка **Simulator**
2. Выбери событие `invoice.paid`
3. Введи `external_id` одного из твоих тестовых заказов (посмотри в админке Django)
4. Нажми «Simulate»

**Ожидаемый результат:**
- В админке Django статус заказа должен измениться с `pending` на `paid`
- В WebhookLog должен появиться новый лог с `processed=True`
- В терминале с runserver видно логи (статус 200 на запросе)

### 7.4. Если не работает

- Проверь, что ngrok запущен и показывает зелёный статус
- Проверь, что URL в Xendit Dashboard заканчивается на `/api/webhooks/xendit/` (слеш в конце обязателен)
- Проверь, что Verification Token в `.env` и в Xendit Dashboard совпадают
- Посмотри WebhookLog в админке — там будет `error_message`, если что-то пошло не так
- Посмотри логи Django в терминале — там будут подробности

---

## Этап 8: Production (выход на боевой сервер)

Этот этап — когда весь код готов и протестирован на локалхосте.

### 8.1. Развернуть Django на сервере

Выбери сервер с HTTPS (обязательно — Xendit шлёт webhook только на HTTPS).
Популярные варианты для начинающих:
- **PythonAnywhere** (простой, бесплатный тариф, HTTPS из коробки)
- **DigitalOcean App Platform** (автоматический деплой из GitHub)
- **Heroku** (но теперь платный)

Настройки для production:
```python
# settings.py
DEBUG = False
ALLOWED_HOSTS = ['твой-домен.com', 'www.твой-домен.com']
CORS_ALLOWED_ORIGINS = ['https://minimonokini.com']
YOUR_DOMAIN = 'https://твой-домен.com'
```

### 8.2. Переключить Xendit на live-режим

1. Xendit Dashboard → Settings → API Keys
2. Скопируй ключ, начинающийся с `xnd_production_`
3. В `.env` на сервере замени `XENDIT_API_KEY` на production-ключ
4. Так же обнови Webhook URL в Xendit Dashboard на продакшен URL:
   `https://твой-домен.com/api/webhooks/xendit/`
5. Протестируй с реальной оплатой на минимальную сумму

### 8.3. Обновить URL в JS на Tilda

Замени в блоке T123 строку:
```javascript
var DJANGO_CHECKOUT_URL = 'https://твой-домен.com/api/checkout/xendit/';
```

### 8.4. Идемпотентность (защита от повторных webhook)

Xendit может прислать один и тот же webhook дважды. Нужно проверять, что заказ ещё не в финальном статусе:

В методе `handle_webhook` (в `services/xendit.py`), перед обновлением статуса добавь:

```python
# В начале, после нахождения order:
if order.status in [Order.Status.PAID, Order.Status.EXPIRED, Order.Status.FAILED]:
    # Заказ уже в финальном статусе — игнорируем повторный webhook
    webhook_log.processed = True
    webhook_log.error_message = f'Order already in final status: {order.status}'
    webhook_log.save(update_fields=['processed', 'error_message'])
    return order, webhook_log, None
```

### 8.5. Логирование

Добавь в `settings.py`:

```python
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'file': {
            'level': 'WARNING',
            'class': 'logging.FileHandler',
            'filename': os.path.join(BASE_DIR, 'django.log'),
        },
    },
    'loggers': {
        'payments': {
            'handlers': ['file'],
            'level': 'WARNING',
            'propagate': True,
        },
    },
}
```

Это запишет все ошибки (WARNING и выше) из приложения `payments` в файл `django.log`.

---

## Будущая CRM: закладка на расширение

Текущий план — фундамент, поверх которого без переписывания строится единая CRM
с регистрацией пользователей, управлением ассортиментом и уровнями доступа.

### Что уже заложено сейчас

| Компонент | Где | Зачем для CRM |
|---|---|---|
| `django.contrib.auth` | Встроен из коробки | Регистрация, логин, пароли, сброс, группы, права |
| `Order.user` | FK(User, null=True) | Связь заказа с зарегистрированным пользователем. Пока `null` (гостевые заказы) |
| `djangorestframework` | Уже в плане | CRUD-эндпоинты для заказов, каталога, юзеров с пермишенами |
| `cart_snapshot` | JSONField | Пока хранит копию товаров как есть. Позже можно мигрировать в FK на `Product` без потери данных |

### Уровни доступа (на основе Django Groups)

```
Суперпользователь   — всё (Django admin + все API)
Администратор       — все заказы, управление товарами, но не системные настройки
Менеджер            — видит/меняет заказы, меняет статусы, но не каталог
Оператор            — только просмотр заказов (read-only)
```

**Как реализовать:**
1. Создать группы через Django Admin (`Admin`, `Manager`, `Operator`)
2. Назначить пользователей в группы
3. В DRF-вьюхах использовать `permission_classes`:
   ```python
   class OrderListView(ListAPIView):
       permission_classes = [IsAuthenticated, IsManagerOrAbove]
   ```
4. Кастомный пермишен проверяет членство в группе:
   ```python
   class IsManagerOrAbove(BasePermission):
       def has_permission(self, request, view):
           return request.user.groups.filter(name__in=['Admin', 'Manager']).exists()
   ```

### Что добавить при расширении до CRM

1. Приложение `accounts` — регистрация, логин, профиль (DRF + JWT или сессии)
2. Приложение `catalog` — модель `Product`, CRUD-эндпоинты
3. Кастомные DRF-пермишены на основе групп
4. Фильтрация заказов по `user` (пользователь видит только свои, менеджер — все)
5. API-эндпоинты с пагинацией и поиском для списка заказов

---

## Что НЕ входит в scope сейчас

- Создание Xendit-заказов в Tilda API
- Отправка email-уведомлений покупателю
- Telegram-уведомления о новых заказах
- Выбор конкретного метода оплаты до перехода на Xendit
- Интеграция PayPal через Django (PayPal остаётся внутри Tilda)

---

## Файлы, которые нужно создать

```
TildaXendit_Integration/
├── .gitignore                  ✅ уже есть
├── .env
├── .env.example
├── requirements.txt
├── TildaXendit_Integration/
│   └── settings.py             ← обновить: load_dotenv, CORS, INSTALLED_APPS
├── payments/
│   ├── __init__.py             ✅ создано startapp
│   ├── apps.py                 ✅ создано startapp
│   ├── models.py               ← Order, WebhookLog
│   ├── serializers.py          ← CheckoutSerializer
│   ├── views.py                ← CreateXenditInvoiceView, XenditWebhookView, payment_success, payment_failed
│   ├── urls.py                 ← маршруты
│   ├── admin.py                ← OrderAdmin, WebhookLogAdmin
│   ├── services/
│   │   ├── __init__.py
│   │   └── xendit.py           ← XenditService
│   ├── templates/
│   │   └── payments/
│   │       ├── success.html
│   │       └── failed.html
│   └── migrations/             ← авто-генерируется
```

---

## Порядок реализации

| # | Что | Что проверяем | Оценка |
|---|---|---|---|
| 1 | `requirements.txt`, `.env`, `settings.py` | runserver без ошибок | 30 мин |
| 2 | Модели + миграции + админка | создать заказ в админке | 1 час |
| 3 | `XenditService.create_invoice()` | curl-запрос возвращает invoice_url | 2 часа |
| 4 | `CreateXenditInvoiceView` + сериализатор | curl → Order в БД + invoice_url | 1 час |
| 5 | Страницы success/failed | открыть в браузере | 30 мин |
| 6 | HTML/JS блок для Tilda | кнопка на сайте → редирект на Xendit | 2-3 часа |
| 7 | `XenditWebhookView` + тестирование через ngrok | симулятор Xendit → статус paid в админке | 2 часа |
| 8 | Production (сервер, HTTPS, live-ключ, логи) | реальный платёж | 2-3 часа |
| **Итого** | | | **~12 часов** |
