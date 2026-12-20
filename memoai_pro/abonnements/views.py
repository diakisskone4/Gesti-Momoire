"""Abonnements étudiants (paiement B-Pay).

Étudiants
  GET  /abonnements/formules/                       formules proposées
  POST /abonnements/formules/<slug>/souscrire/      {operator, phone, otp?} → paiement (checkout_url : page Wave)
  GET  /abonnements/mon-abonnement/                 abonnement en cours (active, subscription)
  GET  /abonnements/paiements/ ; POST /abonnements/paiements/<id>/verifier/
Administrateur
  GET  /abonnements/admin/formules/ ; PATCH /abonnements/admin/formules/<slug>/   prix, promotion, durée...
"""
import re

from django.conf import settings
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from modeles import bpay, services
from modeles.views import clean_phone, payment_error
from users.permissions import HasRole, IsAdminRole
from .models import Subscription, SubscriptionPlan, active_subscription
from .serializers import AdminSubscriptionPlanSerializer, SubscriptionPlanSerializer, SubscriptionSerializer


class IsStudentRole(HasRole):
    roles = ('STUDENT',)


class SubscriptionPlanViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = SubscriptionPlanSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None
    lookup_field = 'slug'

    def get_queryset(self):
        return SubscriptionPlan.objects.filter(is_active=True)

    def get_throttles(self):
        if self.action == 'souscrire':
            self.throttle_scope = 'payment_start'  # limite les demandes de paiement envoyées aux téléphones
        return super().get_throttles()

    @action(detail=True, methods=['post'], permission_classes=[IsStudentRole], throttle_classes=[ScopedRateThrottle])
    def souscrire(self, request, slug=None):
        plan = self.get_object()
        user = request.user
        if not bpay.is_enabled():
            return Response({'error': "Le paiement n'est pas encore ouvert. Revenez très bientôt."}, status=503)
        operator = str(request.data.get('operator') or '')
        phone = clean_phone(request.data.get('phone'))
        otp = re.sub(r'\D', '', str(request.data.get('otp') or ''))
        if operator not in bpay.METHODS:
            raise ValidationError({'error': 'Choisissez votre opérateur : Orange Money, Moov Money ou Wave.'})
        if not phone:
            raise ValidationError({'error': 'Saisissez votre numéro sur 8 chiffres (exemple : 76 12 34 56).'})
        if otp and not 4 <= len(otp) <= 8:
            raise ValidationError({'error': 'Le code de paiement doit comporter de 4 à 8 chiffres.'})

        # Un paiement précédent a peut-être abouti entre-temps : on le vérifie avant d'en lancer un autre.
        for pending in Subscription.objects.filter(user=user, plan=plan, provider=bpay.PROVIDER, status=Subscription.PENDING):
            try:
                if services.refresh_purchase(pending).status == Subscription.PAID:
                    return Response(SubscriptionSerializer(pending).data)
            except bpay.BPayError:
                pass

        amount = plan.current_price
        subscription = Subscription.objects.create(
            user=user, plan=plan, duration_days=plan.duration_days, amount=amount, currency=plan.currency,
            provider=bpay.PROVIDER, operator=operator, payer_phone=phone)
        subscription.transaction_reference = f'{Subscription.REFERENCE_PREFIX}{subscription.id}'
        back = f'{settings.FRONTEND_URL}/abonnement?achat={subscription.id}'
        try:
            payment = bpay.create_payment(
                operator=operator, amount=amount, merchant_transaction_id=subscription.transaction_reference,
                phone=phone, otp=otp, success_url=back, failed_url=back,
                notify_url=request.build_absolute_uri(f'/modeles/webhook/bpay/{settings.BPAY_NOTIFY_SECRET}/'))
        except bpay.BPayError as e:
            subscription.status, subscription.failure_reason = Subscription.FAILED, str(e)[:255]
            subscription.save()
            return payment_error(e)
        subscription.checkout_session_id = payment['pay_token']
        subscription.checkout_url = payment['payment_url']
        subscription.save()
        return Response(SubscriptionSerializer(subscription).data, status=status.HTTP_201_CREATED)


class MySubscriptionView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        current = active_subscription(request.user)
        required = getattr(request.user, 'role', None) == 'STUDENT'
        return Response({
            'required': required,
            'active': current is not None or not required,
            'subscription': SubscriptionSerializer(current).data if current else None,
        })


class SubscriptionPaymentViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = SubscriptionSerializer
    permission_classes = [IsStudentRole]
    pagination_class = None

    def get_queryset(self):
        return Subscription.objects.filter(user=self.request.user).select_related('plan')

    @action(detail=True, methods=['post'])
    def verifier(self, request, pk=None):
        subscription = self.get_object()
        try:
            services.refresh_purchase(subscription)
        except bpay.BPayError as e:
            return payment_error(e)
        return Response(self.get_serializer(subscription).data)


class AdminSubscriptionPlanViewSet(mixins.ListModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = AdminSubscriptionPlanSerializer
    permission_classes = [IsAdminRole]
    pagination_class = None
    lookup_field = 'slug'
    http_method_names = ['get', 'patch']

    def get_queryset(self):
        active = Q(subscriptions__status=Subscription.PAID, subscriptions__expires_at__gt=timezone.now())
        return SubscriptionPlan.objects.annotate(
            subscribers=Count('subscriptions__user', filter=active, distinct=True)).order_by('order', 'duration_days')
