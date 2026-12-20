from rest_framework.exceptions import APIException

from .models import has_active_subscription


class SubscriptionRequired(APIException):
    status_code = 402
    default_detail = ("Un abonnement MemoAI est nécessaire pour créer un mémoire, générer son plan et le rédiger "
                      "avec l'IA. Choisissez une formule dans « Abonnement ».")
    default_code = 'subscription_required'


def require_subscription(user):
    """Les étudiants doivent être abonnés ; l'encadrement et l'administration ne sont pas concernés."""
    if getattr(user, 'role', None) == 'STUDENT' and not has_active_subscription(user):
        raise SubscriptionRequired()
