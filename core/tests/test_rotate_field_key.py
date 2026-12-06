from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from core.models import Organization

OLD, NEW = "old-key-for-tests", "new-key-for-tests"


class RotateFieldKeyTests(TestCase):
    def setUp(self):
        with override_settings(FIELD_ENCRYPTION_KEY=OLD):
            self.org = Organization.objects.create(
                name="Rotor", phone="01711555555", router_ip="10.0.0.1", router_username="admin",
                router_password="pw-secret", bkash_app_key="key-1",
            )

    def run_cmd(self, *args):
        out = StringIO()
        call_command("rotate_field_key", *args, stdout=out, stderr=StringIO())
        return out.getvalue()

    def read(self, org):
        org.refresh_from_db()
        return org.get_router_password(), org._decrypt_value(org.bkash_app_key)

    def test_moves_every_value_to_the_new_key(self):
        with override_settings(FIELD_ENCRYPTION_KEY=NEW):
            self.assertNotEqual(self.read(self.org)[0], "pw-secret")  # not readable before the move
            self.run_cmd("--old-key", OLD)
            self.assertEqual(self.read(self.org), ("pw-secret", "key-1"))

    def test_dry_run_changes_nothing_and_a_second_run_is_harmless(self):
        with override_settings(FIELD_ENCRYPTION_KEY=NEW):
            before = Organization.objects.get(pk=self.org.pk).router_password
            self.run_cmd("--old-key", OLD, "--dry-run")
            self.assertEqual(Organization.objects.get(pk=self.org.pk).router_password, before)
            self.run_cmd("--old-key", OLD)
            self.run_cmd("--old-key", OLD)
            self.assertEqual(self.read(self.org)[0], "pw-secret")

    def test_wrong_old_key_leaves_data_alone_and_says_so(self):
        with override_settings(FIELD_ENCRYPTION_KEY=NEW):
            before = Organization.objects.get(pk=self.org.pk).router_password
            with self.assertRaises(CommandError):
                self.run_cmd("--old-key", "not-the-old-key")
            self.assertEqual(Organization.objects.get(pk=self.org.pk).router_password, before)

    def test_refuses_when_old_and_new_are_the_same(self):
        with override_settings(FIELD_ENCRYPTION_KEY=OLD), self.assertRaises(CommandError):
            self.run_cmd("--old-key", OLD)
