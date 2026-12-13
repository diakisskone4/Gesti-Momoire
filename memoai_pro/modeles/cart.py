"""Panier des modèles et prix fixés par l'administrateur.

POST  /modeles/panier/payer/        {slugs, operator, phone} → un seul paiement B-Pay pour tout le panier.
      Un achat est créé par modèle ; ils partagent le même paiement (checkout_session_id) et sont confirmés
      ensemble par /modeles/achats/<id>/verify/ ou par la notification B-Pay.
GET   /modeles/admin/prix/          tous les modèles avec prix, promotion et ventes (administrateur)
PATCH /modeles/admin/prix/<slug>/   {price, promo_price, promo_until}
"""
from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from users.permissions import HasRole, IsAdminRole
from . import bpay
from .models import MemoirTemplate, TemplatePurchase
from .serializers import TemplatePurchaseSerializer
from .views import clean_phone, payment_error

MAX_ITEMS = 20


class IsStudentRole(HasRole):
    roles = ('STUDENT',)


class CartCheckoutView(APIView):
    permission_classes = [IsStudentRole]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'payment_start'

    def post(self, request):
        user = request.user
        slugs = request.data.get('slugs')
        if not isinstance(slugs, list) or not slugs or len(slugs) > MAX_ITEMS:
            raise ValidationError({'error': f'Le panier doit contenir de 1 à {MAX_ITEMS} modèles.'})
        slugs = list(dict.fromkeys(str(s) for s in slugs))
        templates = list(MemoirTemplate.objects.filter(slug__in=slugs, is_active=True))
        if len(templates) != len(slugs):
            raise ValidationError({'error': "Un modèle du panier n'est plus disponible. Retirez-le puis réessayez."})
        for template in templates:
            if template.is_free:
                raise ValidationError({'error': f"« {template.name} » est gratuit : retirez-le du panier."})
            if template.is_owned_by(user):
                raise ValidationError({'error': f"Vous possédez déjà « {template.name} » : retirez-le du panier."})
        if not bpay.is_enabled():
            return Response({'error': "Le paiement n'est pas encore ouvert. Revenez très bientôt."}, status=503)
        operator, phone = str(request.data.get('operator') or ''), clean_phone(request.data.get('phone'))
        if operator not in bpay.METHODS:
            raise ValidationError({'error': 'Choisissez votre opérateur : Orange Money, Moov Money ou Wave.'})
        if not phone:
            raise ValidationError({'error': 'Saisissez votre numéro sur 8 chiffres (exemple : 76 12 34 56).'})

        with transaction.atomic():
            purchases = [TemplatePurchase.objects.create(
                user=user, template=t, amount=t.current_price, currency=t.currency, provider=bpay.PROVIDER,
                operator=operator, payer_phone=phone) for t in templates]
            reference = f'MEMOAI-PANIER-{purchases[0].id}'
            TemplatePurchase.objects.filter(pk__in=[p.pk for p in purchases]).update(transaction_reference=reference)
        total = sum(p.amount for p in purchases)
        back = f'{settings.FRONTEND_URL}/modeles?achat={purchases[0].id}'
        try:
            payment = bpay.create_payment(
                operator=operator, amount=total, merchant_transaction_id=reference, phone=phone, otp='',
                success_url=back, failed_url=back,
                notify_url=request.build_absolute_uri(f'/modeles/webhook/bpay/{settings.BPAY_NOTIFY_SECRET}/'))
        except bpay.BPayError as e:
            TemplatePurchase.objects.filter(pk__in=[p.pk for p in purchases]).update(
                status=TemplatePurchase.FAILED, failure_reason=str(e)[:255])
            return payment_error(e)
        TemplatePurchase.objects.filter(pk__in=[p.pk for p in purchases]).update(
            checkout_session_id=payment['pay_token'], checkout_url=payment['payment_url'])
        first = TemplatePurchase.objects.select_related('template').get(pk=purchases[0].pk)
        data = TemplatePurchaseSerializer(first).data
        # Vu du client, le panier est un seul paiement : montant total, libellé du panier.
        data.update({'amount': f'{total:.2f}', 'template_name': f'Panier : {len(purchases)} modèle(s)',
                     'purchase_ids': [p.id for p in purchases]})
        return Response(data, status=status.HTTP_201_CREATED)


class AdminTemplatePriceSerializer(serializers.ModelSerializer):
    current_price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    on_promo = serializers.BooleanField(read_only=True)
    sales = serializers.IntegerField(read_only=True)
    level_label = serializers.CharField(source='get_level_display', read_only=True)

    class Meta:
        model = MemoirTemplate
        fields = ['slug', 'name', 'level_label', 'price', 'promo_price', 'promo_until', 'current_price', 'on_promo',
                  'currency', 'is_active', 'sales']
        read_only_fields = ['slug', 'name', 'level_label', 'current_price', 'on_promo', 'currency', 'is_active', 'sales']

    def validate(self, attrs):
        price = attrs.get('price', self.instance.price if self.instance else None)
        promo = attrs.get('promo_price', self.instance.promo_price if self.instance else None)
        if price is not None and (price < 0 or price != price.to_integral_value()):
            raise ValidationError({'error': 'Le prix doit être un nombre entier de FCFA (0 = gratuit).'})
        if price and 0 < price < 200:
            raise ValidationError({'error': 'Prix minimum : 200 FCFA (limite du paiement B-Pay), ou 0 pour gratuit.'})
        if promo is not None:
            if promo != promo.to_integral_value() or promo < 200:
                raise ValidationError({'error': 'Le prix promotionnel doit être un entier de 200 FCFA au moins.'})
            if price is not None and promo >= price:
                raise ValidationError({'error': 'Le prix promotionnel doit être inférieur au prix normal.'})
        return attrs


class AdminTemplatePriceViewSet(mixins.ListModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = AdminTemplatePriceSerializer
    permission_classes = [IsAdminRole]
    pagination_class = None
    lookup_field = 'slug'
    http_method_names = ['get', 'patch']

    def get_queryset(self):
        return MemoirTemplate.objects.annotate(
            sales=Count('purchases', filter=Q(purchases__status=TemplatePurchase.PAID))).order_by('order', 'name')
