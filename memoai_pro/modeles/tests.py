"""Tests des modèles de mémoire et du paiement B-Pay (API simulée : aucun appel réel)."""
import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from projects.models import Chapter, Project
from users.models import User
from .covers import cover_data, render_cover_html
from .models import MemoirTemplate, TemplatePurchase

PASSWORD = 'Motdepasse-Solide-2026'
TOKEN = '89771141161615718121'
LOGIN = {'status': 'success', 'authorisation': {'token': 'jwt-1', 'type': 'bearer'}}


def created(status='INITIATED', url=''):
    return {'status': 201, 'data': {'payment_method': 'ML_PM_OM', 'status': status, 'pay_token': TOKEN,
                                    'amount': 5000, 'payment_url': url}}


def state(value):
    return {'status': 200, 'statut': value, 'message': f'Your transaction is {value}'}


def make_user(email, role='STUDENT'):
    return User.objects.create_user(email, PASSWORD, first_name='Awa', last_name='Diallo', role=role)


def fake_response(status, body):
    resp = mock.Mock(status_code=status, text=json.dumps(body))
    resp.json.return_value = body
    return resp


class FakeBPay:
    """Remplace l'API B-Pay : connexion, puis réponses successives aux appels de paiement."""

    def __init__(self, *responses, login=(200, LOGIN)):
        self.login, self.responses, self.calls, self.logins = login, list(responses), [], 0

    def post(self, url, **kwargs):  # requests.post : connexion
        self.logins += 1
        return fake_response(*self.login)

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return fake_response(*self.responses.pop(0))

    def __enter__(self):
        cache.clear()
        self.patches = [mock.patch('modeles.bpay.requests.post', side_effect=self.post),
                        mock.patch('modeles.bpay.requests.request', side_effect=self.request)]
        for patch in self.patches:
            patch.start()
        return self

    def __exit__(self, *exc):
        for patch in self.patches:
            patch.stop()


@override_settings(BPAY_API_URL='https://bpay.test', BPAY_EMAIL='dev@memoai.test', BPAY_PASSWORD='secret',
                   BPAY_CLIENT_REF='CL-42', BPAY_NOTIFY_SECRET='notif-secret', FRONTEND_URL='http://localhost:5173')
