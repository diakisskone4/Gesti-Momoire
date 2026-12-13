"""Tests du panier (un seul paiement B-Pay pour plusieurs modèles) et des prix fixés par l'administrateur."""
from datetime import timedelta
from decimal import Decimal

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from .models import MemoirTemplate, TemplatePurchase
from .tests import TOKEN, FakeBPay, created, make_user, state


@override_settings(BPAY_API_URL='https://bpay.test', BPAY_EMAIL='dev@memoai.test', BPAY_PASSWORD='secret',
                   BPAY_CLIENT_REF='CL-42', BPAY_NOTIFY_SECRET='notif-secret', FRONTEND_URL='http://localhost:5173')
class CartAndPricesTests(APITestCase):
    def setUp(self):
        self.student, self.admin = make_user('etu@test.com'), make_user('admin@test.com', role='ADMIN')
        self.client.force_authenticate(self.student)
        self.staff = APIClient()
        self.staff.force_authenticate(self.admin)
        paid = list(MemoirTemplate.objects.filter(price__gt=0).order_by('order')[:3])
        self.a, self.b, self.c = paid

    def pay_cart(self, slugs, *responses):
        with FakeBPay(*(responses or [(201, created())])) as api:
            res = self.client.post('/modeles/panier/payer/', {'slugs': slugs, 'operator': 'moov', 'phone': '76123456'},
                                   format='json')
        return res, api

    # ------------------------------------------------------------ prix et promotion
    def test_promo_price_applies_until_its_end_date(self):
        MemoirTemplate.objects.filter(pk=self.a.pk).update(promo_price=3000, promo_until=timezone.now() + timedelta(days=2))
        data = next(t for t in self.client.get('/modeles/').data if t['slug'] == self.a.slug)
        self.assertEqual((data['price'], data['current_price'], data['on_promo']), ('5000.00', '3000.00', True))
        with FakeBPay((201, created())) as api:
            self.client.post(f'/modeles/{self.a.slug}/purchase/', {'operator': 'moov', 'phone': '76123456'}, format='json')
        self.assertEqual(api.calls[0][2]['json']['amount'], 3000)
        MemoirTemplate.objects.filter(pk=self.a.pk).update(promo_until=timezone.now() - timedelta(minutes=1))
        data = next(t for t in self.client.get('/modeles/').data if t['slug'] == self.a.slug)
        self.assertEqual((data['current_price'], data['on_promo']), ('5000.00', False))  # promotion terminée

    def test_admin_changes_prices_and_promotions(self):
        url = f'/modeles/admin/prix/{self.a.slug}/'
        res = self.staff.patch(url, {'price': '7500', 'promo_price': '6000'}, format='json')
        self.assertEqual((res.status_code, res.data['current_price'], res.data['on_promo']), (200, '6000.00', True))
        self.a.refresh_from_db()
        self.assertEqual((self.a.price, self.a.promo_price), (Decimal('7500'), Decimal('6000')))
        self.assertEqual(self.staff.patch(url, {'promo_price': None}, format='json').data['current_price'], '7500.00')
        for bad in ({'price': '150'}, {'price': '-5'}, {'price': '5000.5'}, {'promo_price': '8000'},
                    {'promo_price': '100'}):
            self.assertEqual(self.staff.patch(url, bad, format='json').status_code, 400, bad)
        listed = self.staff.get('/modeles/admin/prix/').data
        self.assertEqual(len(listed), MemoirTemplate.objects.count())
        self.assertIn('sales', listed[0])

    def test_only_admin_sets_prices(self):
        self.assertEqual(self.client.get('/modeles/admin/prix/').status_code, 403)
        self.assertEqual(self.client.patch(f'/modeles/admin/prix/{self.a.slug}/', {'price': '200'}, format='json').status_code, 403)
        self.a.refresh_from_db()
        self.assertEqual(self.a.price, Decimal('5000'))

    # ------------------------------------------------------------ panier
    def test_cart_is_paid_in_one_payment_and_unlocks_every_template(self):
        MemoirTemplate.objects.filter(pk=self.b.pk).update(promo_price=2500)
        res, api = self.pay_cart([self.a.slug, self.b.slug, self.a.slug])  # doublon ignoré
        self.assertEqual(res.status_code, 201)
        self.assertEqual((res.data['amount'], res.data['template_name']), ('7500.00', 'Panier : 2 modèle(s)'))
        self.assertEqual(len(api.calls), 1)  # un seul paiement
        payload = api.calls[0][2]['json']
        purchases = TemplatePurchase.objects.order_by('id')
        self.assertEqual((payload['amount'], payload['merchant_transaction_id']), (7500, f'MEMOAI-PANIER-{purchases[0].id}'))
        self.assertEqual([p.amount for p in purchases], [Decimal('5000'), Decimal('2500')])
        self.assertEqual({p.checkout_session_id for p in purchases}, {TOKEN})
        with FakeBPay((200, state('SUCCESS'))):
            res = self.client.post(f'/modeles/achats/{purchases[0].id}/verify/')
        self.assertEqual(res.data['status'], 'PAID')
        self.assertEqual(set(TemplatePurchase.objects.values_list('status', flat=True)), {'PAID'})
        self.assertTrue(self.a.is_owned_by(self.student) and self.b.is_owned_by(self.student))
        self.assertFalse(self.c.is_owned_by(self.student))

    def test_cart_notification_confirms_all_items(self):
        self.pay_cart([self.a.slug, self.c.slug])
        with FakeBPay((200, state('SUCCESS'))):
            self.client.post('/modeles/webhook/bpay/notif-secret/', {'data': {'pay_token': TOKEN}}, format='json')
        self.assertEqual(TemplatePurchase.objects.filter(status='PAID').count(), 2)

    def test_refused_cart_payment_fails_every_item(self):
        res, _ = self.pay_cart([self.a.slug, self.b.slug], (201, created(status='FAILED')))
        self.assertEqual(res.status_code, 400)
        self.assertEqual(set(TemplatePurchase.objects.values_list('status', flat=True)), {'FAILED'})
        self.pay_cart([self.a.slug, self.b.slug])
        with FakeBPay((200, state('FAILED'))):
            self.client.post(f"/modeles/achats/{TemplatePurchase.objects.filter(status='PENDING').first().id}/verify/")
        self.assertFalse(TemplatePurchase.objects.filter(status='PENDING').exists())

    def test_invalid_carts(self):
        TemplatePurchase.objects.create(user=self.student, template=self.c, amount=5000, status='PAID')
        free = MemoirTemplate.objects.filter(pk=self.b.pk)
        free.update(price=0)
        for slugs in ([], 'tout', ['inconnu'], [self.c.slug], [self.b.slug], [self.a.slug] * 0 + ['x'] * 21):
            res, api = self.pay_cart(slugs)
            self.assertEqual(res.status_code, 400, slugs)
            self.assertEqual(api.calls, [])
        other = APIClient()
        other.force_authenticate(self.admin)
        self.assertEqual(other.post('/modeles/panier/payer/', {'slugs': [self.a.slug]}, format='json').status_code, 403)
