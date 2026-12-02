from dataclasses import dataclass


@dataclass
class SendResult:
    ok: bool
    provider_message_id: str = ""
    error: str = ""
    provider: str = ""  # set when it differs from the provider's own name (e.g. the backup email service)


class Provider:
    """Providers receive only what is needed to deliver: destination + content."""
    name = "base"

    def send(self, destination, body, subject="", html=None):  # html: email only
        raise NotImplementedError
