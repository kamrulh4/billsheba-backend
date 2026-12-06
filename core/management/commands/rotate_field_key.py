"""Move the encrypted router and bKash credentials from an old key to the one now in use.

Steps:
1. Set ``FIELD_ENCRYPTION_KEY`` (the new key) in the environment and redeploy.
2. Run ``python manage.py rotate_field_key --old-key <the key used until now>`` (first with ``--dry-run``).

Until step 2 has run, the saved router and bKash passwords cannot be read, so do it right after the deploy.
It is safe to run again: values already on the new key are skipped, and a value neither key can read is left
untouched and reported (nothing is ever overwritten with plain text).
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import Organization


class Command(BaseCommand):
    help = "Re-encrypt every saved credential from --old-key to the key now in use (FIELD_ENCRYPTION_KEY)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--old-key",
            required=True,
            help="The key the data is encrypted with now (your SECRET_KEY if FIELD_ENCRYPTION_KEY was never set).",
        )
        parser.add_argument("--dry-run", action="store_true", help="Check and report, change nothing.")

    def handle(self, *args, old_key, dry_run, **options):
        new_key = getattr(settings, "FIELD_ENCRYPTION_KEY", None) or settings.SECRET_KEY
        if old_key == new_key:
            raise CommandError(
                "The old key is the same as the key now in use: set the NEW key in FIELD_ENCRYPTION_KEY first."
            )
        old, new = Organization.cipher_for(old_key), Organization.cipher_for(new_key)

        moved = already = stuck = 0
        with transaction.atomic():
            for org in Organization.objects.all():
                changes = {}
                for field in Organization.ENCRYPTED_FIELDS:
                    value = getattr(org, field)
                    if not value:
                        continue
                    token = value.encode()
                    try:
                        new.decrypt(token)
                        already += 1  # on the new key already
                        continue
                    except Exception:
                        pass
                    try:
                        plain = old.decrypt(token)
                    except Exception:
                        stuck += 1
                        self.stderr.write(f"  cannot read {field} of {org.name}: neither key opens it, left as it is")
                        continue
                    changes[field] = new.encrypt(plain).decode()
                if changes:
                    moved += len(changes)
                    self.stdout.write(f"{org.name}: {', '.join(changes)}")
                    if not dry_run:
                        # update(), not save(): nothing else about the organization is touched
                        Organization.objects.filter(pk=org.pk).update(**changes)
            if dry_run:
                transaction.set_rollback(True)

        verb = "would move" if dry_run else "moved"
        self.stdout.write(self.style.SUCCESS(f"{verb} {moved}, already on the new key {already}, unreadable {stuck}"))
        if stuck:
            raise CommandError(f"{stuck} value(s) could not be read with either key; check the old key.")
