import re

from django.core.exceptions import ValidationError

from apps.core.utils import english_text, to_en_digits  # noqa: F401 (english_text is re-exported for forms)

from .models import PHONE_REGEX

_PHONE = re.compile(PHONE_REGEX)


def normalize_phone(raw):
    """Accepts +8801XXXXXXXXX, 8801..., 01..., Bangla digits, spaces and dashes."""
    digits = re.sub(r"[^\d]", "", to_en_digits(raw or ""))
    if digits.startswith("880"):
        digits = digits[2:]
    elif digits.startswith("88") and len(digits) == 13:
        digits = digits[2:]
    return digits


def validate_phone(value):
    if not _PHONE.match(value or ""):
        raise ValidationError("Enter a valid Bangladeshi mobile number (for example 01712345678).", code="phone")


ROLL_DIGITS_MESSAGE = "Write the class roll in numbers only (for example 12)."


def roll_number(raw):
    """Class roll: digits only (Bangla digits become 0-9). Empty is allowed; the form needs roll or SID."""
    value = "".join(to_en_digits(raw or "").split())
    if value and not (value.isascii() and value.isdigit()):
        raise ValidationError(ROLL_DIGITS_MESSAGE, code="roll_digits")
    return value


# ---- Email typo detection (warning, never a block) ------------------------ #
POPULAR_DOMAINS = ["gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "live.com",
                   "icloud.com", "ymail.com", "yahoo.co.uk", "protonmail.com", "googlemail.com"]
LEGIT_LOOKALIKES = {"mail.com", "gmx.com", "email.com", "yandex.com", "aol.com", "zoho.com"}
# Misspelt domains ("gamil.com", "gemail.com") and real providers that are usually a slip ("email.com")
# are EmailDomainRule rows, managed on the dashboard's "Email domain rules" page, not listed here.
RULES_CACHE_KEY = "email-domain-rules"
RULES_CACHE_SECONDS = 60
# A popular domain with extra letters after it ("gmail.compaulbd"): never a real address
_TRAILING_JUNK = re.compile(r"^(gmail|googlemail|yahoo|hotmail|outlook)\.com[a-z0-9.-]+$")
GMAIL_DOMAINS = {"gmail.com", "googlemail.com"}


def active_domain_rules():
    """[(pattern, action, correct_to, pk)] of the active rules: cached briefly, cleared when one changes."""
    from django.core.cache import cache
    rules = cache.get(RULES_CACHE_KEY)
    if rules is None:
        from .models import EmailDomainRule
        rules = list(EmailDomainRule.objects.filter(active=True).values_list("pattern", "action", "correct_to", "pk"))
        cache.set(RULES_CACHE_KEY, rules, RULES_CACHE_SECONDS)
    return rules


def forget_domain_rules():
    from django.core.cache import cache
    cache.delete(RULES_CACHE_KEY)


def pattern_matches(pattern, domain):
    """Exact match, or * standing for any letters ("*gmail.com" matches "12gmail.com", not "gmail.com")."""
    if "*" not in pattern:
        return pattern == domain
    return re.fullmatch(".+".join(re.escape(p) for p in pattern.split("*")), domain) is not None


def matching_rule(domain, action=None, count=False):
    """The first active rule for this domain (exact patterns before * patterns), as (action, correct_to)."""
    rules = sorted(active_domain_rules(), key=lambda r: "*" in r[0])
    for pattern, act, correct, pk in rules:
        if (action is None or act == action) and pattern_matches(pattern, domain):
            if count:
                from django.db.models import F
                from django.utils import timezone
                from .models import EmailDomainRule
                EmailDomainRule.objects.filter(pk=pk).update(times_matched=F("times_matched") + 1,
                                                             last_matched_at=timezone.now())
            return act, correct
    return None