class TemplatePurchaseTests(APITestCase):
    def setUp(self):
        self.user = make_user('etu@test.com')
        # Modèle payant (tous les modèles du catalogue sont payants).
        self.template = MemoirTemplate.objects.get(slug='master-agronomie-environnement')
        self.client.force_authenticate(self.user)

    def purchase(self, *responses, **data):
        body = {'operator': 'orange', 'phone': '+223 76 12 34 56', **data}
        with FakeBPay(*(responses or [(201, created())])) as api:
            res = self.client.post(f'/modeles/{self.template.slug}/purchase/', body, format='json')
        return res, api

    def verify(self, *responses):
        purchase = TemplatePurchase.objects.latest('id')
        with FakeBPay(*responses) as api:
            res = self.client.post(f'/modeles/achats/{purchase.id}/verify/')
        return res, api

    def test_catalog_all_templates_at_5000_xof(self):
        res = self.client.get('/modeles/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.data), 14)
        prices = {t['slug']: (t['price'], t['currency'], t['is_free']) for t in res.data}
        self.assertEqual(set(prices.values()), {('5000.00', 'XOF', False)})
        self.assertEqual(len({t['cover_style'] for t in res.data}), 6)
        # Plan complet (conseils) réservé aux acheteurs ; titres visibles par tous.
        paid = next(t for t in res.data if not t['is_free'])
        self.assertIsNone(paid['structure'])
        self.assertTrue(paid['outline'])

    def test_free_template_is_available_to_everyone_without_payment(self):
        from projects.models import Project
        free = MemoirTemplate.objects.get(slug='licence-classique')
        MemoirTemplate.objects.filter(pk=free.pk).update(price=0)  # un modèle à 0 FCFA reste utilisable sans payer
        data = next(t for t in self.client.get('/modeles/').data if t['slug'] == free.slug)
        self.assertTrue(data['owned'])
        self.assertTrue(data['structure'])  # conseils détaillés débloqués
        self.assertNotIn('APERÇU', self.client.get(f'/modeles/{free.slug}/cover/').data['html'])
        # Rien à payer : aucun paiement n'est lancé.
        with FakeBPay() as api:
            res = self.client.post(f'/modeles/{free.slug}/purchase/', {'operator': 'orange', 'phone': '76123456'})
        self.assertEqual(res.status_code, 400)
        self.assertEqual((api.calls, api.logins), ([], 0))
        self.assertFalse(TemplatePurchase.objects.exists())
        # Application directe à un mémoire.
        project = Project.objects.create(user=self.user, title='Mémoire', theme='Thème', desired_pages=40)
        res = self.client.post(f'/modeles/{free.slug}/apply/', {'project_id': project.id})
        self.assertEqual(res.status_code, 200)
        self.assertGreater(res.data['chapters_created'], 0)

    def test_licence_classique_becomes_paid_but_current_users_keep_it(self):
        import importlib
        from django.apps import apps
        from projects.models import Project
        migration = importlib.import_module('modeles.migrations.0009_licence_classique_payant')
        classique = MemoirTemplate.objects.get(slug='licence-classique')
        self.assertFalse(classique.is_free)
        self.assertFalse(classique.is_owned_by(self.user))
        # Étudiant qui l'utilisait quand il était gratuit : il le garde (achat « offert »).
        MemoirTemplate.objects.filter(pk=classique.pk).update(price=0)
        Project.objects.create(user=self.user, title='Mémoire', template=classique)
        migration.make_paid(apps, None)
        migration.make_paid(apps, None)  # sans doublon
        classique.refresh_from_db()
        self.assertEqual(classique.price, Decimal('5000'))
        self.assertTrue(classique.is_owned_by(self.user))
        self.assertEqual(TemplatePurchase.objects.filter(user=self.user, provider='offert').count(), 1)
        self.assertFalse(classique.is_owned_by(make_user('nouveau@test.com')))

    def test_cover_preview_is_watermarked_until_purchased(self):
        res = self.client.get(f'/modeles/{self.template.slug}/cover/')
        self.assertIn('APERÇU', res.data['html'])
        self.assertIn('République du Mali', res.data['html'])

    def test_purchase_sends_payment_request(self):
        res, api = self.purchase(otp='1234')
        self.assertEqual((res.status_code, res.data['status'], res.data['checkout_url']), (201, 'PENDING', ''))
        method, url, kwargs = api.calls[0]
        self.assertEqual((method, url), ('POST', 'https://bpay.test/api/v1/paiement'))
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer jwt-1')
        purchase = TemplatePurchase.objects.get()
        self.assertEqual(kwargs['json'], {
            'currency': 'XOF', 'payment_method': 'ML_PM_OM', 'merchant_transaction_id': f'MEMOAI-{purchase.id}',
            'amount': 5000, 'telephone': '76123456', 'otp_code': '1234', 'refercence_cl': 'CL-42',
            'success_url': f'http://localhost:5173/modeles?achat={purchase.id}',
            'failed_url': f'http://localhost:5173/modeles?achat={purchase.id}',
            'notify_url': 'http://testserver/modeles/webhook/bpay/notif-secret/'})
        self.assertEqual((purchase.provider, purchase.operator, purchase.payer_phone, purchase.checkout_session_id),
                         ('bpay', 'orange', '76123456', TOKEN))

    def test_each_operator_uses_its_collection_method_never_cashin(self):
        for operator, method in (('orange', 'ML_PM_OM'), ('moov', 'ML_PM_MOOV'), ('wave', 'ML_PM_WAVE')):
            TemplatePurchase.objects.all().delete()
            _, api = self.purchase(operator=operator)
            self.assertEqual(api.calls[-1][2]['json']['payment_method'], method)
            self.assertNotIn('otp_code', api.calls[-1][2]['json'])
            self.assertFalse(any('cashin' in call[1] for call in api.calls))

    def test_wave_returns_payment_page(self):
        res, _ = self.purchase((201, created(url='https://pay.wave.com/c/cos-1')), operator='wave')
        self.assertEqual(res.data['checkout_url'], 'https://pay.wave.com/c/cos-1')
        TemplatePurchase.objects.update(created_at=timezone.now() - timedelta(minutes=20))
        self.assertEqual(self.client.get('/modeles/achats/').data[0]['checkout_url'], '')  # page expirée

    def test_invalid_requests_send_nothing(self):
        for data in ({'operator': 'cashin'}, {'operator': 'ML_CASHIN_OM'}, {'phone': '123'}, {'phone': ''},
                     {'otp': '12'}):
            res, api = self.purchase(**data)
            self.assertEqual(res.status_code, 400, data)
            self.assertEqual(api.calls, [], data)
        self.assertFalse(TemplatePurchase.objects.exists())

    def test_payment_closed_without_configuration(self):
        with override_settings(BPAY_CLIENT_REF=''):
            res, api = self.purchase()
            self.assertEqual(res.status_code, 503)
            self.assertFalse(self.client.get('/modeles/paiement/').data['enabled'])
        self.assertEqual(api.calls, [])
        self.assertTrue(self.client.get('/modeles/paiement/').data['enabled'])

    def test_refused_payment_and_errors(self):
        res, _ = self.purchase((201, created(status='FAILED')))
        self.assertEqual(res.status_code, 400)
        self.assertEqual(TemplatePurchase.objects.get().status, 'FAILED')
        with FakeBPay(login=(401, {'message': 'Unauthorized'})):
            res = self.client.post(f'/modeles/{self.template.slug}/purchase/', {'operator': 'moov', 'phone': '76123456'})
        self.assertEqual(res.status_code, 503)  # identifiants refusés

    def test_token_is_reused_then_renewed_when_expired(self):
        with FakeBPay((201, created()), (401, {'message': 'Token expired'}), (200, state('PENDING'))) as api:
            self.client.post(f'/modeles/{self.template.slug}/purchase/', {'operator': 'moov', 'phone': '76123456'})
            self.client.post(f'/modeles/achats/{TemplatePurchase.objects.get().id}/verify/')
        self.assertEqual(api.logins, 2)
        self.assertEqual(api.calls[-1][:2], ('GET', f'https://bpay.test/api/v1/check-status/{TOKEN}'))

    def test_verify_marks_paid_only_on_success(self):
        self.purchase()
        for value in ('INITIATED', 'PENDING'):
            self.assertEqual(self.verify((200, state(value)))[0].data['status'], 'PENDING')
        self.assertFalse(self.template.is_owned_by(self.user))
        res, _ = self.verify((200, state('SUCCESS')))
        self.assertEqual(res.data['status'], 'PAID')
        self.assertTrue(self.template.is_owned_by(self.user))
        _, api = self.verify()
        self.assertEqual(api.calls, [])  # déjà payé : plus aucun appel

    def test_failed_then_late_success_is_recorded(self):
        self.purchase()
        res, _ = self.verify((200, state('FAILED')))
        self.assertEqual(res.data['status'], 'FAILED')
        self.assertTrue(res.data['failure_reason'])
        self.assertEqual(self.verify((200, state('SUCCESS')))[0].data['status'], 'PAID')

    def test_abandoned_payment_is_cancelled(self):
        self.purchase()
        TemplatePurchase.objects.update(created_at=timezone.now() - timedelta(hours=3))
        self.assertEqual(self.verify((200, state('PENDING')))[0].data['status'], 'CANCELLED')

    def test_new_attempt_checks_previous_one_first(self):
        self.purchase()
        res, api = self.purchase((200, state('SUCCESS')))
        self.assertEqual((res.status_code, res.data['status']), (200, 'PAID'))
        self.assertEqual(len(api.calls), 1)  # aucun second paiement lancé
        self.assertEqual(TemplatePurchase.objects.count(), 1)
        self.assertEqual(self.purchase()[0].status_code, 400)  # modèle déjà acheté

    def test_old_providers_are_never_called(self):
        old = TemplatePurchase.objects.create(user=self.user, template=self.template, amount=5000, provider='jemeni',
                                              checkout_session_id='tx-1', checkout_url='https://jemeni.net/pay/x')
        _, api = self.verify()
        self.assertEqual(api.calls, [])
        self.assertEqual(self.client.get('/modeles/achats/').data[0]['checkout_url'], '')
        TemplatePurchase.objects.filter(pk=old.pk).update(status='PAID', provider='jemeni_test')
        self.assertFalse(self.template.is_owned_by(self.user))  # paiement simulé
        TemplatePurchase.objects.filter(pk=old.pk).update(provider='mobile_money')
        self.assertTrue(self.template.is_owned_by(self.user))

    def test_cannot_verify_someone_elses_purchase(self):
        self.purchase()
        self.client.force_authenticate(make_user('autre@test.com'))
        purchase = TemplatePurchase.objects.get()
        self.assertEqual(self.client.post(f'/modeles/achats/{purchase.id}/verify/').status_code, 404)

    def test_apply_requires_purchase_then_creates_plan(self):
        project = Project.objects.create(user=self.user, title='Mon mémoire', level='LICENCE')
        res = self.client.post(f'/modeles/{self.template.slug}/apply/', {'project_id': project.id})
        self.assertEqual(res.status_code, 402)

        TemplatePurchase.objects.create(user=self.user, template=self.template, amount=5000, status='PAID')
        res = self.client.post(f'/modeles/{self.template.slug}/apply/', {'project_id': project.id})
        self.assertEqual(res.status_code, 200)
        project.refresh_from_db()
        self.assertEqual(project.template, self.template)
        self.assertEqual(project.status, 'IN_PROGRESS')
        self.assertTrue(Chapter.objects.filter(project=project, title='Introduction générale').exists())
        self.assertTrue(Chapter.objects.filter(project=project, parent__isnull=False, content__contains='Conseil').exists())

    def test_template_cannot_be_set_without_paying(self):
        project = Project.objects.create(user=self.user, title='M')
        self.client.patch(f'/projects/projects/{project.id}/', {'template': self.template.id})
        project.refresh_from_db()
        self.assertIsNone(project.template)

    def test_export_includes_cover_of_purchased_template(self):
        TemplatePurchase.objects.create(user=self.user, template=self.template, amount=5000, status='PAID')
        project = Project.objects.create(user=self.user, title='Mémoire avec garde', university='USTTB',
                                         template=self.template)
        res = self.client.post(f'/projects/projects/{project.id}/export/', {'format': 'html'}, format='json')
        body = res.content.decode()
        self.assertIn('class="page"', body)
        self.assertIn('Présenté par', body)
        self.assertNotIn('APERÇU', body)
        for fmt in ('pdf', 'docx'):
            res = self.client.post(f'/projects/projects/{project.id}/export/', {'format': fmt}, format='json')
            self.assertEqual(res.status_code, 200, fmt)

    def test_word_and_pdf_use_the_template_cover_design(self):
        """Word et PDF reprennent la page de garde du modèle (même design que l'aperçu), pour les 6 styles."""
        from io import BytesIO

        from docx import Document
        from PyPDF2 import PdfReader
        TemplatePurchase.objects.create(user=self.user, template=self.template, amount=5000, status='PAID')
        project = Project.objects.create(user=self.user, title="Gestion de l'eau à Kayes", university='USTTB',
                                         academic_year='2025-2026', city='Bamako', template=self.template)
        Chapter.objects.create(project=project, title='Introduction générale', type='chapter', order=1, content='Texte.')

        def export(fmt):
            res = self.client.post(f'/projects/projects/{project.id}/export/', {'format': fmt}, format='json')
            self.assertEqual(res.status_code, 200)
            return b''.join(res.streaming_content) if hasattr(res, 'streaming_content') else res.content

        for style in ('classique', 'moderne', 'elegant', 'these', 'minimaliste', 'institutionnel'):
            self.template.cover_style = style
            self.template.accent_color = '#7c2d12'
            self.template.save()
            with self.subTest(style=style):
                doc = Document(BytesIO(export('docx')))
                cover_xml = doc.sections[0]._sectPr.xml
                body = doc.element.body.xml
                first_section_text = []
                for block in doc.element.body.iterchildren():
                    first_section_text.append(''.join(block.itertext()))
                    if block.find('.//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}sectPr') is not None:
                        break
                cover_text = ' '.join(first_section_text)
                self.assertIn("GESTION DE L'EAU À KAYES", cover_text.upper())  # l'élégant l'affiche en petites capitales
                self.assertIn('PRÉSENTÉ PAR', cover_text)
                self.assertIn('Année universitaire 2025-2026', cover_text)
                self.assertIn('7C2D12', body)  # couleur du modèle
                if style == 'elegant':
                    self.assertIn('w:pgBorders', cover_xml)  # double cadre de page
                self.assertNotIn('PAGE', doc.sections[0].footer._element.xml)  # garde non numérotée

                first_page = PdfReader(BytesIO(export('pdf'))).pages[0].extract_text()
                self.assertIn('PRÉSENTÉ PAR', first_page)
                self.assertIn('KAYES', first_page.upper())

    def test_notification_triggers_verification(self):
        self.purchase()
        url = '/modeles/webhook/bpay/notif-secret/'
        with FakeBPay((200, state('SUCCESS'))) as api:
            self.assertEqual(self.client.post('/modeles/webhook/bpay/mauvais/', {'pay_token': TOKEN}, format='json').status_code, 404)
            self.assertEqual(api.calls, [])
            # Le contenu n'est pas cru (« SUCCESS » annoncé) : seul le statut de l'API compte.
            res = self.client.post(url, {'data': {'pay_token': TOKEN, 'status': 'SUCCESS'}}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(api.calls[0][:2], ('GET', f'https://bpay.test/api/v1/check-status/{TOKEN}'))
        self.assertEqual(TemplatePurchase.objects.get().status, 'PAID')
        with FakeBPay() as api:
            self.client.post(url, {'merchant_transaction_id': f'MEMOAI-{TemplatePurchase.objects.get().id}'}, format='json')
        self.assertEqual(api.calls, [])  # déjà payé
        with override_settings(BPAY_NOTIFY_SECRET=''):
            self.assertEqual(self.client.post('/modeles/webhook/bpay/x/', {}, format='json').status_code, 404)


class CoverRenderingTests(APITestCase):
    def test_every_style_renders_and_escapes(self):
        for template in MemoirTemplate.objects.all():
            data = cover_data(template)
            data['title'] = '<script>alert(1)</script>'
            html = render_cover_html(template, data)
            self.assertIn('&lt;script&gt;', html, template.slug)
            self.assertNotIn('<script>', html, template.slug)
