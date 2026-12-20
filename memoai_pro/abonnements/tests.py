"""Tests des abonnements étudiants (API B-Pay simulée : aucun appel réel)."""
from datetime import timedelta
from decimal import Decimal

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from modeles.models import MemoirTemplate
from modeles.tests import TOKEN, FakeBPay, created, make_user, state
from notifications.models import Notification
from .models import Subscription, SubscriptionPlan, has_active_subscription


def subscribe(user, plan_slug='mensuel', days=30):
    """Abonnement payé et en cours, pour les tests d'autres applications."""
    now = timezone.now()
    return Subscription.objects.create(user=user, plan=SubscriptionPlan.objects.get(slug=plan_slug), duration_days=days,
                                       amount=Decimal('2500'), status=Subscription.PAID, paid_at=now,
                                       starts_at=now, expires_at=now + timedelta(days=days))


@override_settings(BPAY_API_URL='https://bpay.test', BPAY_EMAIL='dev@memoai.test', BPAY_PASSWORD='secret',
                   BPAY_CLIENT_REF='CL-42', BPAY_NOTIFY_SECRET='notif-secret', FRONTEND_URL='http://localhost:5173')
class SubscriptionTests(APITestCase):
    def setUp(self):
        self.user = make_user('etu@test.com')
        self.client.force_authenticate(self.user)

    def pay(self, slug='trimestriel', *responses):
        body = {'operator': 'orange', 'phone': '76 12 34 56'}
        with FakeBPay(*(responses or [(201, created())])) as api:
            res = self.client.post(f'/abonnements/formules/{slug}/souscrire/', body, format='json')
        return res, api

    def verify(self, *responses):
        sub = Subscription.objects.latest('id')
        with FakeBPay(*responses):
            return self.client.post(f'/abonnements/paiements/{sub.id}/verifier/')

    def test_three_plans_are_offered(self):
        res = self.client.get('/abonnements/formules/')
        self.assertEqual([(p['slug'], p['duration_days'], p['price']) for p in res.data],
                         [('mensuel', 30, '2500.00'), ('trimestriel', 90, '6000.00'), ('annuel', 365, '15000.00')])
        self.assertTrue(res.data[1]['is_featured'])
        self.assertEqual(res.data[2]['monthly_price'], '1233')

    def test_new_student_has_no_subscription(self):
        res = self.client.get('/abonnements/mon-abonnement/')
        self.assertEqual(res.data, {'required': True, 'active': False, 'subscription': None})

    def test_staff_never_needs_a_subscription(self):
        self.client.force_authenticate(make_user('enc@test.com', role='SUPERVISOR'))
        self.assertEqual(self.client.get('/abonnements/mon-abonnement/').data['active'], True)

    def test_payment_then_confirmation_activates_subscription(self):
        res, api = self.pay()
        self.assertEqual(res.status_code, 201, res.data)
        sub = Subscription.objects.get()
        self.assertEqual(api.calls[0][2]['json']['amount'], 6000)
        self.assertEqual(api.calls[0][2]['json']['merchant_transaction_id'], f'MEMOAI-ABO-{sub.id}')
        self.assertEqual(api.calls[0][2]['json']['success_url'], f'http://localhost:5173/abonnement?achat={sub.id}')
        self.assertFalse(has_active_subscription(self.user))

        res = self.verify((200, state('SUCCESS')))
        self.assertEqual(res.data['status'], 'PAID')
        sub.refresh_from_db()
        self.assertAlmostEqual(sub.expires_at - sub.starts_at, timedelta(days=90), delta=timedelta(seconds=1))
        self.assertTrue(has_active_subscription(self.user))
        self.assertTrue(Notification.objects.filter(recipient=self.user, verb='Abonnement Trimestriel activé').exists())
        mine = self.client.get('/abonnements/mon-abonnement/').data
        self.assertEqual((mine['active'], mine['subscription']['plan_name']), (True, 'Trimestriel'))

    def test_renewal_extends_current_subscription(self):
        current = subscribe(self.user)
        self.pay('mensuel')
        self.verify((200, state('SUCCESS')))
        renewal = Subscription.objects.latest('id')
        self.assertEqual(renewal.starts_at, current.expires_at)
        self.assertEqual(renewal.expires_at, current.expires_at + timedelta(days=30))

    def test_failed_payment_gives_nothing(self):
        self.pay()
        self.assertEqual(self.verify((200, state('FAILED'))).data['status'], 'FAILED')
        self.assertFalse(has_active_subscription(self.user))

    def test_expired_subscription_is_not_active(self):
        sub = subscribe(self.user)
        sub.expires_at = timezone.now() - timedelta(minutes=1)
        sub.save()
        self.assertFalse(has_active_subscription(self.user))

    def test_promo_price_is_charged(self):
        SubscriptionPlan.objects.filter(slug='trimestriel').update(promo_price=Decimal('4500'))
        _, api = self.pay()
        self.assertEqual(api.calls[0][2]['json']['amount'], 4500)

    def test_webhook_confirms_subscription(self):
        self.pay()
        with FakeBPay((200, state('SUCCESS'))):
            res = self.client.post('/modeles/webhook/bpay/notif-secret/', {'pay_token': TOKEN}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertTrue(has_active_subscription(self.user))

    def test_only_students_subscribe(self):
        self.client.force_authenticate(make_user('admin@test.com', role='ADMIN'))
        res, api = self.pay()
        self.assertEqual(res.status_code, 403)
        self.assertEqual(api.calls, [])

    def test_templates_are_free_for_subscribers(self):
        template = MemoirTemplate.objects.get(slug='master-agronomie-environnement')
        self.assertFalse(template.is_owned_by(self.user))
        subscribe(self.user)
        self.assertTrue(template.is_owned_by(self.user))
        res = self.client.get('/modeles/')
        self.assertTrue(all(t['owned'] for t in res.data))

    def test_memoir_creation_requires_subscription(self):
        data = {'title': 'Mobile money', 'theme': 'Mobile money au Mali', 'level': 'MASTER'}
        res = self.client.post('/projects/projects/', data, format='json')
        self.assertEqual(res.status_code, 402)
        self.assertEqual(res.data['detail'].code, 'subscription_required')
        subscribe(self.user)
        self.assertEqual(self.client.post('/projects/projects/', data, format='json').status_code, 201)


class AdminSubscriptionPlanTests(APITestCase):
    def setUp(self):
        self.client.force_authenticate(make_user('admin@test.com', role='ADMIN'))

    def test_admin_changes_price_and_promo(self):
        res = self.client.patch('/abonnements/admin/formules/mensuel/',
                                {'price': '3000', 'promo_price': '2000', 'promo_until': None}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((res.data['current_price'], res.data['on_promo']), ('2000.00', True))
        listed = self.client.get('/abonnements/admin/formules/').data
        self.assertEqual(listed[0]['subscribers'], 0)

    def test_invalid_prices_are_refused(self):
        for body in ({'price': '150'}, {'price': '2500.5'}, {'promo_price': '2500'}, {'promo_price': '100'},
                     {'duration_days': 0}, {'name': ' '}):
            res = self.client.patch('/abonnements/admin/formules/mensuel/', body, format='json')
            self.assertEqual(res.status_code, 400, body)
        self.assertEqual(SubscriptionPlan.objects.get(slug='mensuel').price, Decimal('2500'))

    def test_students_cannot_change_prices(self):
        self.client.force_authenticate(make_user('etu@test.com'))
        self.assertEqual(self.client.patch('/abonnements/admin/formules/mensuel/', {'price': '200'}, format='json').status_code, 403)