def _levenshtein(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def suggest_email_domain(email, count=False):
    """Return a corrected domain if the entered one looks like a typo, else None.
    Also catches a missing or mistyped dot ("gmailcom", "gmail", "gmail,com")."""
    if "@" not in (email or ""):
        return None
    domain = email.rsplit("@", 1)[1].lower().strip().strip(".")
    if domain and (rule := matching_rule(domain, count=count)):
        return rule[1]
    if not domain or domain in POPULAR_DOMAINS or domain in LEGIT_LOOKALIKES:
        return None
    fixed = re.sub(r"[,;: ]+", ".", domain)
    if fixed in POPULAR_DOMAINS:
        return fixed
    if fixed != domain and (rule := matching_rule(fixed)):
        return rule[1]
    if "." not in fixed:
        # "gmail" / "gmailcom" / "gmial": compare with each popular name with and without its dot
        for d in POPULAR_DOMAINS:
            if fixed in (d.split(".")[0], d.replace(".", "")):
                return d
        best = min(POPULAR_DOMAINS, key=lambda d: _levenshtein(fixed, d.replace(".", "")))
        return best if _levenshtein(fixed, best.replace(".", "")) <= 2 else None
    best = min(POPULAR_DOMAINS, key=lambda d: _levenshtein(fixed, d))
    return best if _levenshtein(fixed, best) <= 2 else None


def impossible_email_domain(email, count=False):
    """The corrected domain when the entered one can't be a real mailbox: a known misspelling of a
    popular domain ("gamil.com", "gmail.con") or a popular domain with text after it
    ("gmail.compaulbd"). Unlike suggest_email_domain this is not a warning: the code is not sent."""
    if "@" not in (email or ""):
        return None
    domain = email.rsplit("@", 1)[1].lower().strip().strip(".")
    if domain and (rule := matching_rule(domain, "block", count=count)):
        return rule[1]
    m = _TRAILING_JUNK.match(domain)
    return f"{m.group(1)}.com" if m else None


GMAIL_RULES_MESSAGE = "Gmail addresses use only letters, numbers and dots (no _ or -). Check the address."


def gmail_local_problem(email):
    """GMAIL_RULES_MESSAGE when a Gmail address breaks Gmail's own rules (such an account can't exist):
    letters, digits and dots only, at most 30 of them (dots not counted). Else None. No minimum length:
    very old accounts may be shorter than today's 6."""
    if "@" not in (email or ""):
        return None
    local, domain = email.rsplit("@", 1)
    if domain.lower() not in GMAIL_DOMAINS:
        return None
    local = local.split("+", 1)[0]  # name+tag@gmail.com is delivered to name@gmail.com
    letters = local.replace(".", "")
    if not re.fullmatch(r"[A-Za-z0-9.]+", local) or not 1 <= len(letters) <= 30:
        return GMAIL_RULES_MESSAGE
    return None


def email_domain_exists(domain):
    """False only when DNS says the domain doesn't exist (no mailbox can be on it). A DNS problem or a
    slow answer counts as "exists", so registration never stops on our side. Popular domains are not
    looked up; answers are cached for a day."""
    import socket
    from concurrent.futures import ThreadPoolExecutor
    from concurrent.futures import TimeoutError as Timeout

    from django.core.cache import cache
    domain = (domain or "").lower().strip().strip(".")
    if not domain or domain in POPULAR_DOMAINS or domain in LEGIT_LOOKALIKES:
        return True
    key = f"email-domain-exists:{domain}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        pool.submit(socket.getaddrinfo, domain, None).result(timeout=3)
        exists = True
    except socket.gaierror as exc:
        exists = exc.errno not in (socket.EAI_NONAME, getattr(socket, "EAI_NODATA", socket.EAI_NONAME))
        if exists:  # a temporary DNS failure: don't remember it
            return True
    except (Timeout, OSError):
        return True
    finally:
        pool.shutdown(wait=False)
    cache.set(key, exists, 24 * 3600)
    return exists
