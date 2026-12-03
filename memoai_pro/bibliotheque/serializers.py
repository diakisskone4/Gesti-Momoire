from decimal import Decimal

from rest_framework import serializers

from modeles import services
from .covers import cover_url
from .models import LibraryItem, LibraryPurchase


class LibraryItemSerializer(serializers.ModelSerializer):
    owned = serializers.SerializerMethodField()
    cover_url = serializers.SerializerMethodField()

    class Meta:
        model = LibraryItem
        fields = ['id', 'title', 'description', 'price', 'currency', 'file_name', 'content_type', 'size',
                  'chunk_count', 'owned', 'cover_url', 'created_at']
        read_only_fields = fields

    def get_owned(self, obj):
        return obj.id in self.context.get('owned_ids', set())

    def get_cover_url(self, obj):
        return cover_url(self.context.get('request'), obj)


class AdminLibraryItemSerializer(serializers.ModelSerializer):
    sales = serializers.SerializerMethodField()
    revenue = serializers.SerializerMethodField()
    cover_url = serializers.SerializerMethodField()

    class Meta:
        model = LibraryItem
        fields = ['id', 'title', 'description', 'price', 'currency', 'file_name', 'content_type', 'size',
                  'chunk_count', 'is_ready', 'is_published', 'sales', 'revenue', 'cover_url', 'created_at']
        read_only_fields = ['id', 'currency', 'file_name', 'content_type', 'size', 'chunk_count', 'is_ready',
                            'sales', 'revenue', 'cover_url', 'created_at']

    def get_cover_url(self, obj):
        return cover_url(self.context.get('request'), obj)

    def validate_title(self, value):
        if not value.strip():
            raise serializers.ValidationError('Donnez un titre au document.')
        return value.strip()

    def validate_price(self, value):
        if value < Decimal('200') or value != value.to_integral_value():
            raise serializers.ValidationError('Prix en FCFA entiers, 200 au minimum (limite B-Pay).')
        return value

    def _paid(self, obj):
        return [p.amount for p in obj.purchases.all() if p.status == LibraryPurchase.PAID]

    def get_sales(self, obj):
        return len(self._paid(obj))

    def get_revenue(self, obj):
        return sum(self._paid(obj), Decimal('0'))


class LibraryPurchaseSerializer(serializers.ModelSerializer):
    item_id = serializers.IntegerField(source='item.id', read_only=True)
    item_title = serializers.CharField(source='item.title', read_only=True)
    checkout_url = serializers.SerializerMethodField()

    def get_checkout_url(self, obj):
        return obj.checkout_url if services.is_payable(obj) else ''

    class Meta:
        model = LibraryPurchase
        fields = ['id', 'item_id', 'item_title', 'status', 'amount', 'currency', 'amount_charged', 'checkout_url',
                  'provider', 'operator', 'payer_phone', 'failure_reason', 'created_at', 'paid_at']
        read_only_fields = fields
