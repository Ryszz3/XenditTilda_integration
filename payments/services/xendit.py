import base64
import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


class XenditError(Exception):
    pass


class XenditService:
    BASE_URL = 'https://api.xendit.co'
    TIMEOUT = 15

    @classmethod
    def _headers(cls):
        api_key = settings.XENDIT_API_KEY
        encoded = base64.b64encode(f'{api_key}:'.encode()).decode()
        return {
            'Authorization': f'Basic {encoded}',
            'Content-Type': 'application/json',
        }

    @classmethod
    def create_invoice(cls, order):
        domain = settings.YOUR_DOMAIN
        success_url = f'{domain}/payment/success/?order={order.external_id}'
        failure_url = f'{domain}/payment/failed/?order={order.external_id}'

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
                'given_names': order.payer_name or 'Customer',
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
            resp.raise_for_status()
            data = resp.json()
        except requests.exceptions.Timeout:
            logger.error(f'Xendit create_invoice timeout for {order.external_id}')
            raise XenditError('Xendit API timeout. Please try again.')
        except requests.exceptions.RequestException as e:
            detail = str(e)
            if hasattr(e, 'response') and e.response is not None:
                try:
                    detail += f' | Xendit: {e.response.text[:500]}'
                except Exception:
                    pass
            logger.error(f'Xendit create_invoice error: {detail}')
            raise XenditError(f'Xendit API error: {detail}')

        order.xendit_invoice_id = data['id']
        order.xendit_invoice_url = data['invoice_url']
        order.save(update_fields=['xendit_invoice_id', 'xendit_invoice_url'])

        return {
            'id': data['id'],
            'invoice_url': data['invoice_url'],
        }

    @classmethod
    def verify_webhook(cls, request):
        callback_token = request.headers.get('x-callback-token', '')
        expected = settings.XENDIT_WEBHOOK_VERIFICATION_TOKEN
        return callback_token == expected

    @classmethod
    def handle_webhook(cls, request):
        from payments.models import Order, WebhookLog

        if not cls.verify_webhook(request):
            return None, None, 'Invalid callback token'

        payload = request.data

        webhook_log = WebhookLog.objects.create(
            source='xendit',
            event_type=payload.get('event') or payload.get('status', 'unknown'),
            payload=payload,
            processed=False,
        )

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

        final_statuses = [Order.Status.PAID, Order.Status.EXPIRED, Order.Status.FAILED]
        if order.status in final_statuses:
            webhook_log.processed = True
            webhook_log.error_message = f'Order already in final status: {order.status}'
            webhook_log.save(update_fields=['processed', 'error_message'])
            return order, webhook_log, None

        event = payload.get('event') or payload.get('status', '').lower()

        if event in ('invoice.paid', 'paid'):
            order.status = Order.Status.PAID
            order.xendit_payment_method = payload.get('payment_method', '')
            order.save(update_fields=['status', 'xendit_payment_method'])
        elif event in ('invoice.expired', 'expired'):
            order.status = Order.Status.EXPIRED
            order.save(update_fields=['status'])
        else:
            webhook_log.processed = True
            webhook_log.error_message = f'Unhandled event: {event}'
            webhook_log.save(update_fields=['processed', 'error_message'])
            return order, webhook_log, None

        webhook_log.processed = True
        webhook_log.save(update_fields=['processed'])

        return order, webhook_log, None
