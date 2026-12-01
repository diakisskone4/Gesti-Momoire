"""Client de l'API de paiement B-Pay (Babimo) : https://documenter.getpostman.com/view/10039672/2sAYX8JML2

- Connexion : POST /api/v1/oauth/login {email, password} → jeton Bearer, réutilisé tant qu'il est valide.
- Paiement : POST /api/v1/paiement → {status, pay_token, payment_url}. Wave renvoie une page de paiement ;
  Orange Money et Moov Money envoient la demande de validation sur le téléphone du client.
- Statut : GET /api/v1/check-status/<pay_token> → {statut: SUCCESS | FAILED | ...}.

Seules les méthodes d'ENCAISSEMENT (ML_PM_*) sont utilisées. Les méthodes ML_CASHIN_* envoient de l'argent
depuis le compte marchand vers un numéro : elles ne doivent jamais être appelables depuis le site.
"""
import logging

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

PROVIDER = 'bpay'
TIMEOUT = 30
TOKEN_CACHE_KEY = 'bpay:token'
TOKEN_LIFETIME = 50 * 60  # le jeton expire au bout d'une heure

# Opérateur proposé au client → méthode d'encaissement B-Pay (Mali)
METHODS = {'orange': 'ML_PM_OM', 'moov': 'ML_PM_MOOV', 'wave': 'ML_PM_WAVE'}
OPERATORS = {
    'orange': {'label': 'Orange Money', 'hint': 'Validez ensuite le paiement sur votre téléphone.'},
    'moov': {'label': 'Moov Money', 'hint': 'Validez ensuite le paiement sur votre téléphone.'},
    'wave': {'label': 'Wave', 'hint': 'Vous serez redirigé vers Wave pour valider le paiement.'},
}

PAID = {'SUCCESS', 'SUCCESSFUL', 'SUCCESSFULL', 'COMPLETED', 'PAID'}
FAILED = {'FAILED', 'FAIL', 'CANCELLED', 'CANCELED', 'EXPIRED', 'REJECTED', 'REFUSED'}


class BPayError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def is_enabled():
    return bool(settings.BPAY_API_URL and settings.BPAY_EMAIL and settings.BPAY_PASSWORD and settings.BPAY_CLIENT_REF)


def _url(path):
    return settings.BPAY_API_URL.rstrip('/') + path


def _json(response):
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _token(refresh=False):
    token = None if refresh else cache.get(TOKEN_CACHE_KEY)
    if token:
        return token
    try:
        response = requests.post(_url('/api/v1/oauth/login'), timeout=TIMEOUT, allow_redirects=False,
                                 json={'email': settings.BPAY_EMAIL, 'password': settings.BPAY_PASSWORD},
                                 headers={'Accept': 'application/json'})
    except requests.RequestException as e:
        logger.error('B-Pay injoignable (connexion) : %s', e)
        raise BPayError('Le service de paiement est injoignable. Réessayez dans un instant.')
    token = (_json(response).get('authorisation') or {}).get('token')
    if response.status_code >= 300 or not token:
        logger.error('B-Pay : connexion refusée (%s) %s', response.status_code, response.text[:300])
        raise BPayError("Le paiement est mal configuré (identifiants B-Pay refusés). Contactez l'administrateur.", 503)
    cache.set(TOKEN_CACHE_KEY, token, TOKEN_LIFETIME)
    return token


def _call(method, path, payload=None):
    if not is_enabled():
        raise BPayError("Le paiement n'est pas encore ouvert. Revenez très bientôt.", 503)
    for attempt in range(2):
        headers = {'Accept': 'application/json', 'Authorization': f'Bearer {_token(refresh=attempt > 0)}'}
        try:
            response = requests.request(method, _url(path), json=payload, headers=headers, timeout=TIMEOUT,
                                        allow_redirects=False)
        except requests.RequestException as e:
            logger.error('B-Pay injoignable (%s %s) : %s', method, path, e)
            raise BPayError('Le service de paiement est injoignable. Réessayez dans un instant.')
        if response.status_code != 401:
            break  # 401 : jeton expiré, une nouvelle connexion est tentée une seule fois
    data = _json(response)
    if response.status_code >= 300 and not data:
        logger.error('B-Pay %s %s -> %s %s', method, path, response.status_code, response.text[:300])
        if response.status_code in (401, 403):
            raise BPayError("Le paiement est mal configuré (accès B-Pay refusé). Contactez l'administrateur.", 503)
        raise BPayError('Le service de paiement a refusé la demande. Réessayez plus tard.')
    return response.status_code, data


def create_payment(*, operator, amount, merchant_transaction_id, phone, otp, success_url, failed_url, notify_url):
    """Lance un paiement. Renvoie {'pay_token', 'status', 'payment_url'}."""
    payload = {
        'currency': 'XOF',
        'payment_method': METHODS[operator],
        'merchant_transaction_id': merchant_transaction_id,
        'amount': int(amount),
        'telephone': phone,
        'success_url': success_url,
        'failed_url': failed_url,
        'notify_url': notify_url,
        'refercence_cl': settings.BPAY_CLIENT_REF,  # orthographe imposée par l'API
    }
    if otp:
        payload['otp_code'] = otp
    code, data = _call('POST', '/api/v1/paiement', payload)
    payment = data.get('data') if isinstance(data.get('data'), dict) else {}
    status = str(payment.get('status') or '').upper()
    if code >= 300 or not payment.get('pay_token') or status in FAILED:
        logger.error('B-Pay : paiement refusé (%s) %s', code, str(data)[:400])
        raise BPayError("Le paiement a été refusé. Vérifiez le numéro et le solde, puis réessayez.", 400)
    url = str(payment.get('payment_url') or '')
    return {'pay_token': str(payment['pay_token']), 'status': status,
            'payment_url': url if url.startswith('https://') else ''}


def check_status(pay_token):
    """'PAID', 'FAILED' ou 'PENDING'."""
    code, data = _call('GET', f'/api/v1/check-status/{pay_token}')
    status = str(data.get('statut') or data.get('status') or '').upper()
    if code >= 300 and status not in FAILED:
        logger.error('B-Pay : statut illisible (%s) %s', code, str(data)[:300])
        raise BPayError('Vérification du paiement impossible pour le moment. Réessayez dans un instant.')
    if status in PAID:
        return 'PAID'
    return 'FAILED' if status in FAILED else 'PENDING'
