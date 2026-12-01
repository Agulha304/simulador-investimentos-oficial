"""Esqueci a senha SEM e-mail: código de recuperação gerado no cadastro."""
A = "/api/auth"


def _register(client, email="rec@example.com"):
    r = client.post(f"{A}/register", json={"email": email, "name": "Rec", "password": "segredo123"})
    assert r.status_code == 201, r.text
    return r.json()


def _login(client, email, pw):
    return client.post(f"{A}/login", json={"email": email, "password": pw})


def test_register_gives_code_and_it_resets_the_password(client):
    reg = _register(client)
    code = reg["recovery_code"]
    assert len(code.replace("-", "")) == 16 and code.count("-") == 3
    h = {"Authorization": f"Bearer {reg['access_token']}"}
    assert client.get(f"{A}/me", headers=h).json()["has_recovery_code"] is True
    assert _login(client, "rec@example.com", "segredo123").json().get("recovery_code") is None       # o login não mostra o código
    r = client.post(f"{A}/reset-with-code", json={"email": "REC@example.com", "recovery_code": code.lower().replace("-", " "), "new_password": "novasenha456"})
    assert r.status_code == 200, r.text
    assert _login(client, "rec@example.com", "segredo123").status_code == 401
    assert _login(client, "rec@example.com", "novasenha456").status_code == 200
    new = r.json()["recovery_code"]
    assert new != code
    assert client.post(f"{A}/reset-with-code", json={"email": "rec@example.com", "recovery_code": code, "new_password": "outrasenha789"}).status_code == 400   # o usado foi queimado
    assert client.post(f"{A}/reset-with-code", json={"email": "rec@example.com", "recovery_code": new, "new_password": "outrasenha789"}).status_code == 200


def test_wrong_code_or_unknown_email_get_the_same_error(client):
    _register(client)
    a = client.post(f"{A}/reset-with-code", json={"email": "rec@example.com", "recovery_code": "AAAA-BBBB-CCCC-DDDD", "new_password": "novasenha456"})
    b = client.post(f"{A}/reset-with-code", json={"email": "ninguem@example.com", "recovery_code": "AAAA-BBBB-CCCC-DDDD", "new_password": "novasenha456"})
    assert a.status_code == b.status_code == 400 and a.json() == b.json()
    assert _login(client, "rec@example.com", "segredo123").status_code == 200


def test_guessing_is_rate_limited(client):
    _register(client)
    codes = [client.post(f"{A}/reset-with-code", json={"email": "rec@example.com", "recovery_code": "AAAA-BBBB-CCCC-DDD" + c, "new_password": "novasenha456"}).status_code
             for c in "ABCDEFGHIJ"]
    assert codes[:8] == [400] * 8 and 429 in codes[8:]


def test_logged_in_user_can_generate_a_new_code_with_password(client, auth_headers):
    assert client.get(f"{A}/me", headers=auth_headers).json()["has_recovery_code"] is True
    assert client.post(f"{A}/recovery-code", headers=auth_headers, json={"password": "errada"}).status_code == 400
    r = client.post(f"{A}/recovery-code", headers=auth_headers, json={"password": "segredo123"})
    assert r.status_code == 200, r.text
    new = r.json()["recovery_code"]
    assert client.post(f"{A}/reset-with-code", json={"email": "ana@example.com", "recovery_code": new, "new_password": "novasenha456"}).status_code == 200


def test_options_say_recovery_code_is_always_available(client):
    o = client.get(f"{A}/recovery-options").json()
    assert o["recovery_code"] is True and o["email"] in (True, False)
