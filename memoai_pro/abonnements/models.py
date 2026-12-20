"""Abonnement étudiant : obligatoire pour générer le plan, rédiger avec l'IA et créer des mémoires.
Pendant l'abonnement, tous les modèles de mémoire sont gratuits."""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from modeles.models import OPERATOR_CHOICES


class SubscriptionPlan(models.Model):
    """Formule d'abonnement. Prix et promotion modifiables par l'administrateur."""
    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=80)
    tagline = models.CharField(max_length=200, blank=True)
    duration_days = models.PositiveIntegerField()
    price = models.DecimalField(max_digits=10, decimal_places=2)
    promo_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    promo_until = models.DateTimeField(null=True, blank=True)
    currency = models.CharField(max_length=3, default='XOF')
    features = models.JSONField(default=list, blank=True)
    is_featured = models.BooleanField(default=False)  # formule mise en avant (« Recommandée »)
    is_active = models.BooleanField(default=True)
    order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['order', 'duration_days']
        verbose_name = "formule d'abonnement"
        verbose_name_plural = "formules d'abonnement"

    def __str__(self):
        return self.name

    @property
    def on_promo(self):
        return (self.promo_price is not None and self.promo_price < self.price
                and (self.promo_until is None or self.promo_until > timezone.now()))

    @property
    def current_price(self):
        return self.promo_price if self.on_promo else self.price

    @property
    def monthly_price(self):
        """Prix ramené à 30 jours, pour comparer les formules."""
        return (self.current_price * Decimal(30) / Decimal(max(self.duration_days, 1))).quantize(Decimal('1'))


class Subscription(models.Model):
    """Paiement d'une formule par B-Pay. Mêmes champs de paiement que les achats de modèles (modeles.services) ;
    une fois payé, l'abonnement court de starts_at à expires_at."""
    PENDING, PAID, FAILED, CANCELLED = 'PENDING', 'PAID', 'FAILED', 'CANCELLED'
    STATUS_CHOICES = [(PENDING, 'En attente'), (PAID, 'Payé'), (FAILED, 'Échoué'), (CANCELLED, 'Annulé')]
    REFERENCE_PREFIX = 'MEMOAI-ABO-'

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='subscriptions')
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT, related_name='subscriptions')
    duration_days = models.PositiveIntegerField()  # durée achetée (la formule peut changer ensuite)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDING)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default='XOF')
    provider = models.CharField(max_length=20, default='bpay')
    operator = models.CharField(max_length=10, blank=True, choices=OPERATOR_CHOICES)
    payer_phone = models.CharField(max_length=20, blank=True)
    checkout_session_id = models.CharField(max_length=64, blank=True, db_index=True)
    checkout_url = models.URLField(max_length=500, blank=True)
    transaction_id = models.CharField(max_length=64, blank=True)
    transaction_reference = models.CharField(max_length=100, blank=True, db_index=True)
    amount_charged = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    failure_reason = models.CharField(max_length=255, blank=True)
    starts_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'abonnement'
        verbose_name_plural = 'abonnements'

    def __str__(self):
        return f'{self.user} — {self.plan} ({self.status})'

    def activate(self):
        """Appelé au paiement : l'abonnement commence aujourd'hui, ou à la fin de l'abonnement encore en cours
        (un renouvellement anticipé ne fait perdre aucun jour)."""
        now = timezone.now()
        current_end = (Subscription.objects.filter(user_id=self.user_id, status=self.PAID, expires_at__gt=now)
                       .exclude(pk=self.pk).order_by('-expires_at').values_list('expires_at', flat=True).first())
        self.starts_at = max(now, current_end) if current_end else now
        self.expires_at = self.starts_at + timedelta(days=self.duration_days)

    def paid_notification(self):
        end = timezone.localtime(self.expires_at).strftime('%d/%m/%Y') if self.expires_at else ''
        return (f'Abonnement {self.plan.name} activé',
                f"Valable jusqu'au {end}. Les modèles de mémoire et la génération par l'IA sont débloqués.",
                'subscription', self.plan_id)


def active_subscription(user):
    if not getattr(user, 'is_authenticated', False):
        return None
    return (Subscription.objects.filter(user=user, status=Subscription.PAID, expires_at__gt=timezone.now())
            .select_related('plan').order_by('-expires_at').first())


def has_active_subscription(user):
    return active_subscription(user) is not None
