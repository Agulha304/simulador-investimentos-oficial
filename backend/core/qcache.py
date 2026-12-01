"""Cache de consultas válido SÓ dentro de um bloco `with scope(db):` (hoje: o fechamento do mês).

O fechamento faz centenas de idas ao banco em sequência; com o banco longe (hospedagem em outra região) cada ida custa dezenas de
milissegundos e o mês pode estourar o tempo da requisição. Dentro do bloco, consultas que se repetem (conta da empresa, conta pessoal,
perfil da partida, trava da carteira) rodam uma vez só. Fora do bloco nada é guardado: `memo` apenas chama a função."""
from contextlib import contextmanager

_KEY = "_qcache"


@contextmanager
def scope(db):
    if _KEY in db.info:                      # bloco aninhado: reaproveita o do pai
        yield db.info[_KEY]
        return
    db.info[_KEY] = {}
    try:
        yield db.info[_KEY]
    finally:
        db.info.pop(_KEY, None)


def active(db) -> dict | None:
    return db.info.get(_KEY)


def memo(db, key, loader):
    """Devolve o valor guardado para `key` (ou o calcula e guarda). Resultados `None` não são guardados."""
    c = db.info.get(_KEY)
    if c is None:
        return loader()
    if key in c:
        return c[key]
    v = loader()
    if v is not None:
        c[key] = v
    return v
