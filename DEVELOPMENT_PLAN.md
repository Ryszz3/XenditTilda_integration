# План разработки: Tilda + PayPal + Xendit Integration

Сайт: [minimonokini.com](https://minimonokini.com)
Задача: сохранить существующую оплату через PayPal (внутри Tilda) и добавить оплату через Xendit (индонезийские банки, QRIS, e-wallets) через Django.

---

## Архитектура

Два независимых платёжных пути на одной странице чекаута Tilda:

```
         Tilda Cart Page (checkout)
        +------------------------------------------+
        |  Имя, телефон, адрес, доставка            |
        |                                           |
        |  o PayPal  o Indonesian Banks / QRIS     |  <-- payment selector (кастомный HTML/JS)
        |                                           |
        |  Если PayPal -> [PLACE AN ORDER]          |  <-- Tilda native (без изменений)
        |  Если Xendit -> [PAY WITH XENDIT]         |  <-- твоя кнопка (JS -> Django -> Xendit)
        +------------------------------------------+
                   |                    |
                   v                    v
            Tilda -> PayPal       Django -> Xendit
            (встроенный)          (твой код)
```

PayPal-заказы обрабатываются полностью внутри Tilda. Xendit-заказы идут через твой Django-сервер.

---

## Этап 1: Подготовка Django

- [ ] `requirements.txt` добавить:
  ```
  django>=6.0,<7.0
  djangorestframework>=3.15,<4.0
  python-dotenv>=1.0,<2.0
  requests>=2.32,<3.0
  django-cors-headers>=4.0,<5.0
  ```
- [ ] `.env` / `.env.example` с переменными:
  - `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`
  - `XENDIT_API_KEY` (из Xendit Dashboard)
  - `XENDIT_WEBHOOK_VERIFICATION_TOKEN` (из Xendit Dashboard -> Settings -> Webhooks)
  - `XENDIT_SUCCESS_REDIRECT_URL` — URL твоей страницы "спасибо" на Django
  - `XENDIT_FAILURE_REDIRECT_URL` — URL страницы "ошибка оплаты"
- [ ] `settings.py`: читать `.env` через `load_dotenv()`
- [ ] Создать приложение: `python manage.py startapp payments`

---

## Этап 2: Модели Django

### Модель `Order` — хранит только Xendit-заказы (PayPal-заказы живут внутри Tilda)

| Поле | Тип | Назначение |
|---|---|---|
| `id` | авто | Первичный ключ |
| `external_id` | CharField(100), unique | ID для Xendit invoice (генерится, например `order-{uuid}`) |
| `xendit_invoice_id` | CharField(100) | ID инвойса из ответа Xendit |
| `xendit_invoice_url` | URLField | Ссылка на страницу оплаты Xendit |
| `xendit_payment_method` | CharField(50) | Чем заплатил (BCA, QRIS, GoPay и т.д. — придёт в webhook) |
| `status` | CharField(20), choices | `pending` / `paid` / `expired` / `failed` |
| `amount` | DecimalField(10,2) | Сумма в USD |
| `currency` | CharField(3), default `USD` | |
| `payer_email` | EmailField | |
| `payer_name` | CharField(255) | |
| `payer_phone` | CharField(50) | |
| `delivery_method` | CharField(100) | |
| `delivery_address` | TextField | |
| `cart_snapshot` | JSONField | Копия корзины (названия товаров, SKU, кол-во, цена) |
| `user` | FK(User, null=True, blank=True, on_delete=SET_NULL) | Закладка под будущую CRM — пока null для гостевых заказов |
| `created_at` | DateTimeField | |
| `updated_at` | DateTimeField | |

### Модель `WebhookLog` — логирует все входящие webhook-и для отладки

| Поле | Тип | Назначение |
|---|---|---|
| `id` | авто | |
| `source` | CharField(20) | `xendit` |
| `event_type` | CharField(50) | например `invoice.paid` |
| `payload` | JSONField | Полное тело запроса |
| `processed` | BooleanField | Успешно ли обработан |
| `error_message` | TextField | Если была ошибка |
| `received_at` | DateTimeField | |

**Важно:** для поля `user` в `models.py` понадобится импорт:
```python
from django.conf import settings
from django.db import models

class Order(models.Model):
    ...
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
```

Сейчас все заказы гостевые (`user = None`). Позже, когда появится регистрация, при авторизованном чекауте поле будет заполняться.

---

## Этап 3: XenditService — работа с Xendit API

Файл: `payments/services/xendit.py`

Класс `XenditService`:

### Метод `create_invoice(order: Order) -> dict`

- POST `https://api.xendit.co/v2/invoices`
- Headers:
  - `Authorization: Basic <base64(API_KEY:)>` (API key как username, пароль пустой)
  - `Content-Type: application/json`
- Body:
  ```json
  {
    "external_id": "order-abc123",
    "amount": 150.00,
    "currency": "USD",
    "payer_email": "john@example.com",
    "description": "Minimonokini order",
    "success_redirect_url": "https://yourserver.com/payment/success/?order=abc123",
    "failure_redirect_url": "https://yourserver.com/payment/failed/?order=abc123",
    "items": [
      {"name": "Mini Dress", "price": 75.00, "quantity": 2}
    ],
    "customer": {
      "given_names": "John",
      "email": "john@example.com",
      "mobile_number": "+628123456789"
    }
  }
  ```
- Ответ содержит `id` (xendit invoice ID) и `invoice_url`
- Сохраняет `xendit_invoice_id` и `xendit_invoice_url` в Order

### Метод `verify_webhook(payload, headers) -> bool`

- Проверяет заголовок `x-callback-token` на совпадение с `XENDIT_WEBHOOK_VERIFICATION_TOKEN`
- Возвращает True/False

---

## Этап 4: Django API endpoints

### `POST /api/checkout/xendit/` — вызывается из JS на Tilda-странице

1. Принимает JSON: `{ "cart": [...], "customer": {...}, "delivery": {...} }`
2. Валидирует обязательные поля (email, телефон, адрес, корзина не пуста)
3. Создаёт `Order` в БД со статусом `pending`
4. Вызывает `XenditService.create_invoice(order)`
5. Возвращает `{ "invoice_url": "https://..." }`

### `POST /api/webhooks/xendit/` — принимает webhook от Xendit

1. Вызывает `XenditService.verify_webhook()` — если не прошёл, возвращает 403
2. Сохраняет сырой payload в `WebhookLog`
3. Ищет `Order` по `external_id` из payload
4. Если событие `invoice.paid`:
   - `Order.status = 'paid'`
   - `Order.xendit_payment_method = payload.payment_method`
5. Если `invoice.expired` -> `Order.status = 'expired'`
6. Возвращает 200

### `GET /payment/success/` + `GET /payment/failed/` — страницы результата

- `/success/` читает `?order=xxx`, показывает "Заказ #{id} оплачен! Мы свяжемся с вами"
- `/failed/` показывает "Оплата не прошла" и кнопку "Попробовать снова" (ссылка на Xendit invoice_url из БД)

### URL-схема в `payments/urls.py`

```python
urlpatterns = [
    path('api/checkout/xendit/', CreateXenditInvoiceView.as_view()),
    path('api/webhooks/xendit/', XenditWebhookView.as_view()),
    path('payment/success/', PaymentSuccessView.as_view()),
    path('payment/failed/', PaymentFailedView.as_view()),
]
```

---

## Этап 5: Интеграция на стороне Tilda

В Tilda Zero Block Editor, на странице корзины (Cart page), добавить **HTML-блок (T123)** со следующим поведением:

```
+-----------------------------------------------+
|  Выберите способ оплаты:                       |
|  o PayPal  o Indonesian Banks / QRIS          |  <-- radio buttons
|                                                |
|  [ PLACE AN ORDER ]  <-- нативная кнопка       |  <-- показывается при выборе PayPal
|                                                |
|  [ PAY WITH XENDIT ]  <-- кастомная кнопка     |  <-- показывается при выборе Xendit
+------------------------------------------------+
```

### Логика JavaScript в этом блоке

1. При загрузке страницы: скрывает нативную кнопку Tilda (`[PLACE AN ORDER]`), показывает обе свои кнопки
2. При выборе PayPal: показывает нативную кнопку, скрывает Xendit-кнопку
3. При выборе Xendit: скрывает нативную кнопку, показывает Xendit-кнопку
4. При клике на `[PAY WITH XENDIT]`:
   - Читает корзину из `window.tcart` (Tilda JS API)
   - Читает заполненные поля формы (телефон, адрес, способ доставки, email)
   - Отправляет POST-запрос на `https://yourserver.com/api/checkout/xendit/`
   - Получает `invoice_url` и редиректит пользователя на Xendit
5. Если какая-то ошибка — показывает alert пользователю

### Где взять данные на Tilda-странице

**Корзина:** глобальный объект `window.tcart` содержит:
- `tcart.products` — массив товаров
- `tcart.total` — общая сумма
- `tcart.currency` — валюта

**Поля формы** (приблизительно, нужно проверить в DOM на реальной странице):
- Email — поле с `name="email"`
- Телефон — поле с `name="phone"`
- Адрес — поле с `name="address"` или textarea
- Доставка — select с опциями доставки

**Важно:** Чтобы JS отработал на Tilda, код добавляется через блок T123 (HTML-код) в Zero Block Editor. Tilda выполняет JS из этого блока.

---

## Этап 6: Django Admin

- [ ] Зарегистрировать `Order` и `WebhookLog` в `payments/admin.py`
- [ ] `OrderAdmin`: поиск по `external_id` и `payer_email`, фильтр по `status`, только чтение для `xendit_invoice_id` и `xendit_payment_method`
- [ ] `WebhookLogAdmin`: только чтение для всех полей (логи не редактируются)
- [ ] Добавить action "Mark as paid" для Order (на случай ручного подтверждения)

---

## Этап 7: Тестирование на локалхосте

- [ ] Установить **ngrok**
- [ ] Запустить: `ngrok http 8000`
- [ ] В Xendit Dashboard -> Settings -> Webhooks -> указать `https://xxxx.ngrok.io/api/webhooks/xendit/`
- [ ] В Xendit Dashboard взять **Verification Token** и прописать в `.env`
- [ ] Использовать **Xendit Simulator** (в Dashboard) для имитации платежа и проверки webhook
- [ ] На Tilda добавить HTML-блок с JS (тестовую версию), проверить что кнопка работает
- [ ] Проверить весь флоу: Tilda -> JS -> Django -> Xendit -> webhook -> обновление статуса

---

## Этап 8: Production

- [ ] Развернуть Django на хостинг/сервер с HTTPS (Xendit требует HTTPS для webhook)
- [ ] Переключить `XENDIT_API_KEY` на **live** ключ (взять в Xendit Dashboard -> Settings -> API Keys)
- [ ] Поменять URL в JS на Tilda с localhost на реальный домен
- [ ] Настроить `ALLOWED_HOSTS` и CORS (для POST-запроса с Tilda-домена)
- [ ] Настроить логирование ошибок (`LOGGING` в Django)
- [ ] Добавить обработку повторных webhook (идемпотентность: если статус уже `paid`, игнорируем)

---

## CORS — важный момент

Tilda будет слать POST с домена `minimonokini.com` на твой Django-домен. Браузер заблокирует кросс-доменный запрос без CORS-заголовков.

Решение: установить `django-cors-headers` и настроить:

```python
# settings.py
INSTALLED_APPS = [
    ...
    'corsheaders',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    ...
]

CORS_ALLOWED_ORIGINS = ['https://minimonokini.com']
```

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
   # views.py
   from rest_framework.permissions import IsAuthenticated

   class OrderListView(ListAPIView):
       permission_classes = [IsAuthenticated, IsManagerOrAbove]
   ```
4. Кастомный пермишен проверяет членство в группе:
   ```python
   # permissions.py
   class IsManagerOrAbove(BasePermission):
       def has_permission(self, request, view):
           return request.user.groups.filter(name__in=['Admin', 'Manager']).exists()
   ```

### Модель Product (будущее приложение `catalog`)

Когда понадобится управлять ассортиментом:

```python
# catalog/models.py
class Product(models.Model):
    name = models.CharField(max_length=255)
    sku = models.CharField(max_length=50, unique=True)
    price_usd = models.DecimalField(max_digits=10, decimal_places=2)
    description = models.TextField(blank=True)
    image_url = models.URLField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
```

**Миграция `cart_snapshot`:** старые заказы сохраняют JSON (обратная совместимость),
новые — хранят массив ссылок на Product. Сериализатор одинаково отдаёт и то, и другое.

### Что добавить при расширении до CRM

1. Приложение `accounts` — регистрация, логин, профиль (DRF + JWT или сессии)
2. Приложение `catalog` — модель `Product`, CRUD-эндпоинты
3. Кастомные DRF-пермишены на основе групп
4. Фильтрация заказов по `user` (пользователь видит только свои, менеджер — все)
5. API-эндпоинты с пагинацией и поиском для списка заказов

Файловая структура после расширения:
```
payments/     ← остаётся как есть (платежи, Xendit, webhook)
accounts/     ← регистрация, профиль, JWT-эндпоинты
catalog/      ← Product, категории, управление ассортиментом
```

### Что НЕ входит в scope сейчас

- Создание Xendit-заказов в Tilda API (чтобы видеть их в админке Tilda наравне с PayPal)
- Отправка email-уведомлений покупателю после Xendit-оплаты
- Telegram-уведомления о новых заказах
- Выбор конкретного метода оплаты до перехода на Xendit — Xendit Invoice сам показывает все доступные методы
- Защита от race condition (повторная оплата одного заказа)

---

## Файлы, которые нужно будет создать

```
TildaXendit_Integration/
├── .gitignore                  ✅ уже есть
├── .env
├── .env.example
├── requirements.txt
├── payments/
│   ├── __init__.py
│   ├── apps.py
│   ├── models.py               <- Order, WebhookLog
│   ├── serializers.py          <- для валидации входных данных
│   ├── views.py                <- CreateXenditInvoiceView, XenditWebhookView, PaymentSuccessView, PaymentFailedView
│   ├── urls.py
│   ├── admin.py
│   ├── services/
│   │   ├── __init__.py
│   │   └── xendit.py           <- XenditService
│   └── migrations/             <- авто-генерируется
```

**Файл для Tilda** (не в репозитории, добавляется через админку):

- HTML/JS-блок для страницы корзины — код, который добавляет переключатель платёжных методов

---

## Порядок реализации

| # | Что | Оценка |
|---|---|---|
| 1 | `requirements.txt`, `.env`, настройки, CORS | 30 мин |
| 2 | Модели + миграции + админка | 1 час |
| 3 | `XenditService.create_invoice()` | 2 часа |
| 4 | `CreateXenditInvoiceView` + сериализатор | 1 час |
| 5 | `XenditWebhookView` (verify + update status) | 1.5 часа |
| 6 | Страницы success/failed | 30 мин |
| 7 | HTML/JS блок для Tilda (payment selector + кнопка Xendit) | 2-3 часа |
| 8 | Тестирование через ngrok + Xendit Simulator | 2 часа |
| **Итого** | | **~11 часов** |
