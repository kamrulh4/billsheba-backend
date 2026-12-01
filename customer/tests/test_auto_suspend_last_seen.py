from unittest.mock import Mock, patch

from django.core.cache import cache

from core.models import Organization, User
from customer.helpers.mikrotik import Mikrotik, router_time
from customer.models import Customer
from customer.services import billing
from customer.tasks import daily_billing_cycle, deactivate_organizations_due_payment_customers
from customer.tests.test_ops import API, PW, Base


class AutoSuspendSwitchTests(Base):
    def setUp(self):
        super().setUp()
        Organization.objects.update(due_day=0)  # every day is past the due day
        billing.generate_bills(self.org)

    def active(self):
        return Customer.objects.get().is_active

    def test_on_by_default_and_the_daily_job_disconnects(self):
        self.assertTrue(Organization.objects.get().auto_suspend_enabled)
        daily_billing_cycle()
        self.assertFalse(self.active())

    def test_off_leaves_customers_connected_in_every_automatic_job(self):
        res = self.client.patch(f"{API}/organizations/me", {"auto_suspend_enabled": False}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(res.data["auto_suspend_enabled"])
        daily_billing_cycle()
        deactivate_organizations_due_payment_customers()
        self.assertTrue(self.active())

    def test_the_dashboard_button_still_works_when_off(self):
        Organization.objects.update(auto_suspend_enabled=False)
        billing.suspend_overdue(Organization.objects.get())
        self.assertFalse(self.active())

    def test_manager_cannot_change_it(self):
        self.new_user("MANAGER", "01911000002")
        self.client.credentials()
        login = self.client.post(f"{API}/users/login", {"phone": "01911000002", "password": PW}, format="json")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access_token']}")
        self.client.patch(f"{API}/organizations/me", {"auto_suspend_enabled": False}, format="json")
        self.assertTrue(Organization.objects.get().auto_suspend_enabled)


class LastSeenTests(Base):
    def setUp(self):
        super().setUp()
        cache.clear()

    def connect_router(self):
        org = Organization.objects.get()
        org.router_ip, org.router_username, org.router_password = "http://10.0.0.1", "api", "secret"
        org.save()

    def test_router_dates(self):
        self.assertEqual(router_time("2026-12-01 14:22:10"), "2026-12-01T14:22:10")
        self.assertEqual(router_time("dec/01/2026 14:22:10"), "2026-12-01T14:22:10")
        for never in ("1970-01-01 00:00:00", "jan/01/1970 00:00:00", "", None, "soon"):
            self.assertIsNone(router_time(never), never)

    def test_one_router_call_without_passwords(self):
        self.connect_router()
        rows = [{"name": "u1", "last-logged-out": "2026-12-01 14:22:10", "last-disconnect-reason": "peer-request"}]
        with patch("customer.helpers.mikrotik.requests.get", return_value=Mock(status_code=200, json=lambda: rows)) as get:
            first = self.client.get(f"{API}/organizations/me/last-seen")
            self.client.get(f"{API}/organizations/me/last-seen")
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(first.data["users"]["u1"], {"at": "2026-12-01T14:22:10", "reason": "peer-request"})
        self.assertEqual(get.call_count, 1)  # cached
        self.assertNotIn("password", get.call_args.kwargs["params"][".proplist"])

    def test_unreachable_router_is_not_an_error(self):
        self.connect_router()
        with patch.object(Mikrotik, "get_last_logouts", return_value=(False, "Request timed out")):
            res = self.client.get(f"{API}/organizations/me/last-seen")
        self.assertEqual((res.status_code, res.data["users"], res.data["stale"]), (200, None, True))

    def test_without_a_router(self):
        res = self.client.get(f"{API}/organizations/me/last-seen")
        self.assertEqual(res.data["configured"], False)
