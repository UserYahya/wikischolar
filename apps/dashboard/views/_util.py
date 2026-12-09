from django.core.paginator import Paginator
from django.db.models import Case, F, IntegerField, Q, Value, When


def paginate(request, qs, per_page=50):
    page = Paginator(qs, per_page).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return page, params.urlencode()


def post_only_redirect(request, fallback):
    from django.shortcuts import redirect
    return redirect(request.POST.get("next") or fallback)


def advanced_context(request, entity, adv):
    """What the advanced-search panel needs: the builder's fields, the current (valid) query, its
    plain-English description and what was left out of the query as given in the link."""
    from .. import advanced
    from .searches import for_request, visible
    saved = for_request(request, entity)
    problems = advanced.parse(entity, request.GET.get("adv", ""))[1] if request.GET.get("adv") else []
    clear = request.GET.copy()
    for key in ("adv", "saved", "page"):
        clear.pop(key, None)
    return {"adv": adv, "adv_entity": entity, "adv_meta": advanced.metadata(entity), "adv_clear": clear.urlencode(),
            "adv_query": advanced.load(adv), "adv_text": advanced.describe(entity, adv) if adv else "",
            "adv_problems": problems, "saved": saved, "saved_list": visible(request.user, entity),
            "saved_can_change": bool(saved and saved.can_change(request.user)),
            "this_url": request.get_full_path()}


# ---- sortable tables ----------------------------------------------------------------------------- #
# A table's columns: [(key, label, field, first_direction)], first_direction "asc" or "desc" (the
# direction of the first click, e.g. "desc" for counts). `?sort=key` sorts ascending, `?sort=-key`
# descending. The sort runs in the database before paging, so it covers the whole list, not one page.
def _blank_last(field):
    """1 for an empty or missing value, so it sorts after the real ones whichever way the column goes."""
    return Case(When(Q(**{f"{field}__isnull": True}) | Q(**{field: ""}), then=Value(1)), default=Value(0),
                output_field=IntegerField())


def parse_sort(columns, sort):
    """(key, descending) for a valid `sort` value, else (None, False)."""
    key = (sort or "").lstrip("-")
    if key not in {c[0] for c in columns}:
        return None, False
    return key, (sort or "").startswith("-")


def order_by_sort(qs, columns, sort, default, tiebreak=("name", "pk"), text_fields=()):
    """`qs` ordered by the `sort` column (blanks last for `text_fields`), else by `default`."""
    key, desc = parse_sort(columns, sort)
    if key is None:
        return qs.order_by(*default)
    field = next(c[2] for c in columns if c[0] == key)
    expr = F(field).desc(nulls_last=True) if desc else F(field).asc(nulls_last=True)
    order = [expr, *tiebreak]
    if field in text_fields:
        qs = qs.annotate(_blank=_blank_last(field))
        order = ["_blank", *order]
    return qs.order_by(*order)


def sort_headers(request, columns, sort):
    """The table's header cells: [{"label", "url", "dir": "asc" | "desc" | None, "key"}]. A click on a
    column uses its first direction; a click on the sorted column reverses it. Other filters stay; the
    page number is dropped."""
    key, desc = parse_sort(columns, sort)
    heads = []
    for k, label, _, first in columns:
        if k == key:
            next_desc, now = not desc, ("desc" if desc else "asc")
        else:
            next_desc, now = first == "desc", None
        params = request.GET.copy()
        params.pop("page", None)
        params["sort"] = ("-" if next_desc else "") + k
        heads.append({"key": k, "label": label, "url": "?" + params.urlencode(), "dir": now})
    return heads
