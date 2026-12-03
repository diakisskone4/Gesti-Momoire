"""Bibliothèque : documents vendus aux étudiants (paiement B-Pay), envoyés par l'administrateur.

Étudiants
  GET  /bibliotheque/                              documents publiés (+ owned)
  POST /bibliotheque/<id>/acheter/                 {operator, phone} → achat (checkout_url : page Wave)
  GET  /bibliotheque/<id>/morceaux/<n>/            n-ième morceau du fichier (document acheté)
  GET  /bibliotheque/achats/ ; POST /bibliotheque/achats/<id>/verifier/
Administrateur
  GET, POST /bibliotheque/admin/ ; PATCH, DELETE /bibliotheque/admin/<id>/
  PUT  /bibliotheque/admin/<id>/morceaux/<n>/      {data: base64} (2 Mo au plus)
  POST /bibliotheque/admin/<id>/terminer/          vérifie le fichier complet
  GET  /bibliotheque/admin/<id>/morceaux/<n>/      relecture du fichier
"""
import base64
import binascii
import hashlib
import re

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from modeles import bpay, services
from modeles.views import clean_phone, payment_error
from users.permissions import HasRole, IsAdminRole
from .covers import read_cover
from .models import LibraryChunk, LibraryItem, LibraryPurchase
from .serializers import AdminLibraryItemSerializer, LibraryItemSerializer, LibraryPurchaseSerializer

