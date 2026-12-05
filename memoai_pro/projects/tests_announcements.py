"""Tests de la vue administrateur des mémoires et des annonces (validation, effacement des brouillons)."""
from datetime import timedelta

from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from notifications.models import Notification
from .models import Project
from .tests import make_user

URL = '/projects/admin/memoires/'


class AdminProjectsTests(APITestCase):
    def setUp(self):
        self.admin = make_user('admin@test.com', 'ADMIN')
        self.student = make_user('etu@test.com', 'STUDENT')
        self.staff, self.client = APIClient(), APIClient()
        self.staff.force_authenticate(self.admin)
        self.client.force_authenticate(self.student)
        self.draft = Project.objects.create(user=self.student, title='Brouillon', status='DRAFT')
        self.review = Project.objects.create(user=self.student, title='En relecture', status='REVIEW')

    def announce(self, action, ids, client=None, **extra):
        return (client or self.staff).post(f'{URL}annonce/', {'action': action, 'project_ids': ids, **extra}, format='json')

    def test_admin_sees_every_memoir_with_author(self):
        other = make_user('autre@test.com', 'STUDENT')
        Project.objects.create(user=other, title='Autre mémoire')
        data = self.staff.get(URL).data
        self.assertEqual(len(data), 3)
        self.assertEqual({d['author_email'] for d in data}, {'etu@test.com', 'autre@test.com'})
        self.assertEqual([d['title'] for d in self.staff.get(URL, {'status': 'DRAFT'}).data].count('Brouillon'), 1)
        self.assertEqual([d['title'] for d in self.staff.get(URL, {'search': 'autre@'}).data], ['Autre mémoire'])

    def test_only_admin(self):
        for client in (self.client, APIClient()):
            self.assertIn(client.get(URL).status_code, (401, 403))
            self.assertIn(self.announce('validation', [self.review.id], client=client).status_code, (401, 403))
        self.review.refresh_from_db()
        self.assertEqual(self.review.status, 'REVIEW')

    def test_validation_announcement(self):
        res = self.announce('validation', [self.review.id], message='Bravo pour votre travail.')
        self.assertEqual(res.data, {'done': [self.review.id], 'skipped': []})
        self.review.refresh_from_db()
        self.assertEqual(self.review.status, 'VALIDATED')
        self.assertIsNotNone(self.review.validated_at)
        n = Notification.objects.get(recipient=self.student)
        self.assertEqual((n.target_type, n.target_id), ('project', self.review.id))
        self.assertIn('Bravo pour votre travail.', n.description)
        self.assertEqual(mail.outbox[0].to, ['etu@test.com'])
        # Déjà validé : ignoré
        self.assertEqual(self.announce('validation', [self.review.id]).data['skipped'], [self.review.id])

    def test_draft_deleted_after_24h_unless_worked_on(self):
        worked = Project.objects.create(user=self.student, title='Repris', status='DRAFT')
        res = self.announce('effacement', [self.draft.id, worked.id, self.review.id])
        self.assertEqual(res.data, {'done': [self.draft.id, worked.id], 'skipped': [self.review.id]})
        self.draft.refresh_from_db()
        self.assertAlmostEqual(self.draft.deletion_due_at, timezone.now() + timedelta(hours=24), delta=timedelta(minutes=1))
        self.assertIn('24 heures', Notification.objects.filter(recipient=self.student).first().description)
        # L'étudiant voit l'échéance sur son mémoire ; il ne peut pas l'effacer lui-même.
        mine = {p['id']: p for p in self.client.get('/projects/projects/', {'scope': 'mine'}).data}
        self.assertIsNotNone(mine[self.draft.id]['deletion_due_at'])
        self.client.patch(f'/projects/projects/{self.draft.id}/', {'deletion_due_at': None}, format='json')
        self.draft.refresh_from_db()
        self.assertIsNotNone(self.draft.deletion_due_at)
        # L'étudiant reprend « Repris » ; 24 h passent.
        Project.objects.filter(pk=worked.pk).update(status='IN_PROGRESS')
        Project.objects.filter(pk__in=[self.draft.pk, worked.pk]).update(deletion_due_at=timezone.now() - timedelta(minutes=1))
        ids = [p['id'] for p in self.client.get('/projects/projects/', {'scope': 'mine'}).data]
        self.assertNotIn(self.draft.id, ids)  # dans la corbeille
        self.assertIn(worked.id, ids)
        self.assertIsNotNone(Project.all_objects.get(pk=self.draft.pk).deleted_at)
        self.assertIsNone(Project.objects.get(pk=worked.pk).deletion_due_at)
        trash = self.client.get('/projects/trash/').data['items']
        self.assertIn(self.draft.id, [i['id'] for i in trash if i['kind'] == 'project'])  # restaurable 30 jours
        self.assertTrue(Notification.objects.filter(recipient=self.student, verb__startswith='Brouillon effacé').exists())

    def test_admin_list_also_applies_due_deletions_and_cancel(self):
        self.announce('effacement', [self.draft.id])
        self.assertEqual(self.announce('annuler_effacement', [self.draft.id]).data['done'], [self.draft.id])
        self.draft.refresh_from_db()
        self.assertIsNone(self.draft.deletion_due_at)
        self.announce('effacement', [self.draft.id])
        Project.objects.filter(pk=self.draft.pk).update(deletion_due_at=timezone.now() - timedelta(seconds=1))
        self.assertNotIn(self.draft.id, [d['id'] for d in self.staff.get(URL).data])

    def test_invalid_requests(self):
        for body in ({'action': 'supprimer', 'project_ids': [self.draft.id]}, {'action': 'validation', 'project_ids': []},
                     {'action': 'validation', 'project_ids': 'tous'}, {'action': 'validation', 'project_ids': ['x']}):
            self.assertEqual(self.staff.post(f'{URL}annonce/', body, format='json').status_code, 400, body)

    def test_writing_in_the_draft_saves_it(self):
        from .models import Chapter
        self.announce('effacement', [self.draft.id])
        chapter = Chapter.objects.create(project=self.draft, title='Introduction', order=1)
        self.client.patch(f'/projects/chapters/{chapter.id}/', {'content': 'Mon introduction.'}, format='json')
        self.draft.refresh_from_db()
        self.assertEqual((self.draft.status, self.draft.deletion_due_at), ('IN_PROGRESS', None))
