from django.urls import path

from . import views

urlpatterns = [
    path('api/checkout/xendit/', views.CreateXenditInvoiceView.as_view(), name='checkout-xendit'),
    path('api/webhooks/xendit/', views.XenditWebhookView.as_view(), name='webhook-xendit'),
    path('payment/success/', views.payment_success, name='payment-success'),
    path('payment/failed/', views.payment_failed, name='payment-failed'),
]
