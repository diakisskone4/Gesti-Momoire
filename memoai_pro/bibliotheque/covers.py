"""Couvertures des documents de la bibliothèque.

Une balise <img> ne peut pas envoyer le jeton de connexion : l'image est servie à une adresse signée
(django.core.signing), donnée seulement dans les réponses réservées aux étudiants et à l'administrateur.
L'adresse change avec chaque nouvelle couverture, ce qui permet une longue mise en cache.
"""
import base64
import binascii
import re

from django.core import signing
from django.http import Http404, HttpResponse
from django.views.decorators.http import require_GET
from rest_framework.exceptions import ValidationError

SALT = 'bibliotheque.couverture'
MAX_BYTES = 6 * 1024 * 1024
_DATA_URL = re.compile(r'^data:image/[a-zA-Z0-9.+-]+;base64,(?P<data>.+)$', re.DOTALL)


def cover_url(request, item):
    if not item.cover_type or request is None:  # cover_type vide : pas de couverture (image non chargée)
        return None
    # Signature sans horodatage : l'adresse reste la même tant que la couverture ne change pas (mise en cache).
    token = signing.Signer(salt=SALT).sign_object([item.id, item.cover_version], compress=True)
    return request.build_absolute_uri(f'/bibliotheque/couverture/{token}/')


def read_cover(data_url):
    """Image envoyée en « data URL » → (octets, type), vérifiée et réduite (1600 px au plus)."""
    from projects.images import normalize_image
    match = _DATA_URL.match(str(data_url or ''))
    if not match:
        raise ValidationError({'error': 'Image de couverture manquante ou format non reconnu.'})
    try:
        raw = base64.b64decode(match.group('data'), validate=False)
    except (binascii.Error, ValueError):
        raise ValidationError({'error': 'Image de couverture illisible.'})
    if len(raw) > MAX_BYTES:
        raise ValidationError({'error': 'Image de couverture trop lourde (6 Mo maximum).'})
    data, content_type, _, _ = normalize_image(raw)
    return data, content_type


@require_GET
def cover_view(request, token):
    from .models import LibraryItem
    try:
        item_id, version = signing.Signer(salt=SALT).unsign_object(token)
    except (signing.BadSignature, ValueError, TypeError):
        raise Http404
    item = LibraryItem.objects.filter(pk=item_id, cover_version=version).only('cover', 'cover_type').first()
    if item is None or not item.cover:
        raise Http404
    response = HttpResponse(bytes(item.cover), content_type=item.cover_type)
    response['Cache-Control'] = 'private, max-age=31536000, immutable'
    return response