CHUNK_SIZE = 2 * 1024 * 1024          # morceau envoyé / téléchargé (Vercel : 4,5 Mo par requête)
MAX_SIZE = 40 * 1024 * 1024           # taille maximale d'un document
# Extension → (type MIME, signature des premiers octets)
FORMATS = {
    'pdf': ('application/pdf', (b'%PDF-',)),
    'docx': ('application/vnd.openxmlformats-officedocument.wordprocessingml.document', (b'PK\x03\x04',)),
    'xlsx': ('application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', (b'PK\x03\x04',)),
    'pptx': ('application/vnd.openxmlformats-officedocument.presentationml.presentation', (b'PK\x03\x04',)),
    'epub': ('application/epub+zip', (b'PK\x03\x04',)),
    'zip': ('application/zip', (b'PK\x03\x04',)),
    'doc': ('application/msword', (b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1',)),
    'xls': ('application/vnd.ms-excel', (b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1',)),
    'ppt': ('application/vnd.ms-powerpoint', (b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1',)),
}


class IsStudentRole(HasRole):
    roles = ('STUDENT',)


def chunk_response(item, index):
    chunk = LibraryChunk.objects.filter(item=item, index=index).first()
    if chunk is None or not item.is_ready:
        raise NotFound('Morceau introuvable.')
    response = HttpResponse(bytes(chunk.data), content_type='application/octet-stream')
    response['X-Chunk-Count'] = str(item.chunk_count)
    response['Cache-Control'] = 'private, no-store'
    return response


class LibraryViewSet(viewsets.ReadOnlyModelViewSet):
    """Catalogue de la bibliothèque : réservé aux étudiants."""
    serializer_class = LibraryItemSerializer
    permission_classes = [IsStudentRole]
    pagination_class = None

    def get_queryset(self):
        return LibraryItem.objects.filter(is_published=True, is_ready=True).defer('cover')  # images servies à part

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.request.user.is_authenticated:
            ctx['owned_ids'] = set(LibraryPurchase.objects.filter(user=self.request.user, status=LibraryPurchase.PAID)
                                   .values_list('item_id', flat=True))
        return ctx

    def get_throttles(self):
        if self.action == 'acheter':
            self.throttle_scope = 'payment_start'  # limite les demandes de paiement envoyées aux téléphones
        return super().get_throttles()

    @action(detail=True, methods=['post'], throttle_classes=[ScopedRateThrottle])
    def acheter(self, request, pk=None):
        item = self.get_object()
        user = request.user
        if item.is_owned_by(user):
            raise ValidationError({'error': 'Vous avez déjà acheté ce document.'})
        if not bpay.is_enabled():
            return Response({'error': "Le paiement n'est pas encore ouvert. Revenez très bientôt."}, status=503)
        operator = str(request.data.get('operator') or '')
        phone = clean_phone(request.data.get('phone'))
        if operator not in bpay.METHODS:
            raise ValidationError({'error': 'Choisissez votre opérateur : Orange Money, Moov Money ou Wave.'})
        if not phone:
            raise ValidationError({'error': 'Saisissez votre numéro sur 8 chiffres (exemple : 76 12 34 56).'})

        # Un paiement précédent a peut-être abouti entre-temps : on le vérifie avant d'en lancer un autre.
        for pending in LibraryPurchase.objects.filter(user=user, item=item, status=LibraryPurchase.PENDING):
            try:
                if services.refresh_purchase(pending).status == LibraryPurchase.PAID:
                    return Response(LibraryPurchaseSerializer(pending).data)
            except bpay.BPayError:
                pass

        purchase = LibraryPurchase.objects.create(user=user, item=item, amount=item.price, currency=item.currency,
                                                  provider=bpay.PROVIDER, operator=operator, payer_phone=phone)
        purchase.transaction_reference = f'{LibraryPurchase.REFERENCE_PREFIX}{purchase.id}'
        back = f'{settings.FRONTEND_URL}/bibliotheque?achat={purchase.id}'
        try:
            payment = bpay.create_payment(
                operator=operator, amount=item.price, merchant_transaction_id=purchase.transaction_reference,
                phone=phone, otp='', success_url=back, failed_url=back,
                notify_url=request.build_absolute_uri(f'/modeles/webhook/bpay/{settings.BPAY_NOTIFY_SECRET}/'))
        except bpay.BPayError as e:
            purchase.status, purchase.failure_reason = LibraryPurchase.FAILED, str(e)[:255]
            purchase.save()
            return payment_error(e)
        purchase.checkout_session_id = payment['pay_token']
        purchase.checkout_url = payment['payment_url']
        purchase.save()
        return Response(LibraryPurchaseSerializer(purchase).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'], url_path=r'morceaux/(?P<index>\d+)')
    def morceau(self, request, pk=None, index=None):
        item = self.get_object()
        if not item.is_owned_by(request.user):
            raise PermissionDenied('Achetez ce document pour le télécharger.')
        return chunk_response(item, int(index))


class LibraryPurchaseViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = LibraryPurchaseSerializer
    permission_classes = [IsStudentRole]
    pagination_class = None

    def get_queryset(self):
        return LibraryPurchase.objects.filter(user=self.request.user).select_related('item')

    @action(detail=True, methods=['post'])
    def verifier(self, request, pk=None):
        purchase = self.get_object()
        try:
            services.refresh_purchase(purchase)
        except bpay.BPayError as e:
            return payment_error(e)
        return Response(self.get_serializer(purchase).data)


class AdminLibraryViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                          mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """Gestion de la bibliothèque par l'administrateur."""
    serializer_class = AdminLibraryItemSerializer
    permission_classes = [IsAdminRole]
    pagination_class = None
    queryset = LibraryItem.objects.defer('cover')
    http_method_names = ['get', 'post', 'put', 'patch', 'delete']

    def create(self, request, *args, **kwargs):
        name = str(request.data.get('file_name') or '').strip()[:200]
        ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
        if ext not in FORMATS:
            raise ValidationError({'error': 'Format non accepté : PDF, Word, Excel, PowerPoint, EPUB ou ZIP.'})
        try:
            size = int(request.data.get('size'))
        except (TypeError, ValueError):
            raise ValidationError({'error': 'Taille du fichier manquante.'})
        if not 0 < size <= MAX_SIZE:
            raise ValidationError({'error': f'Le fichier doit faire au plus {MAX_SIZE // (1024 * 1024)} Mo.'})
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cover = read_cover(request.data['cover']) if request.data.get('cover') else (None, '')
        item = serializer.save(file_name=name, content_type=FORMATS[ext][0], size=size,
                               chunk_count=-(-size // CHUNK_SIZE), created_by=request.user,
                               is_ready=False, is_published=False, cover=cover[0], cover_type=cover[1],
                               cover_version=1 if cover[0] else 0)
        data = self.get_serializer(item).data
        data['chunk_size'] = CHUNK_SIZE
        return Response(data, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        item = serializer.instance
        if serializer.validated_data.get('is_published') and not item.is_ready:
            raise ValidationError({'error': "Le fichier n'est pas encore complet : il ne peut pas être publié."})
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        item = self.get_object()
        if item.purchases.filter(status=LibraryPurchase.PAID).exists():
            raise ValidationError({'error': 'Ce document a déjà été acheté : retirez-le de la vente au lieu de le supprimer.'})
        item.purchases.all().delete()
        item.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['put', 'get'], url_path=r'morceaux/(?P<index>\d+)')
    def morceau(self, request, pk=None, index=None):
        item = self.get_object()
        index = int(index)
        if request.method == 'GET':
            return chunk_response(item, index)
        if item.is_ready:
            raise ValidationError({'error': 'Ce fichier est déjà complet.'})
        if index >= item.chunk_count:
            raise ValidationError({'error': 'Numéro de morceau invalide.'})
        raw = request.data.get('data') if isinstance(request.data, dict) else None
        try:
            data = base64.b64decode(re.sub(r'\s', '', str(raw or '')), validate=True)
        except (binascii.Error, ValueError):
            raise ValidationError({'error': 'Morceau illisible.'})
        last = index == item.chunk_count - 1
        expected = item.size - CHUNK_SIZE * (item.chunk_count - 1) if last else CHUNK_SIZE
        if len(data) != expected:
            raise ValidationError({'error': f'Taille du morceau incorrecte ({len(data)} octets au lieu de {expected}).'})
        LibraryChunk.objects.update_or_create(item=item, index=index, defaults={'data': data})
        return Response({'index': index, 'received': True})

    @action(detail=True, methods=['put', 'delete'])
    def couverture(self, request, pk=None):
        """PUT {cover: data URL} : remplace la couverture ; DELETE : la retire (couverture générée)."""
        item = self.get_object()
        if request.method == 'DELETE':
            item.cover, item.cover_type = None, ''
        else:
            item.cover, item.cover_type = read_cover(request.data.get('cover'))
        item.cover_version += 1
        item.save(update_fields=['cover', 'cover_type', 'cover_version', 'updated_at'])
        return Response(self.get_serializer(item).data)

    @action(detail=True, methods=['post'])
    def terminer(self, request, pk=None):
        """Vérifie que tous les morceaux sont là et que le fichier est bien du format annoncé."""
        with transaction.atomic():
            item = LibraryItem.objects.select_for_update().get(pk=self.get_object().pk)
            indexes = list(item.chunks.order_by('index').values_list('index', flat=True))
            if indexes != list(range(item.chunk_count)):
                raise ValidationError({'error': f'Fichier incomplet : {len(indexes)} morceau(x) reçu(s) sur {item.chunk_count}.'})
            digest, total, head = hashlib.sha256(), 0, b''
            for chunk in item.chunks.order_by('index').iterator():
                part = bytes(chunk.data)
                head = head or part[:16]
                digest.update(part)
                total += len(part)
            ext = item.file_name.rsplit('.', 1)[-1].lower()
            if total != item.size or not head.startswith(FORMATS[ext][1]):
                item.chunks.all().delete()
                raise ValidationError({'error': "Le contenu ne correspond pas à un fichier du format annoncé. Envoyez-le de nouveau."})
            item.sha256, item.is_ready = digest.hexdigest(), True
            if request.data.get('publish', True) not in (False, 'false', 0, '0'):
                item.is_published = True
            item.save()
        return Response(self.get_serializer(item).data)
