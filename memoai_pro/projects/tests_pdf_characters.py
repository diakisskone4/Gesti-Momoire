"""Les caractères que les polices du PDF ne savent pas dessiner ne doivent jamais devenir des carrés noirs (■)."""
from io import BytesIO

from PyPDF2 import PdfReader
from rest_framework.test import APITestCase

from .document_format import pdf_text
from .models import Chapter, Project
from .tests import make_user

# Extraits réels d'un mémoire exporté (carrés noirs signalés) : traits d'union insécables, signe moins, etc.
TEXTE = ("Comment la mise en place d'un système peut‑elle contribuer ? Coûts fixes, variables, semi‑variables, "
         "partenariats public‑privé. Sur la période 2018‑2023, la loi log‑normale et le test de "
         "Shapiro‑Wilk ; l'automatisation (β = ‑0,15, p = 0,07) ; l'écart‐type ; "
         "test de Durbin‑Watson = 1,96.​ Emoji 📈 retiré. Espace fine : ok.")


class PdfCharactersTests(APITestCase):
    def test_pdf_text_keeps_what_fonts_draw_and_replaces_the_rest(self):
        self.assertEqual(pdf_text('peut‑elle semi‐variables'), 'peut-elle semi-variables')
        self.assertEqual(pdf_text('a​b﻿c📈'), 'abc')
        # Affichables (Times, ou Symbol en secours) : conservés tels quels.
        for kept in ('β = −0,15', 'R² ≤ 0,71', '« guillemets » – tirets — …', 'œuvre, 15 000 FCFA, ±5 %', 'χ² ≈ 3'):
            self.assertEqual(pdf_text(kept), kept)
        self.assertEqual(pdf_text(''), '')
        self.assertEqual(pdf_text(None), '')

    def test_exported_pdf_has_no_black_squares(self):
        user = make_user('carres@test.com', 'STUDENT')
        self.client.force_authenticate(user)
        project = Project.objects.create(user=user, title='Gestion des dépenses d‑exploitation', desired_pages=40)
        chapter = Chapter.objects.create(project=project, title='Chapitre IV : Résultats‑discussion', type='chapter',
                                         content=TEXTE, order=1)
        Chapter.objects.create(project=project, parent=chapter, title='IV.1. Résultats', type='section',
                               content=TEXTE, order=1)
        res = self.client.post(f'/projects/projects/{project.id}/export/', {'format': 'pdf'}, format='json')
        self.assertEqual(res.status_code, 200)
        data = b''.join(res.streaming_content) if hasattr(res, 'streaming_content') else res.content
        text = ''.join(page.extract_text() for page in PdfReader(BytesIO(data)).pages)
        self.assertNotIn('■', text)
        self.assertIn('peut-elle', text)
        self.assertIn('Shapiro-Wilk', text)
