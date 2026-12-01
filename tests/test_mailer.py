"""Envio do e-mail de redefinição de senha: escolha do backend (Mailgun > SMTP > log) e chamada à API do Mailgun."""
import httpx

from backend.config import get_settings
from backend.services import mailer


def _set(monkeypatch, **kw):
    s = get_settings()
    for k, v in kw.items():
        monkeypatch.setattr(s, k, v)


def test_backend_choice_prefers_mailgun_then_smtp_then_log(monkeypatch):
    _set(monkeypatch, mailgun_api_key="", mailgun_domain="", smtp_host="")
    assert isinstance(mailer.get_mailer(), mailer.LogMailer)
    _set(monkeypatch, smtp_host="smtp.exemplo.com")
    assert isinstance(mailer.get_mailer(), mailer.SmtpMailer)
    _set(monkeypatch, mailgun_api_key="key-123", mailgun_domain="mg.exemplo.com")
    assert isinstance(mailer.get_mailer(), mailer.MailgunMailer)
    _set(monkeypatch, mailgun_domain="")                              # chave sem domínio: não usa o Mailgun
    assert isinstance(mailer.get_mailer(), mailer.SmtpMailer)


def test_mailgun_posts_the_reset_link_with_basic_auth(monkeypatch):
    _set(monkeypatch, mailgun_api_key="key-123", mailgun_domain="mg.exemplo.com", mailgun_from="", app_base_url="https://site.exemplo.com",
         mailgun_base_url="https://api.mailgun.net/v3")
    seen = {}

    def fake_post(url, **kw):
        seen.update(url=url, **kw)
        return httpx.Response(200, json={"id": "x"})

    monkeypatch.setattr(mailer.httpx, "post", fake_post)
    mailer.MailgunMailer().send_password_reset("ana@example.com", "Ana", "TOKEN123")
    assert seen["url"] == "https://api.mailgun.net/v3/mg.exemplo.com/messages"
    assert seen["auth"] == ("api", "key-123")
    d = seen["data"]
    assert d["to"] == "ana@example.com" and d["from"] == "SimulaInvest <postmaster@mg.exemplo.com>"
    assert "https://site.exemplo.com/redefinir-senha?token=TOKEN123" in d["text"]


def test_mailgun_failures_never_raise_nor_leak_the_token(monkeypatch, caplog):
    _set(monkeypatch, mailgun_api_key="key-123", mailgun_domain="mg.exemplo.com")
    monkeypatch.setattr(mailer.httpx, "post", lambda *a, **k: httpx.Response(403, json={"message": "Sandbox"}))
    mailer.MailgunMailer().send_password_reset("ana@example.com", "Ana", "TOKEN123")             # 403: só loga
    def boom(*a, **k): raise httpx.ConnectError("sem rede")
    monkeypatch.setattr(mailer.httpx, "post", boom)
    mailer.send_password_reset_safe("ana@example.com", "Ana", "TOKEN123")                       # exceção: só loga
    assert "TOKEN123" not in caplog.text and "ana@example.com" not in caplog.text


def test_apps_script_has_priority_and_posts_json_following_redirects(monkeypatch):
    _set(monkeypatch, email_webhook_url="https://script.google.com/macros/s/AAA/exec", email_webhook_secret="seg", mailgun_api_key="k", mailgun_domain="d.com",
         app_base_url="https://site.exemplo.com")
    assert isinstance(mailer.get_mailer(), mailer.AppsScriptMailer)
    seen = {}

    def fake_post(url, **kw):
        seen.update(url=url, **kw)
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(mailer.httpx, "post", fake_post)
    mailer.AppsScriptMailer().send_password_reset("ana@example.com", "Ana", "TOKEN123")
    assert seen["url"] == "https://script.google.com/macros/s/AAA/exec" and seen["follow_redirects"] is True
    j = seen["json"]
    assert j["secret"] == "seg" and j["to"] == "ana@example.com" and "redefinir-senha?token=TOKEN123" in j["body"]


def test_apps_script_failures_never_raise_nor_leak(monkeypatch, caplog):
    _set(monkeypatch, email_webhook_url="https://script.google.com/macros/s/AAA/exec", email_webhook_secret="seg")
    monkeypatch.setattr(mailer.httpx, "post", lambda *a, **k: httpx.Response(200, text="<html>erro</html>"))
    mailer.AppsScriptMailer().send_password_reset("ana@example.com", "Ana", "TOKEN123")
    monkeypatch.setattr(mailer.httpx, "post", lambda *a, **k: httpx.Response(200, json={"ok": False, "error": "forbidden"}))
    mailer.AppsScriptMailer().send_password_reset("ana@example.com", "Ana", "TOKEN123")
    def boom(*a, **k): raise httpx.ConnectError("sem rede")
    monkeypatch.setattr(mailer.httpx, "post", boom)
    mailer.send_password_reset_safe("ana@example.com", "Ana", "TOKEN123")
    assert "TOKEN123" not in caplog.text and "ana@example.com" not in caplog.text and "seg" not in caplog.text
