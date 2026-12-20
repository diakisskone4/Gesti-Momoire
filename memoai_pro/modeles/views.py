import hmac
import json
import logging
import re

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from projects.access import get_owned_project, get_readable_project
from . import bpay, services
from .covers import cover_data, render_cover_html
from .models import MemoirTemplate, TemplatePurchase
from .serializers import MemoirTemplateSerializer, TemplatePurchaseSerializer

logger = logging.getLogger(__name__)


def owned_template_ids(user):
    """Modèles disponibles : tous pendant l'abonnement, sinon modèles gratuits et anciens achats."""
    from abonnements.models import has_active_subscription
    if has_active_subscription(user):
        return set(MemoirTemplate.objects.values_list('id', flat=True))
    paid = TemplatePurchase.valid().filter(user=user).values_list('template_id', flat=True)
    free = MemoirTemplate.objects.filter(price__lte=0).values_list('id', flat=True)
    return set(paid) | set(free)


def payment_error(e):
    return Response({'error': str(e)}, status=e.status)


class MemoirTemplateViewSet(viewsets.ReadOnlyModelViewSet):
    """Catalogue des modèles de mémoire.

    GET  /modeles/                      catalogue (+ owned, aperçu du plan)
    GET  /modeles/<slug>/               détail (plan complet si acheté)
    GET  /modeles/<slug>/cover/         page de garde d'exemple (HTML, filigrane si non acheté)
    POST /modeles/<slug>/purchase/      lance le paiement B-Pay {operator, phone, otp?} → achat
                                        (checkout_url : page Wave ; sinon validation sur le téléphone)
    POST /modeles/<slug>/apply/         applique le modèle (abonnés) à un mémoire {project_id}
    """
    serializer_class = MemoirTemplateSerializer
    permission_classes = [IsAuthenticated]
    lookup_field = 'slug'

    def get_queryset(self):
        return MemoirTemplate.objects.filter(is_active=True)

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.request.user.is_authenticated:
            ctx['owned_ids'] = owned_template_ids(self.request.user)
        return ctx

    @action(detail=True, methods=['get'])
    def cover(self, request, slug=None):
        template = self.get_object()
        owned = template.id in owned_template_ids(request.user)
        return Response({'html': render_cover_html(template, cover_data(template), watermark=not owned)})

    @action(detail=True, methods=['post'], throttle_classes=[ScopedRateThrottle])
    def purchase(self, request, slug=None):
        template = self.get_object()
        user = request.user
        if template.is_free:
            raise ValidationError({"error": "Ce modèle est gratuit : vous pouvez l'utiliser directement."})
        if template.is_owned_by(user):
            raise ValidationError({'error': 'Vous possédez déjà ce modèle.'})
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
        for pending in TemplatePurchase.objects.filter(user=user, template=template, provider=bpay.PROVIDER,
                                                       status=TemplatePurchase.PENDING):
            try:
                if services.refresh_purchase(pending).status == TemplatePurchase.PAID:
                    return Response(TemplatePurchaseSerializer(pending).data)
            except bpay.BPayError:
                pass

        purchase = TemplatePurchase.objects.create(
            user=user, template=template, amount=template.current_price, currency=template.currency,
            provider=bpay.PROVIDER, operator=operator, payer_phone=phone)
        purchase.transaction_reference = f'MEMOAI-{purchase.id}'
        back = f'{settings.FRONTEND_URL}/modeles?achat={purchase.id}'
        try:
            payment = bpay.create_payment(
                operator=operator, amount=template.current_price, merchant_transaction_id=purchase.transaction_reference,
                phone=phone, otp=otp, success_url=back, failed_url=back,
                notify_url=request.build_absolute_uri(f'/modeles/webhook/bpay/{settings.BPAY_NOTIFY_SECRET}/'))
        except bpay.BPayError as e:
            purchase.status, purchase.failure_reason = TemplatePurchase.FAILED, str(e)[:255]
            purchase.save()
            return payment_error(e)
        purchase.checkout_session_id = payment['pay_token']
        purchase.checkout_url = payment['payment_url']
        purchase.save()
        return Response(TemplatePurchaseSerializer(purchase).data, status=status.HTTP_201_CREATED)

    def get_throttles(self):
        if self.action == 'purchase':
            self.throttle_scope = 'payment_start'  # limite les demandes de paiement envoyées aux téléphones
        return super().get_throttles()

    @action(detail=True, methods=['post'])
    def apply(self, request, slug=None):
        template = self.get_object()
        if not template.is_owned_by(request.user):
            return Response({'error': "Abonnez-vous pour utiliser les modèles de mémoire."}, status=status.HTTP_402_PAYMENT_REQUIRED)
        project = get_owned_project(request.user, request.data.get('project_id'))
        if project.status in ('REVIEW', 'VALIDATED'):
            raise ValidationError({'error': 'Ce mémoire est en relecture ou validé : il ne peut plus être restructuré.'})
        created = services.apply_template(template, project)
        return Response({'project_id': project.id, 'chapters_created': created})


class TemplatePurchaseViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Achats de l'utilisateur. POST /modeles/achats/<id>/verify/ vérifie le paiement auprès de B-Pay."""
    serializer_class = TemplatePurchaseSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return TemplatePurchase.objects.none()
        return TemplatePurchase.objects.filter(user=self.request.user).select_related('template')

    @action(detail=True, methods=['post'])
    def verify(self, request, pk=None):
        purchase = self.get_object()
        try:
            services.refresh_purchase(purchase)
        except bpay.BPayError as e:
            return payment_error(e)
        return Response(self.get_serializer(purchase).data)


class PaymentOptionsView(APIView):
    """GET /modeles/paiement/ : opérateurs proposés au paiement."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({'enabled': bpay.is_enabled(),
                         'operators': [{'code': code, **info} for code, info in bpay.OPERATORS.items()]})


class ProjectCoverView(APIView):
    """Page de garde d'un mémoire, remplie avec ses informations : GET /modeles/projects/<id>/cover/."""
    permission_classes = [IsAuthenticated]

    def get(self, request, project_id):
        project = get_readable_project(request.user, project_id)
        if not project.template_id:
            return Response({'error': "Ce mémoire n'utilise pas de modèle."}, status=404)
        if not project.template.is_owned_by(project.user):
            raise PermissionDenied("Le modèle de ce mémoire n'a pas été acheté.")
        html = render_cover_html(project.template, cover_data(project.template, project))
        if request.query_params.get('format') == 'html':
            return HttpResponse(html, content_type='text/html; charset=utf-8')
        return Response({'html': html})


def clean_phone(value):
    """« +223 76 12 34 56 » → « 76123456 » ; '' si ce n'est pas un numéro malien."""
    digits = re.sub(r'\D', '', str(value or ''))
    digits = re.sub(r'^(00)?223(?=\d{8}$)', '', digits)
    return digits if re.fullmatch(r'\d{8}', digits) else ''


def _identifiers(value, found=None):
    """Toutes les valeurs simples d'une notification (le format exact n'est pas documenté par B-Pay)."""
    found = set() if found is None else found
    if isinstance(value, dict):
        for item in value.values():
            _identifiers(item, found)
    elif isinstance(value, list):
        for item in value:
            _identifiers(item, found)
    elif isinstance(value, (str, int)) and 0 < len(str(value)) <= 100:
        found.add(str(value))
    return found


@csrf_exempt
@require_POST
def bpay_webhook(request, secret):
    """Notification B-Pay (notify_url). L'adresse contient un secret ; le contenu n'est jamais cru :
    les achats cités sont revérifiés auprès de l'API."""
    expected = settings.BPAY_NOTIFY_SECRET
    if not expected or not hmac.compare_digest(secret.encode(), expected.encode()):
        return JsonResponse({'error': 'Inconnu'}, status=404)
    try:
        payload = json.loads(request.body or b'{}')
    except ValueError:
        payload = request.POST.dict()
    ids = _identifiers(payload)
    from abonnements.models import Subscription
    from bibliotheque.models import LibraryPurchase  # achats de modèles, de la bibliothèque et abonnements
    found = []
    for model in (TemplatePurchase, LibraryPurchase, Subscription):
        purchases = model.objects.filter(provider=bpay.PROVIDER).exclude(status=model.PAID)
        found += list((purchases.filter(checkout_session_id__in=ids) | purchases.filter(transaction_reference__in=ids))[:5])
    checked = set()
    for purchase in found[:5]:
        # Panier : plusieurs achats partagent un paiement, vérifié une seule fois (refresh_purchase met tout le groupe à jour).
        key = (type(purchase), purchase.checkout_session_id)
        if key in checked:
            continue
        checked.add(key)
        try:
            services.refresh_purchase(purchase)
        except bpay.BPayError:
            logger.warning("Notification B-Pay : vérification impossible pour l'achat %s", purchase.id)
            return JsonResponse({'error': 'Vérification temporairement impossible'}, status=503)
    return JsonResponse({'status': 'ok'})
