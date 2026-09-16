"""Mail orchestration: ports only, no I/O of its own."""

from __future__ import annotations

from urllib.parse import quote

from vidrezo.config import Config
from vidrezo.ports import Mail, Mailer


def send_sign_in_mail(
    *, mailer: Mailer, config: Config, email: str, token: str, has_account: bool
) -> None:
    if not has_account:
        copy = config.setting("mail", "no_account")
        mailer.send(Mail(to=email, subject=copy["subject"], body=copy["body"]))
        return

    copy = config.setting("mail", "magic_link")
    link = "{base}{path}?token={token}".format(
        base=config.setting("web", "base_url"),
        path=config.setting("web", "sign_in_path"),
        token=quote(token, safe=""),
    )
    body = copy["body"].format(
        link=link,
        expires_minutes=config.setting("magic_link", "token_ttl_seconds") // 60,
    )
    mailer.send(Mail(to=email, subject=copy["subject"], body=body))
