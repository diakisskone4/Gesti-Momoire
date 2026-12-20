from decimal import Decimal

from django.conf import settings
from django.db import models



class MemoirTemplate(models.Model):
    """Modèle de mémoire vendu sur la plateforme : page de garde + plan type commenté."""

    LEVEL_CHOICES = [('', 'Tous niveaux'), ('LICENCE', 'Licence'), ('MASTER', 'Master'), ('DOCTORAT', 'Doctorat')]
    COVER_CHOICES = [
        ('classique', 'Classique universitaire'),
        ('moderne', 'Moderne à bandeau'),
        ('elegant', 'Élégant à double cadre'),
        ('these', 'Thèse doctorale'),
        ('minimaliste', 'Minimaliste'),
        ('institutionnel', 'Institutionnel'),
    ]

    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=150)
    tagline = models.CharField(max_length=255, blank=True)
    description = models.TextField(blank=True)
    level = models.CharField(max_length=20, choices=LEVEL_CHOICES, blank=True)
    domain = models.CharField(max_length=150, blank=True)
    cover_style = models.CharField(max_length=30, choices=COVER_CHOICES, default='classique')
    accent_color = models.CharField(max_length=7, default='#0f766e')
    # [{"title", "type", "guidance", "sections": [{"title", "guidance"}]}]
    structure = models.JSONField(default=list)
    price = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('5000'))
    # Promotion fixée par l'administrateur : prix réduit, éventuellement jusqu'à une date.
    promo_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    promo_until = models.DateTimeField(null=True, blank=True)
    currency = models.CharField(max_length=3, default='XOF')
    is_active = models.BooleanField(default=True)
    order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['order', 'name']
        verbose_name = 'modèle de mémoire'
        verbose_name_plural = 'modèles de mémoire'

    def __str__(self):
        return self.name

    @property
    def on_promo(self):
        from django.utils import timezone
        return (self.promo_price is not None and self.promo_price < self.price
                and (self.promo_until is None or self.promo_until > timezone.now()))

    @property
    def current_price(self):
        """Prix payé aujourd'hui : le prix promotionnel pendant la promotion, sinon le prix normal."""
        return self.promo_price if self.on_promo else self.price

    @property
    def is_free(self):
        """Modèle à 0 FCFA : disponible pour tous les étudiants, sans paiement."""
        return self.price <= 0

    def is_owned_by(self, user):
        """Abonnés : tous les modèles sont gratuits. Sinon : modèles gratuits et anciens achats."""
        from abonnements.models import has_active_subscription
        return (self.is_free or has_active_subscription(user)
                or TemplatePurchase.valid().filter(template=self, user=user).exists())


OPERATOR_CHOICES = [('orange', 'Orange Money'), ('moov', 'Moov Money'), ('wave', 'Wave')]


class TemplatePurchase(models.Model):
    """Achat d'un modèle, payé par B-Pay (Orange Money, Moov Money, Wave).
    Anciens prestataires conservés dans l'historique : « jemeni », « jemeni_test », « mobile_money », « saspay »."""

    PENDING, PAID, FAILED, CANCELLED = 'PENDING', 'PAID', 'FAILED', 'CANCELLED'
    STATUS_CHOICES = [(PENDING, 'En attente'), ('SUBMITTED', 'En vérification'), (PAID, 'Payé'),
                      (FAILED, 'Échoué'), (CANCELLED, 'Annulé')]
    TEST_PROVIDERS = ['jemeni_test']  # paiements simulés : ne donnent jamais droit à un modèle

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='template_purchases')
    template = models.ForeignKey(MemoirTemplate, on_delete=models.PROTECT, related_name='purchases')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDING)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default='XOF')
    provider = models.CharField(max_length=20, default='bpay')
    operator = models.CharField(max_length=10, blank=True, choices=OPERATOR_CHOICES)
    payer_phone = models.CharField(max_length=20, blank=True)
    checkout_session_id = models.CharField(max_length=64, blank=True, db_index=True)  # pay_token B-Pay
    checkout_url = models.URLField(max_length=500, blank=True)  # page Wave
    transaction_id = models.CharField(max_length=64, blank=True, db_index=True)
    transaction_reference = models.CharField(max_length=100, blank=True, db_index=True)  # MEMOAI-<id>
    amount_charged = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    failure_reason = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'achat de modèle'
        verbose_name_plural = 'achats de modèles'
        # Pas de contrainte d'unicité sur les achats payés : un paiement réellement encaissé
        # doit toujours être enregistré. Les doublons sont évités en amont (achat en cours réutilisé).

    def __str__(self):
        return f'{self.user} — {self.template} ({self.status})'

    def paid_notification(self):
        return (f'Achat confirmé : modèle « {self.template.name} »', "Vous pouvez maintenant l'appliquer à vos mémoires.",
                'template', self.template_id)

    @classmethod
    def valid(cls):
        """Achats payés qui donnent droit au modèle (jamais les paiements simulés)."""
        return cls.objects.filter(status=cls.PAID).exclude(provider__in=cls.TEST_PROVIDERS)
