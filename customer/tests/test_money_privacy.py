"""Who may see the ISP's money: owners always, managers and staff only as far as the owner allows."""

from django.utils import timezone

from core.models import User
from customer.models import Payment
from customer.services import billing
from customer.tests.test_ops import API, Base

MANAGER, STAFF = "01911000011", "01911000012"


class MoneyPrivacyTests(Base):
    def setUp(self):
        super().setUp()
        self.manager = self.new_user("MANAGER", MANAGER).data
        self.staff = self.new_user("STAFF", STAFF).data
        billing.generate_bills(self.org)

    def get(self, who, path):
        {"admin": self.as_admin, "manager": lambda: self.login(MANAGER), "staff": lambda: self.login(STAFF)}[who]()
        return self.client.get(f"{API}{path}")

    def grant(self, user, **flags):
        self.as_admin()
        res = self.client.patch(f"{API}/users/{user['uid']}", flags, format="json")
        self.assertEqual(res.status_code, 200, res.content)

    def test_nothing_is_open_to_a_manager_until_the_owner_allows_it(self):
        for path in ("/expenses", "/reports/summary", "/organizations/audit-logs"):
            self.assertEqual(self.get("admin", path).status_code, 200, path)
            self.assertEqual(self.get("manager", path).status_code, 403, path)
            self.assertEqual(self.get("staff", path).status_code, 403, path)

    def test_accounts_and_activity_log_are_separate_permissions(self):
        self.grant(self.manager, can_view_accounts=True)
        self.assertEqual(self.get("manager", "/reports/summary").status_code, 200)
        self.assertEqual(self.get("manager", "/expenses").status_code, 200)
        self.assertEqual(self.get("manager", "/organizations/audit-logs").status_code, 403)
        self.grant(self.manager, can_view_audit=True)
        self.assertEqual(self.get("manager", "/organizations/audit-logs").status_code, 200)

    def test_any_person_can_be_allowed_not_only_managers(self):
        self.grant(self.staff, can_view_accounts=True)
        self.assertEqual(self.get("staff", "/reports/summary").status_code, 200)

    def test_only_the_owner_can_hand_permissions_out(self):
        self.login(MANAGER)
        for target in (self.staff, self.manager):
            res = self.client.patch(f"{API}/users/{target['uid']}", {"can_view_accounts": True}, format="json")
            self.assertEqual(res.status_code, 400, res.content)
        self.assertFalse(User.objects.get(phone=STAFF).can_view_accounts)
        self.assertFalse(User.objects.get(phone=MANAGER).can_view_accounts)

    def test_a_manager_can_still_edit_a_person_without_touching_permissions(self):
        self.login(MANAGER)
        res = self.client.patch(f"{API}/users/{self.staff['uid']}", {"last_name": "Z"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)

    def test_permission_changes_are_logged(self):
        self.grant(self.manager, can_view_accounts=True)
        rows = self.get("admin", "/organizations/audit-logs").data["results"]
        self.assertTrue(any("accounts access on" in (r.get("detail") or "") for r in rows))

    def test_me_tells_the_screen_what_a_person_may_see(self):
        me = self.get("manager", "/users/me").data
        self.assertFalse(me["can_view_accounts"])
        self.assertTrue(self.get("admin", "/users/me").data["can_view_accounts"])
        self.grant(self.manager, can_view_accounts=True)
        self.assertTrue(self.get("manager", "/users/me").data["can_view_accounts"])

    def paid(self, collector):
        Payment.objects.update(paid=True, amount=600, payment_date=timezone.now(), entry_by=collector)

    def test_staff_see_every_bill_still_owed_but_only_their_own_money(self):
        admin = User.objects.get(phone="01711000001")
        self.paid(admin)
        self.assertEqual(self.get("staff", "/payments?paid=true").data["count"], 0)
        self.assertEqual(self.get("admin", "/payments?paid=true").data["count"], 1)
        Payment.objects.update(paid=False, amount=0)
        self.assertEqual(self.get("staff", "/payments?due=true").data["count"], 1)

    def test_staff_own_collections_show_up_for_them(self):
        self.paid(User.objects.get(phone=STAFF))
        self.assertEqual(self.get("staff", "/payments?paid=true").data["count"], 1)

    def test_staff_cannot_open_somebody_elses_payment(self):
        self.paid(User.objects.get(phone="01711000001"))
        uid = Payment.objects.get().uid
        self.assertEqual(self.get("staff", f"/payments/{uid}").status_code, 404)
        self.assertEqual(self.get("manager", f"/payments/{uid}").status_code, 200)

    def test_staff_cannot_read_another_collectors_report(self):
        admin = User.objects.get(phone="01711000001")
        self.paid(admin)
        staff_view = self.get("staff", f"/payments/monthly/collections?user_id={admin.pk}").data["results"]
        self.assertEqual(staff_view, [])
        self.assertEqual(len(self.get("admin", "/payments/monthly/collections").data["results"]), 1)

    def test_dashboard_money_follows_the_person(self):
        self.paid(User.objects.get(phone="01711000001"))
        owner = self.get("admin", "/dashboard").data
        self.assertEqual(owner["total_revenue"], "600.00")
        manager = self.get("manager", "/dashboard").data
        self.assertIsNone(manager["total_revenue"])
        self.assertEqual(manager["current_month_collection"], "600.00")
        staff = self.get("staff", "/dashboard").data
        for key in ("total_revenue", "current_month_collection", "current_month_pending_amount"):
            self.assertIsNone(staff[key], key)
        self.assertEqual(staff["my_month_collection"], "0.00")
        self.grant(self.manager, can_view_accounts=True)
        self.assertEqual(self.get("manager", "/dashboard").data["total_revenue"], "600.00")

    def test_staff_dashboard_counts_their_own_cash(self):
        staff = User.objects.get(phone=STAFF)
        self.paid(staff)
        data = self.get("staff", "/dashboard").data
        self.assertEqual(data["my_today_collection"], "600.00")
        self.assertEqual(data["my_cash_with_me"], "600.00")
        self.assertEqual(data["due_customers"], 0)


class StaffAndCustomersTests(Base):
    def test_staff_edit_a_customer_but_only_managers_delete(self):
        self.new_user("STAFF", STAFF)
        self.new_user("MANAGER", MANAGER)
        url = f"{API}/customers/{self.customer.uid}"
        self.login(STAFF)
        self.assertEqual(self.client.patch(url, {"address": "New road 5"}, format="json").status_code, 200)
        self.assertEqual(self.client.delete(url).status_code, 403)
        self.login(MANAGER)
        self.assertEqual(self.client.delete(url).status_code, 204)


class PaymentDeleteTests(Base):
    def test_only_the_owner_deletes_a_payment(self):
        self.new_user("STAFF", STAFF)
        self.new_user("MANAGER", MANAGER)
        billing.generate_bills(self.org)
        payment = Payment.objects.filter(organization=self.org).first()
        url = f"{API}/payments/{payment.uid}"
        for phone in (STAFF, MANAGER):
            self.login(phone)
            self.assertEqual(self.client.delete(url).status_code, 403, phone)
        self.assertTrue(Payment.objects.filter(uid=payment.uid).exists())
        self.as_admin()
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertFalse(Payment.objects.filter(uid=payment.uid).exists())
