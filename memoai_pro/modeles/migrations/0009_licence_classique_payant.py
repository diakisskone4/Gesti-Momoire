from decimal import Decimal

from django.db import migrations

SLUG = 'licence-classique'
GIFT = 'offert'  # achat à 0 FCFA : le modèle était gratuit quand l'étudiant l'a utilisé


def make_paid(apps, schema_editor):
    """« Mémoire de Licence — Classique » redevient payant, au prix des autres modèles.
    Les étudiants qui l'utilisent déjà dans un mémoire le gardent (achat « offert ») : leurs
    exports conservent la page de garde."""
    from django.conf import settings
    Template = apps.get_model('modeles', 'MemoirTemplate')
    Purchase = apps.get_model('modeles', 'TemplatePurchase')
    Project = apps.get_model('projects', 'Project')
    template = Template.objects.filter(slug=SLUG).first()
    if template is None:
        return
    users = set(Project.objects.filter(template=template).values_list('user_id', flat=True))
    already = set(Purchase.objects.filter(template=template, status='PAID').values_list('user_id', flat=True))
    Purchase.objects.bulk_create([
        Purchase(user_id=user_id, template=template, status='PAID', amount=Decimal('0'), currency=template.currency,
                 provider=GIFT, amount_charged=Decimal('0'))
        for user_id in users - already])
    Template.objects.filter(pk=template.pk).update(price=Decimal(settings.MODELE_PRICE))


def make_free(apps, schema_editor):
    Template = apps.get_model('modeles', 'MemoirTemplate')
    apps.get_model('modeles', 'TemplatePurchase').objects.filter(template__slug=SLUG, provider=GIFT).delete()
    Template.objects.filter(slug=SLUG).update(price=Decimal('0'))


class Migration(migrations.Migration):
    dependencies = [('modeles', '0008_bpay'), ('projects', '0007_trash')]
    operations = [migrations.RunPython(make_paid, make_free)]
