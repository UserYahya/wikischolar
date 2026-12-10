"""Role-based access control (least privilege)."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

# Organiser: the Overview's statistics (counts and charts) only: no student records, names, contact
# details, schools or messages.
ORGANISER = {"stats.view"}
VIEWER = ORGANISER | {
    "students.view", "reference.view", "schools.view", "messages.view",
}
ADMIN = VIEWER | {
    "students.edit", "students.delete", "students.export",
    "reference.edit", "schools.edit", "schools.merge",
    "messages.send", "audit.view", "registration.test",
}
# Examiner: works only on the exams they are assigned to (attendance, scanning answer sheets, results).
# Nothing else in the dashboard: no statistics, student lists, schools or messages.
EXAMINER = {"exams.work"}
# Exams are set up by Super Admins only ("exams.manage"); Admins and Viewers get no exam access.
SUPER_ADMIN = ADMIN | {"admins.manage", "settings.manage", "exams.manage", "exams.work"}

ROLE_PERMISSIONS = {"organiser": ORGANISER, "viewer": VIEWER, "admin": ADMIN, "super_admin": SUPER_ADMIN,
                    "examiner": EXAMINER}


def role_has(role, code):
    return code in ROLE_PERMISSIONS.get(role, set())


def require_perm(code):
    def deco(view):
        @login_required
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.user.has_perm_code(code):
                raise PermissionDenied(f"Missing permission: {code}")
            return view(request, *args, **kwargs)
        return wrapped
    return deco
