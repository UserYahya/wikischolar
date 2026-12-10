from datetime import timedelta

from django.db.models import Count, Q
from django.db.models.functions import TruncDate
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.core.registry import nav_for
from apps.notifications import services as notify
from apps.notifications import sms_balance
from apps.reference.models import District, Region, School, Thana
from apps.registration.choices import HeardFrom
from apps.registration.models import Student

from .window import window_status


@login_required
def home(request):
    """Counts and charts only, so an Organiser (statistics only) can use it too. Links into the student,
    school and place lists, and the to-do notices, are shown only to roles that can open them.
    A role without the statistics (an Examiner) is sent to the first tool in its own menu instead."""
    can = request.user.has_perm_code
    if not can("stats.view"):
        tools = nav_for(request.user)
        if not tools:
            raise PermissionDenied("Missing permission: stats.view")
        return redirect(tools[0].url_name)
    students = Student.objects.all()
    today = timezone.localdate()
    start = today - timedelta(days=13)
    daily = dict(students.filter(created_at__date__gte=start).annotate(d=TruncDate("created_at"))
                 .values_list("d").annotate(n=Count("id")))
    days = [(start + timedelta(days=i), daily.get(start + timedelta(days=i), 0)) for i in range(14)]
    peak = max([n for _, n in days] + [1])
    by_region = list(Region.objects.annotate(n=Count("districts__students", distinct=True, filter=Q(districts__students__is_deleted=False, districts__students__is_test=False))).order_by("-n", "name"))
    unassigned = students.filter(district__region__isnull=True).count()
    top_districts = (District.objects.annotate(n=Count("students", filter=Q(students__is_deleted=False, students__is_test=False))).filter(n__gt=0).select_related("region")
                     .order_by("-n")[:10])
    region_peak = max([r.n for r in by_region] + [unassigned, 1])
    heard = dict(students.exclude(heard_from="").values_list("heard_from").annotate(n=Count("id")))
    heard_rows = sorted(((label, heard.get(value, 0)) for value, label in HeardFrom.choices), key=lambda r: -r[1])
    heard_peak = max([n for _, n in heard_rows] + [1])
    return render(request, "dashboard/home.html", {
        "total": students.count(),
        "today": students.filter(created_at__date=today).count(),
        "week": students.filter(created_at__date__gte=today - timedelta(days=6)).count(),
        "pending_schools": School.objects.filter(verification_status="pending").count(),
        "other_area": students.filter(thana__group=Thana.OTHER).count(),
        "unassigned_districts": District.objects.filter(region__isnull=True).count(),
        "days": [(d, n, round(100 * n / peak)) for d, n in days],
        "by_region": [(r, round(100 * r.n / region_peak)) for r in by_region],
        "unassigned": unassigned, "unassigned_pct": round(100 * unassigned / region_peak),
        "top_districts": top_districts,
        "heard_from": [(label, n, round(100 * n / heard_peak)) for label, n in heard_rows],
        "heard_answered": sum(heard.values()),
        "email": notify.email_delivery(),
        "failover": notify.email_backup_status(),
        "window": window_status(),
        "sms_balance": sms_balance.status(), "can_send": can("messages.send"),
        "can_settings": can("settings.manage"),
        "can_set_email": can("settings.manage"),
        "can_students": can("students.view"), "can_schools": can("schools.view"),
        "can_places": can("reference.view"),
    })
