import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from projects.models import Chapter
from . import bpay
from .models import TemplatePurchase

logger = logging.getLogger(__name__)

# La page de paiement Wave et la demande de validation sur le téléphone restent valables peu de temps.
CHECKOUT_LIFETIME = timedelta(minutes=15)
# Sans confirmation au-delà de ce délai, l'achat est considéré comme abandonné.
ABANDONED_AFTER = timedelta(hours=2)


def is_payable(purchase):
    """Vrai si la page de paiement Wave de cet achat est encore utilisable."""
    return (purchase.provider == bpay.PROVIDER and purchase.status == TemplatePurchase.PENDING
            and bool(purchase.checkout_url) and purchase.created_at >= timezone.now() - CHECKOUT_LIFETIME)


def refresh_purchase(purchase):
    """Interroge B-Pay et met l'achat à jour. Ne se fie jamais au retour du navigateur ni au contenu de la
    notification : seul le statut donné par l'API compte. Un paiement confirmé tardivement est toujours enregistré."""
    if purchase.status == TemplatePurchase.PAID or purchase.provider != bpay.PROVIDER or not purchase.checkout_session_id:
        return purchase
    state = bpay.check_status(purchase.checkout_session_id)
    # Panier : un même paiement B-Pay couvre plusieurs achats ; ils suivent tous le même statut.
    group = [purchase] + list(type(purchase).objects.filter(
        provider=purchase.provider, checkout_session_id=purchase.checkout_session_id).exclude(pk=purchase.pk))
    if state == 'PAID':
        for item in group:
            mark_paid(item, item.checkout_session_id, item.transaction_reference, item.amount)
    elif purchase.status == TemplatePurchase.PENDING:
        if state == 'FAILED':
            for item in group:
                if item.status == TemplatePurchase.PENDING:
                    item.status = TemplatePurchase.FAILED
                    item.failure_reason = "Le paiement n'a pas abouti (refusé, annulé ou expiré)."
                    item.save(update_fields=['status', 'failure_reason', 'updated_at'])
        elif purchase.created_at < timezone.now() - ABANDONED_AFTER:
            purchase.status = TemplatePurchase.CANCELLED
            purchase.save(update_fields=['status', 'updated_at'])
    return purchase


def mark_paid(purchase, transaction_id, reference, charged=None):
    with transaction.atomic():
        locked = type(purchase).objects.select_for_update().get(pk=purchase.pk)  # modèle, bibliothèque ou abonnement
        if locked.status == TemplatePurchase.PAID:
            purchase.refresh_from_db()
            return
        locked.status = TemplatePurchase.PAID
        locked.transaction_id = transaction_id
        locked.transaction_reference = reference
        locked.amount_charged = charged
        locked.paid_at = timezone.now()
        if hasattr(locked, 'activate'):  # abonnement : dates de début et de fin
            locked.activate()
        locked.save()
    purchase.refresh_from_db()
    notify_buyer(purchase, *purchase.paid_notification())


def notify_buyer(purchase, verb, description, target_type='template', target_id=None):
    try:
        from notifications.models import Notification
        with transaction.atomic():
            Notification.objects.create(recipient=purchase.user, verb=verb[:100], target_type=target_type,
                                        target_id=purchase.template_id if target_id is None else target_id,
                                        description=description)
    except Exception:  # la notification ne doit jamais bloquer la confirmation du paiement
        logger.warning('Notification d\'achat non créée', exc_info=True)


def apply_template(template, project):
    """Ajoute le plan du modèle (chapitres + sections, avec conseils) à la suite des chapitres existants."""
    with transaction.atomic():
        start = (Chapter.objects.filter(project=project, parent=None)
                 .order_by('-order').values_list('order', flat=True).first() or 0)
        created = 0
        for index, entry in enumerate(template.structure, start=1):
            chapter = Chapter.objects.create(
                project=project, title=entry['title'][:255], order=start + index,
                type=entry.get('type', 'chapter'),
                content=f"[Conseil du modèle : {entry.get('guidance', '')}]\n\n" if entry.get('guidance') else '',
            )
            created += 1
            for s_index, section in enumerate(entry.get('sections', []), start=1):
                Chapter.objects.create(
                    project=project, parent=chapter, title=section['title'][:255], order=s_index, type='section',
                    content=f"[Conseil du modèle : {section.get('guidance', '')}]\n\n" if section.get('guidance') else '',
                )
                created += 1
        project.template = template
        fields = ['template', 'updated_at']
        if project.status == 'DRAFT':
            project.status = 'IN_PROGRESS'
            fields.append('status')
        project.save(update_fields=fields)
    return created
