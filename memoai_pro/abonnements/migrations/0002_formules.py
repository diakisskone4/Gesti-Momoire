from decimal import Decimal

from django.db import migrations

COMMON = [
    'Tous les modèles de mémoire gratuits',
    "Plan généré par l'IA à partir de votre thème",
    "Rédaction des chapitres avec l'IA",
    'Mémoires illimités et sauvegarde en ligne',
    'Relecture et validation par votre encadreur',
]

PLANS = [
    {'slug': 'mensuel', 'name': 'Mensuel', 'tagline': 'Pour démarrer ou finaliser rapidement votre mémoire.',
     'duration_days': 30, 'price': Decimal('2500'), 'order': 1, 'is_featured': False, 'features': COMMON},
    {'slug': 'trimestriel', 'name': 'Trimestriel', 'tagline': 'Le temps de rédiger sereinement, du plan à la soutenance.',
     'duration_days': 90, 'price': Decimal('6000'), 'order': 2, 'is_featured': True,
     'features': COMMON + ['Économisez 1 500 FCFA par rapport au mensuel']},
    {'slug': 'annuel', 'name': 'Annuel', 'tagline': "Toute l'année universitaire, sans vous soucier de l'échéance.",
     'duration_days': 365, 'price': Decimal('15000'), 'order': 3, 'is_featured': False,
     'features': COMMON + ['Le meilleur prix : moins de 1 250 FCFA par mois']},
]


def create_plans(apps, schema_editor):
    Plan = apps.get_model('abonnements', 'SubscriptionPlan')
    for data in PLANS:
        Plan.objects.get_or_create(slug=data['slug'], defaults=data)


class Migration(migrations.Migration):
    dependencies = [('abonnements', '0001_initial')]
    operations = [migrations.RunPython(create_plans, migrations.RunPython.noop)]
