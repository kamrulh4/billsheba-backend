from datetime import timedelta

from django.utils import timezone

from customer.models import Payment
from customer.services import billing
from customer.tests.test_ops import API, Base


class PaymentListFilterTests(Base):
    """The payments page asks by billing month and year."""

    def setUp(self):
        super().setUp()
        billing.generate_bills(self.org)
        self.bill = Payment.objects.get()
        self.year = self.bill.billing_year
        self.long_ago = timezone.now() - timedelta(days=75)

    def ids(self, query):
        res = self.client.get(f"{API}/payments?{query}")
        self.assertEqual(res.status_code, 200, res.content)
        return [row["id"] for row in res.data["results"]]

    def month_query(self, month=None, year=None):
        return f"month={month or self.bill.billing_month}&year={year or self.year}"

    def test_month_shows_a_bill_paid_before_that_month(self):
        Payment.objects.update(paid=True, amount=self.bill.bill_amount, payment_date=self.long_ago)
        self.assertEqual(self.ids(self.month_query()), [self.bill.id])
        self.assertEqual(self.ids(""), [])  # the old date window still applies when no month is sent

    def test_month_and_year_leave_other_bills_out(self):
        self.assertEqual(self.ids(self.month_query(year=self.year - 1)), [])
        other = "JANUARY" if self.bill.billing_month != "JANUARY" else "FEBRUARY"
        self.assertEqual(self.ids(self.month_query(month=other)), [])

    def test_several_months_at_once(self):
        other = "JANUARY" if self.bill.billing_month != "JANUARY" else "FEBRUARY"
        self.assertEqual(self.ids(self.month_query(month=f"{other},{self.bill.billing_month}")), [self.bill.id])

    def test_due_lists_every_unpaid_bill_of_any_year(self):
        Payment.objects.update(billing_year=self.year - 2, payment_date=None)
        self.assertEqual(self.ids("due=true"), [self.bill.id])
        Payment.objects.update(paid=True, amount=self.bill.bill_amount)
        self.assertEqual(self.ids("due=true"), [])

    def test_paid_in_a_date_range(self):
        Payment.objects.update(paid=True, amount=self.bill.bill_amount, payment_date=self.long_ago)
        day = timezone.localdate(self.long_ago)
        self.assertEqual(self.ids(f"paid=true&start_date={day}&end_date={day}"), [self.bill.id])
        self.assertEqual(self.ids("paid=true"), [])  # default: this month

    def test_bad_month_or_year_is_rejected(self):
        for query in ("month=SMARCH&year=2026", "month=MAY,&year=2026", "month=MAY&year=abc"):
            self.assertEqual(self.client.get(f"{API}/payments?{query}").status_code, 400, query)
