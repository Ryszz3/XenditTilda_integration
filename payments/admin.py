from django.contrib import admin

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
            'fields': ('external_id', 'status', 'amount', 'currency')
        }),
        ('Xendit', {
            'fields': ('xendit_invoice_id', 'xendit_invoice_url', 'xendit_payment_method')
        }),
        ('Customer', {
            'fields': ('payer_name', 'payer_email', 'payer_phone')
        }),
        ('Delivery', {
            'fields': ('delivery_method', 'delivery_address')
        }),
        ('Cart', {
            'fields': ('cart_snapshot',)
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at')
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
    readonly_fields = ['source', 'event_type', 'payload', 'processed', 'error_message', 'received_at']
    ordering = ['-received_at']
