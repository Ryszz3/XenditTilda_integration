import uuid

from django.db import models
from django.conf import settings



class Order(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Ожидает оплаты'
        PAID = 'paid', 'Оплачен'
        EXPIRED = 'expired', 'Просрочен'
        FAILED = 'failed', 'Ошибка'



    external_id = models.CharField(max_length=100, unique=True, db_index=True)
    xendit_invoice_id = models.CharField(max_length=100, blank=True)
    xendit_invoice_url = models.URLField(blank=True)
    xendit_payment_method = models.CharField(max_length=50, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default='IDR')
    payer_email = models.EmailField()
    payer_name = models.CharField(max_length=255)
    payer_phone = models.CharField(max_length=50)
    delivery_method = models.CharField(max_length=100)
    delivery_address = models.TextField()
    cart_snapshot = models.JSONField()
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'Order {self.external_id} - {self.status}'

    def generate_external_id(self):
        return f'Order-{uuid.uuid4().hex[:12]}'

    def save(self, *args, **kwargs):
        if not self.external_id:
            self.external_id = self.generate_external_id()
        super().save(*args, **kwargs)


class WebhookLog(models.Model):
    source = models.CharField(max_length=20)
    event_type = models.CharField(max_length=50)
    payload = models.JSONField()
    processed = models.BooleanField(default=False)
    error_message = models.TextField(blank=True)
    received_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.source} / {self.event_type} / {self.received_at}'