import hmac

from django.conf import settings
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.request import Request

from core.choices import UserKind


class AllowAny(BasePermission):
    def has_permission(self, request: Request, view) -> bool:
        return True


class IsAuthenticated(BasePermission):
    def has_permission(self, request: Request, view) -> bool:
        return request.user and request.user.is_authenticated


class HasCronSecret(BasePermission):
    """The scheduler (Coolify cron) proves itself with the ``X-Cron-Secret`` header = ``CRON_SECRET``.

    With no ``CRON_SECRET`` configured this never passes, so the platform-wide jobs stay closed by default.
    """

    def has_permission(self, request: Request, view) -> bool:
        secret = settings.CRON_SECRET
        sent = request.headers.get("X-Cron-Secret", "")
        return bool(secret) and hmac.compare_digest(sent.encode(), secret.encode())


ADMIN_KINDS = (UserKind.ADMIN, UserKind.OWNER, UserKind.SUPER_ADMIN)


class IsAdminUser(BasePermission):
    """Organization admin / owner (or platform super admin)."""

    def has_permission(self, request: Request, view) -> bool:
        return request.user.is_authenticated and request.user.kind in ADMIN_KINDS


def has_accounts_access(user) -> bool:
    """Reports, expenses, total revenue: admins/owners, or anyone the owner allowed."""
    return bool(user and user.is_authenticated and (user.kind in ADMIN_KINDS or user.can_view_accounts))


def may_give_discount(user) -> bool:
    """Waiving money: admins, owners and managers always; anyone else only when the owner allowed it."""
    return bool(
        user
        and user.is_authenticated
        and (user.kind in (*ADMIN_KINDS, UserKind.MANAGER) or user.can_give_discount)
    )


def has_audit_access(user) -> bool:
    """The activity log (it carries amounts, so it follows the same rule as the accounts)."""
    return bool(user and user.is_authenticated and (user.kind in ADMIN_KINDS or user.can_view_audit))


def sees_all_collections(user) -> bool:
    """Whose collections a person may look at: everyone's (managers, admins, allowed people) or only their own."""
    return bool(
        user
        and user.is_authenticated
        and (user.kind in ADMIN_KINDS or user.kind == UserKind.MANAGER or user.can_view_accounts)
    )


def only_own_money(user) -> bool:
    """Staff without the accounts permission: just their own collections, no organisation-wide totals."""
    return bool(user and user.is_authenticated and user.kind == UserKind.STAFF and not user.can_view_accounts)


class CanViewAccounts(BasePermission):
    def has_permission(self, request: Request, view) -> bool:
        return has_accounts_access(request.user)


class CanViewAudit(BasePermission):
    def has_permission(self, request: Request, view) -> bool:
        return has_audit_access(request.user)


class IsManager(BasePermission):
    def has_permission(self, request: Request, view) -> bool:
        return request.user.is_authenticated and request.user.kind in [
            UserKind.MANAGER,
            UserKind.SUPER_ADMIN,
        ]


class IsStaff(BasePermission):
    def has_permission(self, request: Request, view) -> bool:
        return request.user.is_authenticated and request.user.kind == UserKind.STAFF


class IsAdminUserOrReadOnly(BasePermission):
    def has_permission(self, request: Request, view) -> bool:
        if request.method in SAFE_METHODS:
            return True
        return request.user.is_authenticated and request.user.kind in ADMIN_KINDS


class IsSuperAdminOrReadOnly(BasePermission):
    def has_permission(self, request: Request, view) -> bool:
        if request.method in SAFE_METHODS:
            return True
        return (
            request.user.is_authenticated and request.user.kind == UserKind.SUPER_ADMIN
        )


class IsSuperAdmin(BasePermission):
    def has_permission(self, request: Request, view) -> bool:
        return (
            request.user.is_authenticated and request.user.kind == UserKind.SUPER_ADMIN
        )


class HasActiveSubscription(BasePermission):
    """Block writes for organizations whose trial/subscription has lapsed.

    Reads stay allowed so an ISP can still see its data and renew.
    """

    message = "Your subscription has expired. Please renew to continue."

    def has_permission(self, request: Request, view) -> bool:
        if request.method in SAFE_METHODS:
            return True
        user = request.user
        if not user.is_authenticated or user.kind == UserKind.SUPER_ADMIN:
            return True
        org = user.organization
        return bool(org and org.is_subscription_active())
