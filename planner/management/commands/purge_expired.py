from django.core.management.base import BaseCommand
from django.utils import timezone
from planner.models import SavedPlan
class Command(BaseCommand):
    help = "Delete expired route plans. Run periodically to enforce the storage-retention policy."
    def handle(self, *args, **options):
        count, _ = SavedPlan.objects.filter(expires_at__lte=timezone.now()).delete()
        self.stdout.write(f"Deleted {count} expired plans.")
