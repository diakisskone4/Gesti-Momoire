"""Bibliothèque : documents envoyés par l'administrateur et vendus aux étudiants.

Vercel n'a pas de disque permanent et limite chaque requête à ~4,5 Mo : un document est donc stocké dans la base,
découpé en morceaux de 2 Mo (LibraryChunk), envoyés et téléchargés un par un.
"""
from decimal import Decimal

from django.conf import settings
from django.db import models

from modeles.models import OPERATOR_CHOICES


class LibraryItem(models.Model):
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('15000'))
    currency = models.CharField(max_length=3, default='XOF')
    file_name = models.CharField(max_length=200)
    content_type = models.CharField(max_length=120)
    size = models.PositiveIntegerField()           # octets
    chunk_count = models.PositiveIntegerField()    # morceaux attendus
    sha256 = models.CharField(max_length=64, blank=True)  # calculée à la publication
    is_ready = models.BooleanField(default=False)  # tous les morceaux reçus et vérifiés
    is_published = models.BooleanField(default=False)  # visible des étudiants
    # Couverture (image JPEG/PNG réduite) ; la version change à chaque nouvelle image (adresse non mise en cache).
    cover = models.BinaryField(null=True, blank=True)
    cover_type = models.CharField(max_length=20, blank=True)
    cover_version = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'document de la bibliothèque'
        verbose_name_plural = 'documents de la bibliothèque'

    def __str__(self):
        return self.title

    def is_owned_by(self, user):
        return LibraryPurchase.objects.filter(item=self, user=user, status=LibraryPurchase.PAID).exists()


class LibraryChunk(models.Model):
    item = models.ForeignKey(LibraryItem, on_delete=models.CASCADE, related_name='chunks')
    index = models.PositiveIntegerField()
    data = models.BinaryField()

    class Meta:
        ordering = ['index']
        constraints = [models.UniqueConstraint(fields=['item', 'index'], name='library_chunk_unique')]


class LibraryPurchase(models.Model):
    """Achat d'un document par B-Pay. Mêmes champs de paiement que les achats de modèles (modeles.services)."""

    PENDING, PAID, FAILED, CANCELLED = 'PENDING', 'PAID', 'FAILED', 'CANCELLED'
    STATUS_CHOICES = [(PENDING, 'En attente'), (PAID, 'Payé'), (FAILED, 'Échoué'), (CANCELLED, 'Annulé')]
    REFERENCE_PREFIX = 'MEMOAI-BIB-'

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='library_purchases')
    item = models.ForeignKey(LibraryItem, on_delete=models.PROTECT, related_name='purchases')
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
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'achat de la bibliothèque'
        verbose_name_plural = 'achats de la bibliothèque'

    def __str__(self):
        return f'{self.user} — {self.item} ({self.status})'

    def paid_notification(self):
        return (f'Achat confirmé : « {self.item.title} »', 'Le document est disponible dans votre bibliothèque.',
                'library', self.item_id)
