from rest_framework import serializers


class CheckoutSerializer(serializers.Serializer):
    cart = serializers.ListField(
        child=serializers.DictField(),
        min_length=1,
        error_messages={'min_length': 'Cart cannot be empty.'},
    )
    customer = serializers.DictField()
    delivery = serializers.DictField()

    def validate_customer(self, value):
        if not value.get('email') and not value.get('phone'):
            raise serializers.ValidationError('Email or phone is required.')
        return value

    def validate_cart(self, value):
        for item in value:
            if not item.get('name') or 'price' not in item:
                raise serializers.ValidationError('Each item must have name and price.')
        return value
