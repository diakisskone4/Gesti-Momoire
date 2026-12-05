"""Administration des mémoires : vue de tous les mémoires et annonces aux auteurs.

GET  /projects/admin/memoires/?status=&search=     tous les mémoires (hors corbeille)
POST /projects/admin/memoires/annonce/             {action, project_ids, message?}
     action = validation        : le mémoire passe « Validé » ; l'auteur est prévenu
              effacement        : l'auteur est prévenu que son brouillon sera effacé dans 24 h
              annuler_effacement: l'effacement prévu est annulé ; l'auteur est prévenu

Un brouillon « à effacer » part dans la corbeille de son auteur (récupérable 30 jours) à l'échéance,
sauf s'il n'est plus un brouillon (l'étudiant y a travaillé). Le passage à la corbeille est fait à la
consultation des listes de mémoires (aucune tâche planifiée n'est nécessaire).
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from users.password_reset import email_configured
from users.permissions import IsAdminRole
from .models import Project
from .trash import RETENTION_DAYS, move_to_trash

logger = logging.getLogger(__name__)

DELETION_DELAY = timedelta(hours=24)
MAX_PROJECTS = 200
CAN_VALIDATE = ('DRAFT', 'IN_PROGRESS', 'REVIEW', 'COMPLETED')


def notify(project, verb, description, email_subject=None):
    """Notification dans l'application (+ email si l'envoi est configuré). Ne bloque jamais l'action."""
    try:
        from notifications.models import Notification
        Notification.objects.create(recipient=project.user, verb=verb[:100], target_type='project',
                                    target_id=project.id, description=description)
    except Exception:
        logger.warning('Notification non créée', exc_info=True)
    if email_subject and project.user.email and email_configured():
        try:
            send_mail(email_subject, f"Bonjour {project.user.first_name or ''},\n\n{description}\n\n"
                      f"{settings.FRONTEND_URL}/projects\n\nL'équipe MemoAI Pro",
                      settings.DEFAULT_FROM_EMAIL, [project.user.email], fail_silently=False)
        except Exception:
            logger.exception("Email d'annonce non envoyé")


def apply_scheduled_deletions(user=None):
    """Place dans la corbeille les brouillons dont l'échéance d'effacement est passée."""
    due = Project.objects.filter(deletion_due_at__lte=timezone.now()).select_related('user')
    if user is not None:
        due = due.filter(user=user)
    for project in due:
        Project.objects.filter(pk=project.pk).update(deletion_due_at=None)
        if project.status != 'DRAFT':
            continue  # l'étudiant y a travaillé entre-temps : rien n'est effacé
        move_to_trash(project)
        notify(project, f'Brouillon effacé : « {project.title} »',
               f'Votre brouillon « {project.title} » a été placé dans la corbeille. '
               f'Vous pouvez le restaurer pendant {RETENTION_DAYS} jours depuis « Corbeille ».')


class AdminProjectSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(source='get_status_display', read_only=True)
    author_name = serializers.SerializerMethodField()
    author_email = serializers.EmailField(source='user.email', read_only=True)
    chapters_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Project
        fields = ['id', 'title', 'theme', 'level', 'university', 'status', 'status_label', 'author_name',
                  'author_email', 'chapters_count', 'created_at', 'updated_at', 'submitted_at', 'validated_at',
                  'deletion_due_at']
        read_only_fields = fields

    def get_author_name(self, obj):
        return f'{obj.user.first_name} {obj.user.last_name}'.strip() or obj.user.email


class AdminProjectViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = AdminProjectSerializer
    permission_classes = [IsAdminRole]
    pagination_class = None

    def get_queryset(self):
        qs = (Project.objects.select_related('user')
              .annotate(chapters_count=Count('chapters', filter=Q(chapters__parent=None, chapters__deleted_at=None)))
              .order_by('-updated_at'))
        status = self.request.query_params.get('status')
        if status:
            qs = qs.filter(status=status)
        search = (self.request.query_params.get('search') or '').strip()
        if search:
            qs = qs.filter(Q(title__icontains=search) | Q(user__email__icontains=search)
                           | Q(user__first_name__icontains=search) | Q(user__last_name__icontains=search))
        return qs

    def list(self, request, *args, **kwargs):
        apply_scheduled_deletions()
        return Response(self.get_serializer(self.get_queryset()[:500], many=True).data)

    @action(detail=False, methods=['post'])
    def annonce(self, request):
        kind = request.data.get('action')
        ids = request.data.get('project_ids')
        message = str(request.data.get('message') or '').strip()[:500]
        if kind not in ('validation', 'effacement', 'annuler_effacement'):
            raise ValidationError({'error': 'Annonce inconnue.'})
        if not isinstance(ids, list) or not ids or len(ids) > MAX_PROJECTS:
            raise ValidationError({'error': f'Choisissez de 1 à {MAX_PROJECTS} mémoires.'})
        try:
            ids = [int(i) for i in ids]
        except (TypeError, ValueError):
            raise ValidationError({'error': 'Liste de mémoires invalide.'})
        extra = f'\n\nMessage de l’administration : {message}' if message else ''
        done, skipped = [], []
        for project in Project.objects.filter(pk__in=ids).select_related('user'):
            if kind == 'validation':
                if project.status not in CAN_VALIDATE:
                    skipped.append(project.id)
                    continue
                project.status, project.validated_at, project.deletion_due_at = 'VALIDATED', timezone.now(), None
                project.save(update_fields=['status', 'validated_at', 'deletion_due_at', 'updated_at'])
                notify(project, f'Mémoire validé : « {project.title} »',
                       f'Votre mémoire « {project.title} » a été validé par l’administration.{extra}',
                       email_subject='Votre mémoire a été validé')
            elif kind == 'effacement':
                if project.status != 'DRAFT':
                    skipped.append(project.id)
                    continue
                due = timezone.now() + DELETION_DELAY
                Project.objects.filter(pk=project.pk).update(deletion_due_at=due)
                notify(project, f'Brouillon bientôt effacé : « {project.title} »',
                       f'Votre brouillon « {project.title} » sera effacé dans 24 heures '
                       f'(le {timezone.localtime(due):%d/%m/%Y à %H:%M}). Pour le garder, continuez sa rédaction '
                       f'avant cette date.{extra}',
                       email_subject='Votre brouillon sera effacé dans 24 heures')
            else:
                if not project.deletion_due_at:
                    skipped.append(project.id)
                    continue
                Project.objects.filter(pk=project.pk).update(deletion_due_at=None)
                notify(project, f'Effacement annulé : « {project.title} »',
                       f'L’effacement prévu de votre brouillon « {project.title} » est annulé.{extra}')
            done.append(project.id)
        return Response({'done': done, 'skipped': skipped})
