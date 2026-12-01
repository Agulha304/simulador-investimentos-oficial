"""Envio de e-mail (hoje só a redefinição de senha), com dois backends:

- AppsScriptMailer: Gmail via Google Apps Script (EMAIL_WEBHOOK_URL + EMAIL_WEBHOOK_SECRET): grátis e sem domínio; tem prioridade.
- MailgunMailer: API HTTPS do Mailgun (MAILGUN_API_KEY + MAILGUN_DOMAIN); tem prioridade.
- SmtpMailer: smtplib (STARTTLS na porta 587, SSL direto na 465), configurado por SMTP_* no ambiente.
- LogMailer (fallback sem SMTP_HOST): em desenvolvimento LOGA o link; em produção loga só um aviso, SEM o token.

`send_password_reset` NUNCA levanta exceção (roda em background; falha só é logada, sem e-mail/token no log).
Os testes trocam `get_mailer` por um mailer falso.
"""
import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
from typing import Protocol

import httpx

from backend.config import get_settings

log = logging.getLogger(__name__)

RESET_SUBJECT = "Redefinição de senha - SimulaInvest"


def build_reset_link(token: str) -> str:
    return f"{get_settings().app_base_url.rstrip('/')}/redefinir-senha?token={token}"


def build_reset_body(name: str, link: str) -> str:
    return (
        f"Olá, {name}!\n\n"
        "Recebemos um pedido para redefinir a senha da sua conta no SimulaInvest.\n"
        "Para criar uma nova senha, acesse o link abaixo:\n\n"
        f"{link}\n\n"
        "Este link é válido por 1 hora e só pode ser usado uma vez.\n\n"
        "Se não foi você quem pediu, ignore este e-mail: sua senha continua a mesma.\n"
    )


class Mailer(Protocol):
    def send_password_reset(self, to_email: str, name: str, token: str) -> None: ...


class SmtpMailer:
    def send_password_reset(self, to_email: str, name: str, token: str) -> None:
        s = get_settings()
        msg = EmailMessage()
        msg["Subject"] = RESET_SUBJECT
        sender = s.smtp_from or s.smtp_user
        msg["From"] = sender
        msg["To"] = to_email
        msg.set_content(build_reset_body(name, build_reset_link(token)))
        ctx = ssl.create_default_context()
        try:
            if s.smtp_port == 465:
                server: smtplib.SMTP = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=15, context=ctx)
            else:
                server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15)
            with server:
                if s.smtp_port != 465 and s.smtp_starttls:
                    server.starttls(context=ctx)
                if s.smtp_user:
                    server.login(s.smtp_user, s.smtp_password)
                server.send_message(msg, from_addr=parseaddr(sender)[1] or sender)
        except Exception as exc:   # noqa: BLE001 - nunca vazar token/e-mail no log
            log.error("falha ao enviar e-mail de redefinição de senha (%s)", type(exc).__name__)


class AppsScriptMailer:
    """Envia pelo Gmail do dono do site através de um pequeno app do Google Apps Script (HTTPS): sem domínio, sem SMTP."""

    def send_password_reset(self, to_email: str, name: str, token: str) -> None:
        s = get_settings()
        try:
            r = httpx.post(s.email_webhook_url, timeout=30, follow_redirects=True,
                           json={"secret": s.email_webhook_secret, "to": to_email, "subject": RESET_SUBJECT, "name": "SimulaInvest",
                                 "body": build_reset_body(name, build_reset_link(token))})
            ok = r.status_code < 400
            try:
                ok = ok and bool(r.json().get("ok"))
            except Exception:       # noqa: BLE001 - resposta que não é JSON (página de erro do Google)
                ok = False
            if not ok:
                log.error("o script do Gmail recusou o e-mail de redefinição de senha (HTTP %s)", r.status_code)
        except Exception as exc:   # noqa: BLE001 - nunca vazar token/e-mail no log
            log.error("falha ao enviar e-mail de redefinição de senha pelo script do Gmail (%s)", type(exc).__name__)


class MailgunMailer:
    """Envia pela API do Mailgun (POST /{domínio}/messages, autenticação básica `api:CHAVE`)."""

    def send_password_reset(self, to_email: str, name: str, token: str) -> None:
        s = get_settings()
        sender = s.mailgun_from or f"SimulaInvest <postmaster@{s.mailgun_domain}>"
        try:
            r = httpx.post(f"{s.mailgun_base_url.rstrip('/')}/{s.mailgun_domain}/messages", auth=("api", s.mailgun_api_key), timeout=15,
                           data={"from": sender, "to": to_email, "subject": RESET_SUBJECT, "text": build_reset_body(name, build_reset_link(token))})
            if r.status_code >= 400:     # 401 = chave errada; 403 = domínio sandbox só envia para destinatários autorizados
                log.error("Mailgun recusou o e-mail de redefinição de senha (HTTP %s)", r.status_code)
        except Exception as exc:   # noqa: BLE001 - nunca vazar token/e-mail no log
            log.error("falha ao enviar e-mail de redefinição de senha pelo Mailgun (%s)", type(exc).__name__)


class LogMailer:
    def send_password_reset(self, to_email: str, name: str, token: str) -> None:
        if get_settings().environment.lower() == "production":
            log.warning("e-mail não configurado (Mailgun/SMTP): e-mail de redefinição NÃO enviado")
            return
        log.info("[dev] link de redefinição de senha para %s: %s", to_email, build_reset_link(token))


def get_mailer() -> Mailer:
    s = get_settings()
    if s.email_webhook_url and s.email_webhook_secret:
        return AppsScriptMailer()
    if s.mailgun_api_key and s.mailgun_domain:
        return MailgunMailer()
    return SmtpMailer() if s.smtp_host else LogMailer()


def send_password_reset_safe(to_email: str, name: str, token: str) -> None:
    """Usado como tarefa de background: captura qualquer erro."""
    try:
        get_mailer().send_password_reset(to_email, name, token)
    except Exception as exc:   # noqa: BLE001
        log.error("erro inesperado no envio do e-mail de redefinição (%s)", type(exc).__name__)
