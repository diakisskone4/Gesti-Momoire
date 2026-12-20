from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from modeles import services
from .models import Subscription, SubscriptionPlan

PLAN_FIELDS = ['slug', 'name', 'tagline', 'duration_days', 'price', 'promo_price', 'promo_until', 'current_price',
               'on_promo', 'monthly_price', 'currency', 'features', 'is_featured', 'is_active']


class SubscriptionPlanSerializer(serializers.ModelSerializer):
    current_price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    monthly_price = serializers.DecimalField(max_digits=10, decimal_places=0, read_only=True)
    on_promo = serializers.BooleanField(read_only=True)

    class Meta:
        model = SubscriptionPlan
        fields = PLAN_FIELDS
        read_only_fields = PLAN_FIELDS


class AdminSubscriptionPlanSerializer(SubscriptionPlanSerializer):
    subscribers = serializers.IntegerField(read_only=True)

    class Meta:
        model = SubscriptionPlan
        fields = PLAN_FIELDS + ['subscribers']
        read_only_fields = ['slug', 'current_price', 'on_promo', 'monthly_price', 'currency', 'subscribers']

    def validate(self, attrs):
        price = attrs.get('price', self.instance.price if self.instance else None)
        promo = attrs.get('promo_price', self.instance.promo_price if self.instance else None)
        if price is not None and (price != price.to_integral_value() or price < 200):
            raise ValidationError({'error': 'Le prix doit être un nombre entier de 200 FCFA au moins (limite du paiement B-Pay).'})
        if promo is not None:
            if promo != promo.to_integral_value() or promo < 200:
                raise ValidationError({'error': 'Le prix promotionnel doit être un entier de 200 FCFA au moins.'})
            if price is not None and promo >= price:
                raise ValidationError({'error': 'Le prix promotionnel doit être inférieur au prix normal.'})
        if 'duration_days' in attrs and not 1 <= attrs['duration_days'] <= 730:
            raise ValidationError({'error': 'La durée doit être comprise entre 1 et 730 jours.'})
        if 'name' in attrs and not attrs['name'].strip():
            raise ValidationError({'error': 'Donnez un nom à la formule.'})
        if 'features' in attrs:
            features = attrs['features']
            if not isinstance(features, list) or not all(isinstance(f, str) for f in features) or len(features) > 12:
                raise ValidationError({'error': 'Les avantages sont une liste de 12 phrases au plus.'})
            attrs['features'] = [f.strip()[:150] for f in features if f.strip()]
        return attrs


class SubscriptionSerializer(serializers.ModelSerializer):
    plan_slug = serializers.CharField(source='plan.slug', read_only=True)
    plan_name = serializers.CharField(source='plan.name', read_only=True)
    checkout_url = serializers.SerializerMethodField()

    def get_checkout_url(self, obj):
        return obj.checkout_url if services.is_payable(obj) else ''

    class Meta:
        model = Subscription
        fields = ['id', 'plan_slug', 'plan_name', 'duration_days', 'status', 'amount', 'currency', 'amount_charged',
                  'checkout_url', 'transaction_reference', 'provider', 'operator', 'payer_phone', 'failure_reason',
                  'starts_at', 'expires_at', 'created_at', 'paid_at']
        read_only_fields = fields
