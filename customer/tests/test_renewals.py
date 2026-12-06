"""Day-based billing (30 days from the day of payment): who is due, and what paying does."""

from datetime import timedelta

from django.utils import timezone

from core.models import Organization
from customer.models import Customer, Payment
from customer.tests.test_ops import API, Base

STAFF = "01911000012"


class RenewalTests(Base):
    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()

    def rolling(self):
        Organization.objects.update(billing_cycle="DAYS_30")

    def renewals(self, **params):
        return self.client.get(f"{API}/payments/renewals", params)

    def pay(self, amount="600"):
        return self.client.post(
            f"{API}/payments", {"customer_id": self.customer.id, "amount": amount}, format="json"
        )

    def test_a_monthly_organization_has_no_renewal_list(self):
        res = self.renewals()
        self.assertEqual((res.status_code, res.data["count"]), (200, 0))

    def test_lists_expired_soon_and_never_paid_but_not_paid_up_customers(self):
        self.rolling()
        pk = self.customer.pk
        for end, shown in (
            (self.today - timedelta(days=5), True),
            (self.today + timedelta(days=2), True),
            (self.today + timedelta(days=10), False),
            (None, True),
        ):
            Customer.objects.filter(pk=pk).update(subscription_end_date=end)
            res = self.renewals()
            self.assertEqual(res.data["count"], int(shown), end)
        Customer.objects.filter(pk=pk).update(subscription_end_date=self.today - timedelta(days=5))
        row = self.renewals().data["results"][0]
        self.assertEqual((row["days_left"], row["package"]["price"]), (-5, "600.00"))

    def test_a_customer_who_was_switched_off_for_not_paying_is_still_listed(self):
        self.rolling()
        Customer.objects.update(subscription_end_date=self.today - timedelta(days=1), is_active=False)
        self.assertEqual(self.renewals().data["count"], 1)

    def test_paying_adds_30_days_per_package_price_and_switches_the_customer_back_on(self):
        self.rolling()
        Customer.objects.update(subscription_end_date=self.today - timedelta(days=4), is_active=False)
        res = self.pay("1200")  # two periods
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.data["valid_until"], str(self.today + timedelta(days=60)))
        customer = Customer.objects.get()
        self.assertEqual(customer.subscription_end_date, self.today + timedelta(days=60))
        self.assertTrue(customer.is_active)
        self.assertEqual(self.renewals().data["count"], 0)

    def test_paying_early_adds_to_the_running_period(self):
        self.rolling()
        Customer.objects.update(subscription_end_date=self.today + timedelta(days=2))
        self.assertEqual(self.pay("600").data["valid_until"], str(self.today + timedelta(days=32)))

    def pay_with_discount(self, amount, discount, note="Regular customer"):
        return self.client.post(
            f"{API}/payments",
            {"customer_id": self.customer.id, "amount": amount, "discount": discount, "note": note},
            format="json",
        )

    def test_a_discount_still_buys_a_whole_period(self):
        self.rolling()
        res = self.pay_with_discount("500", "100")  # 500 + 100 = one 600 period
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual((res.data["amount"], res.data["discount"], res.data["bill_amount"]), ("500.00", "100.00", "600.00"))
        self.assertEqual(res.data["valid_until"], str(self.today + timedelta(days=30)))

    def test_a_discount_on_several_periods(self):
        self.rolling()
        res = self.pay_with_discount("1000", "200")  # two periods
        self.assertEqual((res.status_code, res.data["bill_amount"]), (201, "1200.00"))
        self.assertEqual(res.data["valid_until"], str(self.today + timedelta(days=60)))

    def test_discount_rules_are_the_same_as_monthly(self):
        self.rolling()
        self.assertEqual(self.pay_with_discount("500", "100", note="").status_code, 400)  # a reason is needed
        self.assertEqual(self.pay_with_discount("550", "100").status_code, 400)  # 650 is not whole periods
        self.assertEqual(self.pay_with_discount("0", "600").status_code, 400)  # not a free period
        self.assertFalse(Payment.objects.exists())

    def test_staff_need_the_owners_permission_for_a_discount(self):
        self.rolling()
        staff = self.new_user("STAFF", STAFF).data
        self.login(STAFF)
        self.assertEqual(self.pay_with_discount("500", "100").status_code, 400)
        self.as_admin()
        self.client.patch(f"{API}/users/{staff['uid']}", {"can_give_discount": True}, format="json")
        self.login(STAFF)
        self.assertEqual(self.pay_with_discount("500", "100").status_code, 201)

    def test_staff_can_see_and_collect(self):
        self.rolling()
        self.new_user("STAFF", STAFF)
        self.login(STAFF)
        self.assertEqual(self.renewals().status_code, 200)
        self.assertEqual(self.pay().status_code, 201)

    def test_most_overdue_come_first_and_never_paid_last(self):
        self.rolling()
        for name, end in (("Never", None), ("Late", self.today - timedelta(days=9)), ("Soon", self.today + timedelta(days=1))):
            Customer.objects.create(
                organization=self.org, name=name, username=name.lower(), package=self.customer.package,
                subscription_end_date=end,
            )
        Customer.objects.filter(pk=self.customer.pk).update(subscription_end_date=self.today - timedelta(days=1))
        names = [r["name"] for r in self.renewals().data["results"]]
        self.assertEqual(names, ["Late", "Karim", "Soon", "Never"])

    def test_only_whole_periods_at_the_package_price_are_accepted(self):
        self.rolling()
        for amount in ("100", "599", "700"):
            self.assertEqual(self.pay(amount).status_code, 400, amount)
        self.assertFalse(Payment.objects.exists())
        self.assertEqual(self.pay("600").status_code, 201)


class ExpiryDateTests(Base):
    def setUp(self):
        super().setUp()
        Organization.objects.update(billing_cycle="DAYS_30")
        self.url = f"{API}/customers/{self.customer.uid}"
        self.day = str(timezone.localdate() + timedelta(days=12))

    def test_a_manager_can_set_the_expiry_date_and_it_joins_the_renewal_list(self):
        res = self.client.patch(self.url, {"subscription_end_date": self.day}, format="json")
        self.assertEqual((res.status_code, res.data["subscription_end_date"]), (200, self.day))
        self.assertEqual(self.client.get(f"{API}/payments/renewals").data["count"], 0)  # 12 days away
        self.client.patch(self.url, {"subscription_end_date": str(timezone.localdate())}, format="json")
        self.assertEqual(self.client.get(f"{API}/payments/renewals").data["count"], 1)

    def test_a_customer_can_be_created_with_an_expiry_date(self):
        res = self.client.post(
            f"{API}/customers",
            {"name": "New", "phone": "01811000002", "username": "newone", "password": "pw123456",
             "package_id": self.customer.package_id, "subscription_end_date": self.day},
            format="json",
        )
        self.assertEqual((res.status_code, res.data["subscription_end_date"]), (201, self.day))

    def test_staff_can_edit_a_customer_but_not_move_the_expiry_date(self):
        self.new_user("STAFF", STAFF)
        self.login(STAFF)
        self.assertEqual(self.client.patch(self.url, {"subscription_end_date": self.day}, format="json").status_code, 400)
        # an edit that leaves the date as it is goes through
        self.assertEqual(self.client.patch(self.url, {"address": "Road 5", "subscription_end_date": None}, format="json").status_code, 200)
