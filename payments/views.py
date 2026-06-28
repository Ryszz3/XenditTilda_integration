from django.conf import settings
from django.shortcuts import render
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Order
from .serializers import CheckoutSerializer
from .services.xendit import XenditError, XenditService


class CreateXenditInvoiceView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = CheckoutSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        data = serializer.validated_data
        cart = data['cart']
        customer = data['customer']
        delivery = data['delivery']

        total = sum(
            float(item.get('price', 0)) * int(item.get('quantity', 1))
            for item in cart
        )

        order = Order.objects.create(
            amount=total,
            currency=settings.DEFAULT_CURRENCY,
            payer_email=customer.get('email', ''),
            payer_name=customer.get('name', ''),
            payer_phone=customer.get('phone', ''),
            delivery_method=delivery.get('method', ''),
            delivery_address=delivery.get('address', ''),
            cart_snapshot=cart,
            status=Order.Status.PENDING,
        )

        try:
            result = XenditService.create_invoice(order)
        except XenditError as e:
            order.status = Order.Status.FAILED
            order.save(update_fields=['status'])
            return Response({'error': str(e)}, status=status.HTTP_502_BAD_GATEWAY)

        return Response({
            'invoice_url': result['invoice_url'],
            'order_id': order.external_id,
        })


class XenditWebhookView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        order, webhook_log, error = XenditService.handle_webhook(request)
        if error:
            return Response({'error': error}, status=status.HTTP_400_BAD_REQUEST)
        return Response({'status': 'ok'})


def payment_success(request):
    external_id = request.GET.get('order', '')
    order = None
    if external_id:
        order = Order.objects.filter(external_id=external_id).first()
    return render(request, 'payments/success.html', {'order': order})


def payment_failed(request):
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
