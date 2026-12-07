import logging
import re
import smtplib

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.core.mail.message import make_msgid

from .. import failover
from ..html_email import render_html
from .base import Provider, SendResult

logger = logging.getLogger("apps.notifications.email")


def reply_to_address(cfg, fallback=None):
    """Reply-to for every outgoing email: the one saved in Email settings (for the backup service:
    the main service's), else WS_REPLY_TO (info@wikischolar.bd by default). Empty means replies go to
    the From address."""
    for row in (cfg, fallback):
        if row and row.reply_to:
            return row.reply_to
    return settings.WIKISCHOLAR["REPLY_TO"] or ""


def _about_the_address(exc):
    """True when the server refused this particular address (unknown user, bad syntax: SMTP 501 / 553
    or an enhanced code 5.1.x). That says nothing about the service itself, so the main service is
    not rested for it. Every other refusal (sending limit, policy block, "try again later") is about
    the service. An API provider's refusal of one address (backends.RecipientRefused) counts too."""
    from ..backends import RecipientRefused
    if isinstance(exc, RecipientRefused):
        return True
    if not isinstance(exc, smtplib.SMTPRecipientsRefused) or not exc.recipients:
        return False
    for code, reply in exc.recipients.values():
        text = reply.decode("utf-8", "replace") if isinstance(reply, bytes) else str(reply)
        if code not in (501, 553) and not re.match(r"\s*5\.1\.\d", text):
            return False
    return True


class DjangoMailProvider(Provider):
    """Sends through the credentials a Super Admin saved on Dashboard -> Email settings
    (Brevo / Gmail / any SMTP) when active; otherwise Django's EMAIL_BACKEND from env.

    With `purpose` set and a backup service switched on, an email the main service fails to send is
    retried once through the backup, so registration keeps working while the main service is
    blocked or down (see send() and ../failover.py)."""
    name = "django-mail"
    backup_name = "django-mail-backup"  # recorded on the log row when the backup service sent the email
    handles_backup = True               # services._deliver may pass `purpose`

    def send(self, destination, body, subject="", html=None, purpose=None):
        """Sends the text as the plain part plus a branded HTML part (`html`, or built from the text).

        purpose: None = the main service only (also used to test a saved configuration);
        "transactional" (verification code, confirmation, change notice) or "bulk" = the email may be
        retried through the backup service. Bulk messages use the backup only when its "also for
        bulk messages" box is ticked. "backup_only" = the backup service alone, e.g. for a code the
        receiving server blocked when the main service sent it; the main service's rest is untouched."""
        from ..models import EmailSettings
        main = EmailSettings.active()
        if purpose == "backup_only":
            backup = EmailSettings.backup()
            if backup is None:
                return SendResult(ok=False, error="No backup email service is switched on.")
            result, _ = self._attempt(backup, destination, body, subject, html, reply_fallback=main)
            if result.ok:
                result.provider = self.backup_name
            return result
        backup = EmailSettings.backup() if purpose else None
        if backup is not None and purpose == "bulk" and not backup.backup_for_bulk:
            backup = None
        if backup is None:  # exactly as before there was a backup service
            return self._attempt(main, destination, body, subject, html, guard_setup=False)[0]

        def send_main():
            return self._attempt(main, destination, body, subject, html)

        def send_backup():
            result, exc = self._attempt(backup, destination, body, subject, html, reply_fallback=main)
            if result.ok:
                result.provider = self.backup_name
            return result, exc

        resting, failure_on_record = failover.look()
        # Receiving servers keep blocking the main service's emails to this address's provider (see
        # failover.note_block): the backup goes first, like while the main service rests.
        cooldown = None if resting else failover.cooling_for(destination)
        if not resting and not cooldown:
            result, exc = send_main()
            if result.ok:
                if failure_on_record:  # it works again: note the recovery
                    failover.main_ok()
                return result
            if not _about_the_address(exc):
                failover.main_failed(result.error)
            logger.warning("Main email service failed (%s); retrying through the backup service", result.error)
            second, _ = send_backup()
            if second.ok:
                return second
            return SendResult(ok=False, error=f"Main service: {result.error} | Backup service: {second.error}"[:500])

        # The main service failed a short while ago and is resting: the backup goes first. If the
        # backup fails too, the main service is still tried as the last resort (it may work again).
        result, backup_exc = send_backup()
        if result.ok:
            return result
        if cooldown and not _about_the_address(backup_exc):
            failover.backup_failed(cooldown["group"])
        logger.warning("Backup email service failed (%s); trying the main service", result.error)
        last, exc = send_main()
        if last.ok:
            failover.main_ok()
            return last
        if not _about_the_address(exc):
            failover.main_failed(last.error)
        return SendResult(ok=False, error=f"Backup service: {result.error} | Main service: {last.error}"[:500])

    def _attempt(self, cfg, destination, body, subject, html, reply_fallback=None, guard_setup=True):
        """One try through `cfg` (an EmailSettings row; None = the server's default email settings).
        Returns (SendResult, the exception or None). A sending error is always returned, never
        raised. A set-up error (e.g. saved credentials that can't be read) is returned too, unless
        guard_setup is False: without a backup service it is raised, as it always was."""
        try:
            from_email = cfg.from_header if cfg else settings.DEFAULT_FROM_EMAIL
            domain = (cfg.from_email if cfg else from_email).rsplit("@", 1)[-1].strip("> ") or "wikischolar.bd"
            msg_id = make_msgid(domain=domain)
            reply_to = reply_to_address(cfg, reply_fallback)
            msg = EmailMultiAlternatives(subject=subject, body=body, from_email=from_email, to=[destination],
                                         headers={"Message-ID": msg_id}, connection=cfg.connection() if cfg else None,
                                         reply_to=[reply_to] if reply_to else None)
            msg.attach_alternative(html or render_html(body, subject=subject), "text/html")
        except Exception as exc:
            if not guard_setup:
                raise
            return SendResult(ok=False, error=f"Email settings could not be used: {exc}"[:500]), exc
        try:
            msg.send(fail_silently=False)
        except Exception as exc:  # isolate provider failures from the caller
            return SendResult(ok=False, error=str(exc)[:500]), exc
        # Brevo's HTTPS API assigns its own message ID (used by its delivery webhooks); SMTP keeps ours.
        provider_id = getattr(msg, "provider_message_id", "") or msg_id
        return SendResult(ok=True, provider_message_id=provider_id.strip("<>")), None
