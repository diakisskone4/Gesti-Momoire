"""Tests de la bibliothèque : envoi par l'administrateur, accès réservé aux étudiants, achat B-Pay, téléchargement."""
import base64
import hashlib
from decimal import Decimal
from unittest import mock

from django.test import override_settings
from rest_framework.test import APIClient, APITestCase

from modeles.tests import TOKEN, FakeBPay, created, make_user, state
from notifications.models import Notification
from .models import LibraryChunk, LibraryItem, LibraryPurchase
from .views import CHUNK_SIZE

PDF = b'%PDF-1.7\n' + bytes(range(256)) * 20000  # ~5 Mo : 3 morceaux


def b64(data):
    return base64.b64encode(data).decode()


@override_settings(BPAY_API_URL='https://bpay.test', BPAY_EMAIL='dev@memoai.test', BPAY_PASSWORD='secret',
                   BPAY_CLIENT_REF='CL-42', BPAY_NOTIFY_SECRET='notif-secret', FRONTEND_URL='http://localhost:5173')
class LibraryTests(APITestCase):
    def setUp(self):
        self.admin, self.student = make_user('admin@test.com', role='ADMIN'), make_user('etu@test.com')
        self.staff, self.client = APIClient(), APIClient()
        self.staff.force_authenticate(self.admin)
        self.client.force_authenticate(self.student)

    def upload(self, content=PDF, name='Guide de méthodologie.pdf', publish=True, **extra):
        res = self.staff.post('/bibliotheque/admin/', {'title': 'Guide de méthodologie', 'description': 'Pas à pas',
                                                      'file_name': name, 'size': len(content), **extra}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        item_id, size = res.data['id'], res.data['chunk_size']
        for n in range(res.data['chunk_count']):
            r = self.staff.put(f'/bibliotheque/admin/{item_id}/morceaux/{n}/',
                               {'data': b64(content[n * size:(n + 1) * size])}, format='json')
            self.assertEqual(r.status_code, 200, r.data)
        return self.staff.post(f'/bibliotheque/admin/{item_id}/terminer/', {'publish': publish}, format='json'), item_id

    def buy(self, item_id, *responses, **data):
        with FakeBPay(*(responses or [(201, created())])) as api:
            res = self.client.post(f'/bibliotheque/{item_id}/acheter/', {'operator': 'orange', 'phone': '76123456', **data},
                                   format='json')
        return res, api

    def download(self, client, item_id):
        parts, n, count = [], 0, 1
        while n < count:
            r = client.get(f'/bibliotheque/{item_id}/morceaux/{n}/')
            if r.status_code != 200:
                return r.status_code
            count = int(r['X-Chunk-Count'])
            parts.append(r.content)
            n += 1
        return b''.join(parts)

    def test_admin_upload_in_chunks_then_students_see_it_at_15000(self):
        res, item_id = self.upload()
        self.assertEqual((res.status_code, res.data['is_ready'], res.data['is_published']), (200, True, True))
        item = LibraryItem.objects.get()
        self.assertEqual((item.chunk_count, item.size, item.price), (3, len(PDF), Decimal('15000')))
        self.assertEqual(item.sha256, hashlib.sha256(PDF).hexdigest())
        listed = self.client.get('/bibliotheque/').data
        self.assertEqual([(d['title'], d['price'], d['owned']) for d in listed], [('Guide de méthodologie', '15000.00', False)])
        self.assertEqual(CHUNK_SIZE, 2 * 1024 * 1024)

    def test_only_students_see_the_library(self):
        self.upload()
        for role in ('SUPERVISOR', 'CO_SUPERVISOR', 'JURY', 'ADMIN'):
            other = APIClient()
            other.force_authenticate(make_user(f'autre-{role.lower()}@test.com', role=role))
            self.assertEqual(other.get('/bibliotheque/').status_code, 403, role)
        self.assertEqual(APIClient().get('/bibliotheque/').status_code, 401)

    def test_only_admin_manages_the_library(self):
        _, item_id = self.upload()
        for path, method in (('/bibliotheque/admin/', 'get'), ('/bibliotheque/admin/', 'post'),
                             (f'/bibliotheque/admin/{item_id}/', 'patch'), (f'/bibliotheque/admin/{item_id}/', 'delete'),
                             (f'/bibliotheque/admin/{item_id}/morceaux/0/', 'get')):
            self.assertEqual(getattr(self.client, method)(path, {}, format='json').status_code, 403, path)
        self.assertTrue(LibraryItem.objects.filter(pk=item_id).exists())

    def test_unpublished_or_incomplete_documents_are_hidden(self):
        self.upload(publish=False)
        res = self.staff.post('/bibliotheque/admin/', {'title': 'Incomplet', 'file_name': 'a.pdf', 'size': 10}, format='json')
        self.assertEqual(self.staff.patch(f"/bibliotheque/admin/{res.data['id']}/", {'is_published': True},
                                          format='json').status_code, 400)
        self.assertEqual(self.client.get('/bibliotheque/').data, [])
        self.assertEqual(len(self.staff.get('/bibliotheque/admin/').data), 2)

    def test_upload_checks(self):
        for data in ({'file_name': 'virus.exe', 'size': 10}, {'file_name': 'a.pdf', 'size': 0},
                     {'file_name': 'a.pdf', 'size': 41 * 1024 * 1024}, {'file_name': 'a.pdf', 'size': 10, 'price': 100},
                     {'file_name': 'a.pdf', 'size': 10, 'title': ' '}):
            res = self.staff.post('/bibliotheque/admin/', {'title': 'T', **data}, format='json')
            self.assertEqual(res.status_code, 400, data)
        # Un faux PDF (contenu d'un autre format) est refusé à la vérification finale.
        res, item_id = self.upload(content=b'MZ' + b'\0' * 100)
        self.assertEqual(res.status_code, 400)
        self.assertFalse(LibraryItem.objects.get(pk=item_id).is_ready)
        # Morceau de mauvaise taille ou incomplet
        res = self.staff.post('/bibliotheque/admin/', {'title': 'T', 'file_name': 'b.pdf', 'size': 50}, format='json')
        bad = self.staff.put(f"/bibliotheque/admin/{res.data['id']}/morceaux/0/", {'data': b64(b'%PDF-' + b'x' * 10)}, format='json')
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.staff.post(f"/bibliotheque/admin/{res.data['id']}/terminer/").status_code, 400)

    def test_purchase_then_download_exact_file(self):
        _, item_id = self.upload()
        self.assertEqual(self.download(self.client, item_id), 403)  # pas encore acheté
        res, api = self.buy(item_id)
        self.assertEqual((res.status_code, res.data['status'], res.data['item_title']), (201, 'PENDING', 'Guide de méthodologie'))
        payload = api.calls[0][2]['json']
        purchase = LibraryPurchase.objects.get()
        self.assertEqual((payload['amount'], payload['payment_method'], payload['merchant_transaction_id']),
                         (15000, 'ML_PM_OM', f'MEMOAI-BIB-{purchase.id}'))
        self.assertEqual(payload['success_url'], f'http://localhost:5173/bibliotheque?achat={purchase.id}')
        with FakeBPay((200, state('SUCCESS'))):
            res = self.client.post(f'/bibliotheque/achats/{purchase.id}/verifier/')
        self.assertEqual(res.data['status'], 'PAID')
        self.assertTrue(Notification.objects.filter(recipient=self.student, target_type='library').exists())
        self.assertTrue(self.client.get('/bibliotheque/').data[0]['owned'])
        self.assertEqual(self.download(self.client, item_id), PDF)
        other = APIClient()
        other.force_authenticate(make_user('autre@test.com'))
        self.assertEqual(self.download(other, item_id), 403)  # un autre étudiant n'a pas payé
        self.assertEqual(self.buy(item_id)[0].status_code, 400)  # déjà acheté
        sold = self.staff.get('/bibliotheque/admin/').data[0]
        self.assertEqual((sold['sales'], sold['revenue']), (1, Decimal('15000')))

    def test_webhook_confirms_library_purchase(self):
        _, item_id = self.upload()
        self.buy(item_id)
        with FakeBPay((200, state('SUCCESS'))) as api:
            res = self.client.post('/modeles/webhook/bpay/notif-secret/', {'data': {'pay_token': TOKEN}}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(api.calls[0][:2], ('GET', f'https://bpay.test/api/v1/check-status/{TOKEN}'))
        self.assertEqual(LibraryPurchase.objects.get().status, 'PAID')

    def test_refused_payment_and_admin_cannot_delete_sold_document(self):
        _, item_id = self.upload()
        res, _ = self.buy(item_id, (201, created(status='FAILED')))
        self.assertEqual(res.status_code, 400)
        self.assertEqual(LibraryPurchase.objects.get().status, 'FAILED')
        self.assertEqual(self.download(self.client, item_id), 403)
        LibraryPurchase.objects.update(status='PAID')
        self.assertEqual(self.staff.delete(f'/bibliotheque/admin/{item_id}/').status_code, 400)
        self.staff.patch(f'/bibliotheque/admin/{item_id}/', {'is_published': False}, format='json')
        self.assertEqual(self.client.get('/bibliotheque/').data, [])  # retiré de la vente

    def test_admin_deletes_unsold_document_and_its_chunks(self):
        _, item_id = self.upload()
        self.assertEqual(self.staff.delete(f'/bibliotheque/admin/{item_id}/').status_code, 204)
        self.assertFalse(LibraryChunk.objects.exists())

    def test_price_can_be_changed_by_admin(self):
        _, item_id = self.upload()
        self.assertEqual(self.staff.patch(f'/bibliotheque/admin/{item_id}/', {'price': '20000'}, format='json').status_code, 200)
        _, api = self.buy(item_id)
        self.assertEqual(api.calls[0][2]['json']['amount'], 20000)

    def test_template_purchases_still_notify_as_before(self):
        with mock.patch('modeles.services.notify_buyer') as notify:
            from modeles.models import MemoirTemplate, TemplatePurchase
            from modeles.services import mark_paid
            t = MemoirTemplate.objects.filter(price__gt=0).first()
            p = TemplatePurchase.objects.create(user=self.student, template=t, amount=5000)
            mark_paid(p, 'x', 'y', 5000)
        self.assertEqual(notify.call_args.args[1:], (f'Achat confirmé : modèle « {t.name} »',
                                                     "Vous pouvez maintenant l'appliquer à vos mémoires.", 'template', t.id))


def png_data_url(width=600, height=800):
    from io import BytesIO

    from PIL import Image
    buffer = BytesIO()
    Image.new('RGB', (width, height), (15, 118, 110)).save(buffer, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode()


@override_settings(BPAY_API_URL='https://bpay.test', BPAY_EMAIL='dev@memoai.test', BPAY_PASSWORD='secret',
                   BPAY_CLIENT_REF='CL-42', BPAY_NOTIFY_SECRET='notif-secret')
class LibraryCoverTests(LibraryTests):
    def test_cover_uploaded_with_document_is_shown_to_students(self):
        _, item_id = self.upload(cover=png_data_url())
        url = self.client.get('/bibliotheque/').data[0]['cover_url']
        self.assertTrue(url.startswith('http://testserver/bibliotheque/couverture/'))
        res = APIClient().get(url)  # balise <img> : sans jeton de connexion
        self.assertEqual((res.status_code, res['Content-Type']), (200, 'image/png'))
        self.assertIn('immutable', res['Cache-Control'])
        self.assertEqual(self.staff.get('/bibliotheque/admin/').data[0]['cover_url'], url)
        self.assertEqual(self.client.get('/bibliotheque/').data[0]['cover_url'], url)  # adresse stable (cache)

    def test_without_cover_the_site_draws_one(self):
        self.upload()
        self.assertIsNone(self.client.get('/bibliotheque/').data[0]['cover_url'])

    def test_admin_changes_or_removes_cover_and_old_address_stops_working(self):
        _, item_id = self.upload(cover=png_data_url())
        old = self.client.get('/bibliotheque/').data[0]['cover_url']
        res = self.staff.put(f'/bibliotheque/admin/{item_id}/couverture/', {'cover': png_data_url(300, 400)}, format='json')
        new = res.data['cover_url']
        self.assertNotEqual(new, old)
        self.assertEqual(APIClient().get(old).status_code, 404)  # ancienne version
        self.assertEqual(APIClient().get(new).status_code, 200)
        self.assertEqual(self.client.put(f'/bibliotheque/admin/{item_id}/couverture/', {'cover': png_data_url()},
                                         format='json').status_code, 403)  # étudiant
        self.assertIsNone(self.staff.delete(f'/bibliotheque/admin/{item_id}/couverture/').data['cover_url'])
        self.assertEqual(APIClient().get(new).status_code, 404)

    def test_cover_addresses_cannot_be_forged_and_images_are_checked(self):
        _, item_id = self.upload()
        for token in ('abc', '1', f'{item_id}:1'):
            self.assertEqual(APIClient().get(f'/bibliotheque/couverture/{token}/').status_code, 404)
        bad = 'data:image/png;base64,' + base64.b64encode(b'<script>alert(1)</script>').decode()
        res = self.staff.put(f'/bibliotheque/admin/{item_id}/couverture/', {'cover': bad}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.staff.put(f'/bibliotheque/admin/{item_id}/couverture/', {'cover': 'pas une image'},
                                        format='json').status_code, 400)
