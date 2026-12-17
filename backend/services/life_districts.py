"""Onde você mora (estado/distrito): trânsito (horas gastas no deslocamento de quem trabalha presencial), oferta de vagas presenciais
e faculdades (só dá para cursar uma faculdade de outro distrito se você se mudar para lá). O home office não depende do lugar."""

# chave -> (nome, trânsito 0..1, oferta de trabalho presencial 0..1)
DISTRICTS = {
    "SP": ("São Paulo (capital)", 0.95, 1.00),
    "RJ": ("Rio de Janeiro", 0.80, 0.85),
    "MG": ("Belo Horizonte (MG)", 0.55, 0.70),
    "RS": ("Porto Alegre (RS)", 0.45, 0.65),
    "PR": ("Curitiba (PR)", 0.40, 0.65),
    "SC": ("Florianópolis (SC)", 0.35, 0.55),
    "DF": ("Brasília (DF)", 0.50, 0.70),
    "PE": ("Recife (PE)", 0.65, 0.50),
    "CE": ("Fortaleza (CE)", 0.50, 0.45),
}
DEFAULT = "SP"
MOVE_COST = 2500            # mudança entre distritos
COMMUTE_HOURS_MAX = 16      # horas/mês de deslocamento no trânsito mais pesado (só quem trabalha presencial)


def get(key: str | None) -> tuple[str, float, float]:
    return DISTRICTS.get(key or DEFAULT, DISTRICTS[DEFAULT])


def of(p) -> str:
    k = (getattr(p, "extra", None) or {}).get("district")
    return k if k in DISTRICTS else DEFAULT


def commute_hours(key: str, onsite_jobs: int) -> int:
    return int(round(get(key)[1] * COMMUTE_HOURS_MAX)) if onsite_jobs else 0
