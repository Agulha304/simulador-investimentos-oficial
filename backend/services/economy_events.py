"""Catálogo de eventos (dados). Para criar um evento novo basta acrescentar uma `EventDef`: sem tocar no motor.

Campos:
  prob        probabilidade-base por mês (multiplicada pelo retorno de `cond`; 0 = impossível)
  cond        função (macro: dict, ctx: dict) -> float em [0, +inf) — coerência: crise é mais provável com confiança baixa...
  effects     modificadores enquanto o evento está ativo (somas simples, nunca acumulam em cascata):
                inflation/interest/unemployment/growth/demand/confidence (offsets sobre o estado latente)
                prices {categoria: pp ao mês} · assets_pct (%/mês nos imóveis) · assets_all_pct (%/mês em todos os bens)
                company_demand_pct · supplier_pct (empresas do escopo) · income_pct (sobre o salário do usuário)
                life {health, wellbeing, satisfaction} (aplicado uma vez, ao ativar)
                oneoff [{kind, amount, price_cat, label, target}] (despesas/receitas únicas no mês de início)
  options     eventos com decisão: cada opção tem `hint` (o que o usuário vê) e `outcomes` (resultados incertos, ocultos).
"""
from dataclasses import dataclass, field
from typing import Callable


@dataclass(frozen=True)
class Outcome:
    prob: float
    text: str
    effects: dict
    duration: int = 1


@dataclass(frozen=True)
class Option:
    key: str
    label: str
    hint: str
    outcomes: tuple[Outcome, ...]
    cost: int = 0                     # R$ de referência cobrados do usuário (pessoal) ao escolher
    default: bool = False             # aplicada automaticamente se o mês virar sem decisão


@dataclass(frozen=True)
class EventDef:
    key: str
    name: str
    description: str
    category: str                     # ECONOMIC | PERSONAL | BUSINESS
    scope: str                        # WORLD | SECTOR | USER | COMPANY
    positive: bool
    intensity: int
    duration: tuple[int, int]
    prob: float
    cond: Callable[[dict, dict], float] = lambda m, c: 1.0
    effects: dict = field(default_factory=dict)
    options: tuple[Option, ...] = ()
    sectors: tuple[str, ...] = ()     # segmentos possíveis (SECTOR); vazio = todos
    company_needs: str = ""           # COMPANY: só empresas com 'employees' ou 'partners'
    co_prob: Callable | None = None   # imprevisto POR EMPRESA (fase 5): (db, empresa, mês) -> prob. mensal; sorteado em `_spawn_incidents`


def _lo_conf(m, c): return 2.5 if m["confidence"] < 40 else 1.0 if m["confidence"] < 55 else 0.2
def _hi_conf(m, c): return 2.0 if m["confidence"] > 60 and m["growth"] < 3.5 else 0.6 if m["confidence"] > 45 else 0.1
def _hi_infl(m, c): return 3.0 if m["inflation"] > 7 else 1.5 if m["inflation"] > 5 else 0.2
def _hi_unemp(m, c): return 3.0 if m["unemployment"] > 11 else 1.0 if m["unemployment"] > 8 else 0.15
def _has_company(m, c): return 1.0 if c["companies"] else 0.0
def _sick(m, c): return 3.0 if c["health"] < 50 else 1.0 if c["health"] < 70 else 0.5
def _employed(m, c): return 1.0 if c["salary"] > 0 else 0.0
def _stable(m, c): return 1.0 if c["salary"] > 0 and c["months"] >= 6 and c["work_level"] != "REDUCED" else 0.0
def _family(m, c): return 1.5 if c["children"] or c["partner"] else 0.6
def _renting(m, c): return 1.0 if c["housing_kind"] in ("RENT", "SHARED") else 0.0


def _inc(name: str) -> Callable:
    """Probabilidade mensal de um imprevisto POR EMPRESA (importação tardia: `company_incidents` usa o serviço de empresas)."""
    def f(db, c, ref):
        from backend.services import company_incidents
        return getattr(company_incidents, name)(db, c, ref)
    return f


CATALOG: tuple[EventDef, ...] = (
    EventDef("processo_trabalhista", "Funcionário processa a empresa", "Um funcionário entrou com um processo trabalhista pedindo verbas. Como reagir?",
             "BUSINESS", "COMPANY", False, 2, (1, 1), 0.0, lambda m, c: _has_employees(m, c) * (1.6 if m["unemployment"] > 10 else 1.0),
             co_prob=lambda db, c, ref: _inc("lawsuit_prob")(db, c, ref), company_needs="employees",
             options=(Option("acordo", "Fazer um acordo", "Paga agora e encerra o assunto.", (Outcome(1.0, "Acordo fechado: o processo foi encerrado.", {"company_oneoff": {"payroll_mult": 2.0, "label": "Acordo trabalhista"}}, 1),)),
                      Option("contestar", "Contestar na justiça", "Advogado custa; você pode ganhar ou perder feio.",
                             (Outcome(0.5, "Você ganhou o processo e só pagou o advogado.", {"company_oneoff": {"payroll_mult": 0.5, "label": "Advogado (processo trabalhista)"}}, 1),
                              Outcome(0.5, "Você perdeu: indenização maior e advogado.", {"company_oneoff": {"payroll_mult": 3.5, "label": "Condenação trabalhista e advogado"}}, 1))),
                      Option("ignorar", "Deixar correr", "Sem resposta, o risco é maior.", (Outcome(1.0, "Sem defesa, a empresa foi condenada à revelia.", {"company_oneoff": {"payroll_mult": 4.0, "label": "Condenação trabalhista (revelia)"}}, 1),), default=True))),
    EventDef("calote_socio", "Sócio dá um calote na sociedade", "Um sócio retirou dinheiro da empresa e sumiu com a sua parte. O que fazer?",
             "BUSINESS", "COMPANY", False, 3, (1, 1), 0.010, lambda m, c: _has_partners(m, c) * 1.0, effects={"on_spawn": "partner_default"}, company_needs="partners",
             options=(Option("negociar", "Negociar a devolução", "Recupera só uma parte, sem briga.", (Outcome(0.7, "O ex-sócio devolveu uma parte do dinheiro.", {"company_income": {"loss_mult": 0.4, "label": "Devolução negociada do ex-sócio"}}, 1),
                                                                                                    Outcome(0.3, "O ex-sócio não respondeu mais.", {}, 1))),
                      Option("processar", "Processar o ex-sócio", "Advogado custa e demora; pode recuperar quase tudo.",
                             (Outcome(0.55, "A justiça determinou o ressarcimento: você recuperou a maior parte.", {"company_oneoff": {"amount": 3000, "label": "Advogado (ação contra sócio)"},
                                                                                                                  "company_income": {"loss_mult": 0.8, "label": "Ressarcimento judicial"}}, 1),
                              Outcome(0.45, "O processo foi perdido e ele não tinha bens para pagar.", {"company_oneoff": {"amount": 3000, "label": "Advogado (ação contra sócio)"}}, 1))),
                      Option("aceitar", "Aceitar o prejuízo", "Segue em frente sem gastar mais.", (Outcome(1.0, "Você aceitou o prejuízo e reorganizou a empresa.", {}, 1),), default=True))),
    EventDef("concorrente_abriu", "Um jogador abriu uma empresa concorrente", "Outro jogador da partida abriu uma empresa no seu ramo. Como reagir?",
             "BUSINESS", "COMPANY", False, 2, (1, 1), 0.0,
             options=(Option("campanha", "Lançar uma campanha", "Gasta com publicidade para manter os clientes; pode não funcionar.",
                             (Outcome(0.65, "A campanha segurou os clientes.", {"company_oneoff": {"amount": 2500, "label": "Campanha contra o concorrente"}}, 1),
                              Outcome(0.35, "A campanha não pegou e você perdeu clientes mesmo assim.", {"company_oneoff": {"amount": 4500, "label": "Campanha e clientes perdidos"}}, 1))),
                      Option("precos", "Baixar os preços", "Promoção certa para segurar a clientela, com margem menor.",
                             (Outcome(1.0, "Você segurou a clientela com preços mais baixos.", {"company_oneoff": {"amount": 1500, "label": "Promoções contra o concorrente"}}, 1),)),
                      Option("ignorar", "Ignorar o concorrente", "Sem custo agora, mas pode perder clientes.",
                             (Outcome(0.6, "O concorrente não fez diferença.", {}, 1),
                              Outcome(0.4, "Parte dos seus clientes migrou para o concorrente.", {"company_oneoff": {"amount": 3000, "label": "Clientes perdidos para o concorrente"}}, 1)), default=True))),
    EventDef("pedido_amizade", "Alguém quer ser seu amigo", "Uma pessoa quer ser sua amiga. Aceita?", "PERSONAL", "USER", True, 1, (1, 1), 0.0,
             options=(Option("aceitar", "Aceitar a amizade", "Vocês passam a ser amigos.", (Outcome(1.0, "Vocês agora são amigos.", {"social": {"do": "accept"}}, 1),)),
                      Option("recusar", "Recusar", "Educadamente, sem mágoas (ou quase).", (Outcome(1.0, "Você recusou o pedido.", {"social": {"do": "decline"}}, 1),), default=True))),
    EventDef("pedido_namoro", "Pedido de namoro", "Alguém quer namorar você. Aceita?", "PERSONAL", "USER", True, 2, (1, 1), 0.0,
             options=(Option("aceitar", "Aceitar o pedido", "Vocês começam a namorar.", (Outcome(1.0, "Vocês começaram a namorar.", {"social": {"do": "accept"}}, 1),)),
                      Option("recusar", "Recusar", "A pessoa vai ficar chateada.", (Outcome(1.0, "Você recusou o pedido de namoro.", {"social": {"do": "decline"}}, 1),), default=True))),
    EventDef("pedido_casamento", "Pedido de casamento", "Sua pessoa especial quer se casar com você. Aceita?", "PERSONAL", "USER", True, 3, (1, 1), 0.0,
             options=(Option("aceitar", "Aceitar o pedido", "Vocês se casam.", (Outcome(1.0, "Vocês se casaram!", {"social": {"do": "accept"}}, 1),)),
                      Option("recusar", "Recusar", "Vai doer na relação.", (Outcome(1.0, "Você recusou o pedido de casamento.", {"social": {"do": "decline"}}, 1),), default=True))),
    EventDef("oportunidade_contato", "Um contato tem uma oportunidade", "Alguém da sua rede de contatos oferece uma oportunidade de ganhar dinheiro.", "PERSONAL", "USER", True, 1, (1, 1), 0.0,
             options=(Option("aceitar", "Aceitar a oportunidade", "Pode render um dinheiro extra; nem tudo dá certo.",
                             (Outcome(0.7, "Deu certo: você ganhou um dinheiro extra e fortaleceu o contato.", {"oneoff": [{"kind": "INCOME", "amount": 2200, "price_cat": "lazer", "label": "Oportunidade de um contato"}], "social": {"do": "boost"}}, 1),
                              Outcome(0.3, "Não deu em nada, mas o contato continua bom.", {"social": {"do": "boost"}}, 1))),
                      Option("recusar", "Recusar", "Sem compromisso.", (Outcome(1.0, "Você recusou a oferta.", {}, 1),), default=True))),
    # ------------------------------------------------------------ macroeconomia / mundo
    EventDef("crescimento", "Crescimento econômico acelerado", "A economia aquece: mais consumo, emprego e confiança.",
             "ECONOMIC", "WORLD", True, 2, (6, 10), 0.07, _hi_conf,
             {"growth": 1.6, "demand": 7, "confidence": 8, "unemployment": -1.2, "assets_pct": 0.15}),
    EventDef("crise", "Crise econômica", "Recessão: queda de atividade, desemprego em alta e confiança em baixa.",
             "ECONOMIC", "WORLD", False, 3, (8, 14), 0.045, _lo_conf,
             {"growth": -3.5, "demand": -14, "confidence": -22, "unemployment": 3.5, "assets_pct": -0.3, "assets_all_pct": -0.15}),
    EventDef("alta_juros", "Alta de juros", "O banco central eleva os juros para conter a inflação: crédito mais caro.",
             "ECONOMIC", "WORLD", False, 2, (5, 9), 0.07, _hi_infl,
             {"interest": 3.5, "demand": -3, "assets_pct": -0.2}),
    EventDef("queda_juros", "Queda de juros", "Juros menores barateiam o crédito e estimulam o consumo.",
             "ECONOMIC", "WORLD", True, 2, (5, 9), 0.05, lambda m, c: 2.0 if m["inflation"] < 4 and m["interest"] > 9 else 0.1,
             {"interest": -2.8, "demand": 3, "assets_pct": 0.2}),
    EventDef("alta_alimentos", "Alta no preço dos alimentos", "Safra ruim e frete caro pressionam supermercados e restaurantes.",
             "ECONOMIC", "WORLD", False, 2, (3, 6), 0.08, lambda m, c: 1.5 if m["inflation"] > 5 else 1.0,
             {"prices": {"alimentacao": 1.1}, "inflation": 1.0, "confidence": -3}),
    EventDef("alta_energia", "Alta da energia", "Bandeira tarifária vermelha encarece energia e transporte.",
             "ECONOMIC", "WORLD", False, 2, (3, 6), 0.05, lambda m, c: 1.0,
             {"prices": {"energia": 1.6, "transporte": 0.4}, "inflation": 0.8}),
    EventDef("queda_insumos", "Queda no custo de insumos", "Cadeias de fornecimento normalizadas reduzem custos.",
             "ECONOMIC", "WORLD", True, 1, (3, 6), 0.06, lambda m, c: 1.0,
             {"prices": {"insumos": -0.7, "materiais_construcao": -0.5}, "inflation": -0.5}),
    EventDef("valorizacao_imoveis", "Valorização dos imóveis", "Demanda por moradia aquece o mercado imobiliário.",
             "ECONOMIC", "WORLD", True, 2, (6, 12), 0.05, lambda m, c: 1.8 if m["interest"] < 9.5 else 0.7,
             {"assets_pct": 0.55, "prices": {"moradia": 0.3}}),
    EventDef("desvalorizacao_ativos", "Desvalorização de ativos", "Aversão a risco derruba o preço de bens e imóveis.",
             "ECONOMIC", "WORLD", False, 2, (4, 8), 0.04, _lo_conf,
             {"assets_all_pct": -0.55, "assets_pct": -0.3, "confidence": -4}),
    EventDef("queda_demanda", "Queda geral da demanda", "Os consumidores seguram os gastos.",
             "ECONOMIC", "WORLD", False, 2, (3, 6), 0.05, _lo_conf,
             {"demand": -9, "confidence": -5}),
    EventDef("alta_setor", "Aumento da demanda no setor", "Uma tendência de consumo aquece um segmento.",
             "ECONOMIC", "SECTOR", True, 2, (3, 6), 0.07, lambda m, c: 1.0,
             {"company_demand_pct": 14}),
    EventDef("crise_setor", "Crise no setor", "Um segmento específico enfrenta queda de vendas.",
             "ECONOMIC", "SECTOR", False, 2, (3, 6), 0.045, lambda m, c: 1.0,
             {"company_demand_pct": -13}),
    EventDef("alta_educacao_saude", "Reajuste de mensalidades e planos", "Escolas e planos de saúde reajustam acima da inflação.",
             "ECONOMIC", "WORLD", False, 1, (2, 4), 0.05, _hi_infl,
             {"prices": {"educacao": 0.9, "saude": 0.9}}),
    EventDef("petroleo", "Descoberta de grande reserva de petróleo", "Mais oferta de energia: combustíveis e energia ficam mais baratos.",
             "ECONOMIC", "WORLD", True, 2, (6, 12), 0.015, lambda m, c: 1.0,
             {"prices": {"combustiveis": -0.9, "energia": -0.4}, "growth": 0.6, "confidence": 3, "assets_all_pct": 0.1}),
    EventDef("avanco_tecnologico", "Avanço tecnológico", "Uma nova tecnologia reduz custos de produção em vários setores.",
             "ECONOMIC", "WORLD", True, 1, (8, 14), 0.015, lambda m, c: 1.0,
             {"prices": {"insumos": -0.3, "servicos": -0.1}, "growth": 0.5, "confidence": 2}),
    EventDef("safra_recorde", "Safra agrícola excepcional", "Boa colheita derruba o preço dos alimentos.",
             "ECONOMIC", "WORLD", True, 1, (4, 8), 0.025, lambda m, c: 1.0, {"prices": {"alimentacao": -0.7}, "inflation": -0.4}),
    EventDef("quebra_safra", "Quebra de safra", "Clima adverso destrói parte da colheita e os alimentos sobem.",
             "ECONOMIC", "WORLD", False, 2, (4, 8), 0.022, lambda m, c: 1.0, {"prices": {"alimentacao": 1.2}, "inflation": 0.6, "confidence": -2}),
    EventDef("conflito_internacional", "Conflito internacional", "Tensão geopolítica sacode mercados e preços de energia.",
             "ECONOMIC", "WORLD", False, 2, (4, 9), 0.012, lambda m, c: 1.0,
             {"prices": {"energia": 0.9, "combustiveis": 1.3}, "confidence": -4, "assets_all_pct": -0.5, "inflation": 0.5}),
    EventDef("guerra_comercial", "Mudança nas relações comerciais", "Novas tarifas encarecem produtos importados.",
             "ECONOMIC", "WORLD", False, 1, (6, 12), 0.012, lambda m, c: 1.0,
             {"prices": {"importados": 0.9, "insumos": 0.3}, "growth": -0.3}),
    EventDef("infraestrutura", "Grande investimento em infraestrutura", "Obras públicas aquecem a construção e o emprego.",
             "ECONOMIC", "WORLD", True, 1, (8, 16), 0.012, lambda m, c: 1.0,
             {"growth": 0.5, "unemployment": -0.5, "prices": {"materiais_construcao": 0.3}, "assets_pct": 0.1}),
    EventDef("nova_regulamentacao", "Nova regulamentação", "Regras novas elevam custos de conformidade para serviços.",
             "ECONOMIC", "WORLD", False, 1, (6, 12), 0.015, lambda m, c: 1.0, {"prices": {"servicos": 0.25, "saude": 0.15}}),
    # ------------------------------------------------------------ pessoais
    EventDef("despesa_medica", "Despesa médica inesperada", "Consultas, exames e um tratamento fora do orçamento.",
             "PERSONAL", "USER", False, 2, (1, 1), 0.05, _sick,
             {"oneoff": [{"kind": "EXPENSE", "amount": 1800, "price_cat": "saude", "label": "Despesa médica inesperada"}],
              "life": {"health": 4, "wellbeing": -3}}),
    EventDef("promocao", "Promoção no trabalho", "Seu desempenho foi reconhecido com um reajuste.",
             "PERSONAL", "USER", True, 2, (12, 24), 0.035, _stable,
             {"income_pct": 12, "life": {"satisfaction": 4, "wellbeing": 3}}),
    EventDef("oportunidade_profissional", "Oportunidade profissional", "Um recrutador oferece uma vaga com maior salário.",
             "PERSONAL", "USER", True, 1, (1, 1), 0.04, _employed,
             options=(
                 Option("aceitar", "Aceitar a vaga", "Salário maior, mas adaptação e risco de a empresa não ser o que parece.",
                        (Outcome(0.65, "A proposta é boa: salário maior.", {"job_offer": 18}, 12),
                         Outcome(0.35, "A vaga era pior do que parecia, mas ainda paga um pouco mais.",
                                 {"job_offer": 5, "life": {"wellbeing": -4}}, 6)), cost=0),
                 Option("recusar", "Recusar", "Mantém a estabilidade atual.", (Outcome(1.0, "Você ficou onde está.", {}, 1),), default=True))),
    EventDef("mudanca_emprego", "Mudança de emprego", "Sua empresa passa por reestruturação e propõe um novo cargo.",
             "PERSONAL", "USER", False, 2, (1, 1), 0.03, lambda m, c: _employed(m, c) * (2.0 if m["unemployment"] > 10 else 0.6),
             options=(
                 Option("aceitar", "Aceitar o novo cargo", "Mantém o emprego; a remuneração pode mudar.",
                        (Outcome(0.5, "O novo cargo paga um pouco menos, mas é estável.", {"income_pct": -6}, 12),
                         Outcome(0.5, "O novo cargo trouxe responsabilidades e um reajuste.", {"income_pct": 8}, 12)), default=True),
                 Option("buscar", "Buscar recolocação", "Arriscado: pode demorar, mas pode render mais.",
                        (Outcome(0.45, "Você se recolocou rápido e ganhando mais.", {"income_pct": 15}, 12),
                         Outcome(0.55, "A busca demorou: meses de renda reduzida.", {"income_pct": -35, "life": {"wellbeing": -5}}, 4)), cost=400))),
    EventDef("convite_viagem", "Convite para viajar", "Um grupo de amigos chama você para uma viagem no fim de semana.",
             "PERSONAL", "USER", True, 1, (1, 1), 0.05, lambda m, c: 1.0,
             options=(
                 Option("ir", "Ir com eles", "Gasta, mas fortalece amizades.",
                        (Outcome(0.7, "Viagem inesquecível: laços mais fortes.", {"life": {"wellbeing": 4, "satisfaction": 4}, "relationship_affinity": 4}, 1),
                         Outcome(0.3, "A viagem foi cansativa e cara demais, mas rendeu histórias.", {"life": {"wellbeing": 1, "satisfaction": 1}, "relationship_affinity": 2}, 1)), cost=1200),
                 Option("ficar", "Ficar em casa", "Poupa dinheiro.", (Outcome(1.0, "Você ficou; os amigos sentiram sua falta.", {"relationship_affinity": -2}, 1),), default=True))),
    EventDef("curso_capacitacao", "Curso de capacitação", "Um curso caro promete abrir portas no mercado.",
             "PERSONAL", "USER", True, 1, (1, 1), 0.04, _employed,
             options=(
                 Option("fazer", "Fazer o curso", "Investe agora; o retorno é incerto.",
                        (Outcome(0.55, "O curso valeu: você foi notado e ganhou um reajuste.", {"income_pct": 7, "life": {"satisfaction": 3}}, 12),
                         Outcome(0.45, "O conteúdo foi fraco, mas você conheceu gente boa.", {"life": {"satisfaction": 1}, "meet": {"prob": 0.7, "where": "no curso de capacitação", "interest": "estudos"}}, 3)), cost=900),
                 Option("pular", "Pular", "Sem custo, sem ganho.", (Outcome(1.0, "Você deixou passar.", {}, 1),), default=True))),
    EventDef("carro_problema", "Problema no transporte", "Seu meio de transporte deu problema no pior momento.",
             "PERSONAL", "USER", False, 2, (1, 1), 0.05, lambda m, c: 1.0,
             options=(
                 Option("consertar", "Consertar logo", "Caro, mas resolve de vez.",
                        (Outcome(0.8, "Resolvido sem dor de cabeça.", {}, 1), Outcome(0.2, "O conserto revelou outro defeito.", {"oneoff": [{"kind": "EXPENSE", "amount": 600, "price_cat": "transporte", "label": "Defeito extra"}]}, 1)), cost=1400),
                 Option("improvisar", "Improvisar com apps e carona", "Barato, mas desgastante.",
                        (Outcome(0.6, "Deu certo, com muita correria.", {"life": {"wellbeing": -2}}, 2), Outcome(0.4, "Atrasos e estresse: o mês foi pesado.", {"life": {"wellbeing": -5, "satisfaction": -3}}, 2)), default=True))),
    EventDef("amigo_negocio", "Amigo propõe um negócio", "Um amigo quer você como investidor na ideia dele.",
             "PERSONAL", "USER", True, 2, (1, 1), 0.03, lambda m, c: 1.0,
             options=(
                 Option("investir", "Investir", "Pode render ou virar prejuízo (e estremecer a amizade).",
                        (Outcome(0.4, "O negócio deu certo: retorno e orgulho.", {"oneoff": [{"kind": "INCOME", "amount": 4000, "price_cat": "servicos", "label": "Retorno do negócio do amigo"}], "relationship_affinity": 3}, 1),
                         Outcome(0.6, "O negócio não decolou: dinheiro perdido e clima ruim.", {"relationship_affinity": -5, "life": {"satisfaction": -3}}, 1)), cost=3000),
                 Option("recusar", "Recusar com jeito", "Sem risco.", (Outcome(1.0, "Ele entendeu, mas ficou chateado.", {"relationship_affinity": -1}, 1),), default=True))),
    EventDef("acontecimento_familiar", "Acontecimento familiar", "Um familiar próximo precisa de ajuda financeira.",
             "PERSONAL", "USER", False, 1, (1, 1), 0.05, _family,
             options=(
                 Option("ajudar", "Ajudar", "Custa dinheiro, mas fortalece os laços.",
                        (Outcome(1.0, "A ajuda foi bem recebida.", {"life": {"satisfaction": 4, "wellbeing": 2}}, 1),), cost=1500),
                 Option("recusar", "Não poder ajudar agora", "Preserva o caixa.",
                        (Outcome(1.0, "Você explicou a situação; o clima ficou tenso.", {"life": {"satisfaction": -3}}, 1),), default=True))),
    EventDef("demissao", "Demissão", "A empresa em que você trabalha cortou vagas: a renda do salário some por alguns meses.",
             "PERSONAL", "USER", False, 3, (3, 6), 0.012,
             lambda m, c: _employed(m, c) * (4.0 if m["unemployment"] > 11.5 else 2.0 if m["unemployment"] > 9.5 else 0.3),
             {"income_pct": -100, "life": {"wellbeing": -6, "satisfaction": -4}}),
    EventDef("reajuste_aluguel", "Reajuste de aluguel", "O contrato de locação foi renovado com aumento.",
             "PERSONAL", "USER", False, 1, (6, 12), 0.04, _renting,
             {"prices": {"moradia": 0.4}}),
    # ------------------------------------------------------------ empresariais
    EventDef("fornecedor_sobe", "Fornecedor aumenta preços", "Seu principal fornecedor reajusta a tabela.",
             "BUSINESS", "COMPANY", False, 2, (3, 5), 0.07, _has_company, {"supplier_pct": 12}),
    EventDef("equipamento_quebra", "Equipamento quebrou", "Um equipamento essencial quebrou. Como consertar?",
             "BUSINESS", "COMPANY", False, 2, (1, 1), 0.0, co_prob=lambda db, c, ref: _inc("breakage_prob")(db, c, ref),
             options=(
                 Option("barato", "Conserto barato", "Resolve rápido e pelo menor preço, mas pode quebrar de novo.",
                        (Outcome(0.70, "O conserto barato segurou.", {"company_oneoff": {"setup_mult": 0.045, "label": "Conserto barato de equipamento"}}, 1),
                         Outcome(0.30, "O conserto barato não durou: quebrou de novo e custou o dobro.", {"company_oneoff": {"setup_mult": 0.10, "label": "Conserto barato + reincidência"}}, 1))),
                 Option("medio", "Conserto médio", "Preço de mercado; raramente dá problema.",
                        (Outcome(0.90, "Equipamento consertado.", {"company_oneoff": {"setup_mult": 0.08, "label": "Conserto de equipamento"}}, 1),
                         Outcome(0.10, "O conserto deixou a desejar e foi preciso refazer.", {"company_oneoff": {"setup_mult": 0.12, "label": "Conserto de equipamento (refeito)"}}, 1))),
                 Option("premium", "Conserto premium com revisão geral", "Mais caro, mas dura mais: sem novas quebras por 12 meses.",
                        (Outcome(1.0, "Revisão completa: o equipamento ficou como novo.", {"company_oneoff": {"setup_mult": 0.16, "label": "Conserto premium de equipamento"},
                                                                                       "company_action": {"type": "shield", "months": 12}}, 1),)),
                 Option("adiar", "Adiar o conserto", "Não gasta agora, mas a operação fica reduzida no mês.",
                        (Outcome(0.60, "A operação rodou no limite, com vendas menores.", {"company_demand_pct": -30}, 1),
                         Outcome(0.40, "O adiamento piorou o defeito: a operação parou parte do mês e o conserto saiu mais caro.",
                                 {"company_demand_pct": -30, "company_oneoff": {"setup_mult": 0.14, "label": "Conserto adiado (dano maior)"}}, 1)), default=True))),
    EventDef("concorrente", "Concorrente entra no mercado", "Um novo concorrente abre perto do seu negócio.",
             "BUSINESS", "COMPANY", False, 2, (1, 1), 0.05, _has_company,
             options=(
                 Option("preco", "Baixar os preços", "Segura clientes, mas encolhe a margem.",
                        (Outcome(0.7, "Os clientes ficaram; margem menor.", {"company_demand_pct": -2}, 5),
                         Outcome(0.3, "A guerra de preços não segurou todos os clientes.", {"company_demand_pct": -7}, 5))),
                 Option("marketing", "Investir em divulgação", "Custa agora; pode compensar.",
                        (Outcome(0.55, "A campanha funcionou e fidelizou clientes.", {"company_demand_pct": 3}, 5),
                         Outcome(0.45, "A campanha rendeu pouco.", {"company_demand_pct": -8}, 5)), cost=3000),
                 Option("ignorar", "Ignorar", "Sem custo, sem proteção.",
                        (Outcome(1.0, "O concorrente levou parte da clientela.", {"company_demand_pct": -9}, 5),), default=True))),
    EventDef("demanda_empresa", "Aumento de demanda", "Seu negócio virou assunto na região.",
             "BUSINESS", "COMPANY", True, 2, (2, 4), 0.06, _has_company, {"company_demand_pct": 16}),
    EventDef("perda_clientes", "Perda de clientes", "Reclamações e uma mudança na vizinhança afastam clientes.",
             "BUSINESS", "COMPANY", False, 2, (2, 4), 0.05, _has_company, {"company_demand_pct": -12}),
    EventDef("oportunidade_expansao", "Oportunidade de expansão", "Um ponto comercial excelente ficou disponível.",
             "BUSINESS", "COMPANY", True, 2, (1, 1), 0.04, lambda m, c: 1.0 if c["companies"] and m["confidence"] > 40 else 0.0,
             options=(
                 Option("investir", "Investir na expansão", "Alto potencial, mas incerto.",
                        (Outcome(0.6, "A expansão atraiu mais clientes.", {"company_demand_pct": 20}, 8),
                         Outcome(0.4, "O ponto não rendeu o esperado.", {"company_demand_pct": 2}, 8)), cost=15000),
                 Option("passar", "Deixar passar", "Sem risco.", (Outcome(1.0, "Você deixou a oportunidade passar.", {}, 1),), default=True))),
    EventDef("despejo", "Ameaça de despejo", "O proprietário do ponto quer o imóvel de volta. O que fazer?",
             "BUSINESS", "COMPANY", False, 3, (1, 1), 0.0, co_prob=lambda db, c, ref: _inc("eviction_prob")(db, c, ref),
             options=(
                 Option("negociar", "Negociar a permanência", "Paga 3 aluguéis para renovar; o proprietário pode recusar.",
                        (Outcome(0.85, "O proprietário aceitou: contrato renovado.", {"company_oneoff": {"rent_mult": 3.0, "label": "Negociação de permanência (aluguel)"},
                                                                                      "company_action": {"type": "renew_lease"}}, 1),
                         Outcome(0.15, "O proprietário recusou o dinheiro: despejo.", {"company_oneoff": {"rent_mult": 1.0, "label": "Taxa da negociação fracassada"},
                                                                                       "company_action": {"type": "evict", "months": 2}}, 1))),
                 Option("mudar", "Mudar de endereço", "Paga a mudança para um ponto equivalente (3 aluguéis, reinstalação e multa); vende menos no mês.",
                        (Outcome(1.0, "A empresa se mudou para um ponto equivalente.", {"company_action": {"type": "relocate_equiv"}}, 1),)),
                 Option("justica", "Brigar na justiça", "Precisa de advogado ativo; custa e o resultado é incerto.",
                        (Outcome(0.50, "A justiça garantiu a permanência: contrato renovado.", {"company_oneoff": {"rent_mult": 1.5, "label": "Advogado e custas (despejo)"},
                                                                                              "company_action": {"type": "renew_lease"}}, 1),
                         Outcome(0.50, "A ação foi perdida: despejo e custas.", {"company_oneoff": {"rent_mult": 1.5, "label": "Advogado e custas (despejo)"},
                                                                                 "company_action": {"type": "evict", "months": 2}}, 1))),
                 Option("ignorar", "Não fazer nada", "O despejo acontece: a empresa fica sem operar por 2 meses ou até mudar de endereço.",
                        (Outcome(1.0, "A empresa foi despejada e ficou sem ponto.", {"company_action": {"type": "evict", "months": 2}}, 1),), default=True))),
)
CATALOG_BY_KEY = {e.key: e for e in CATALOG}

PRICE_CATEGORIES = ("alimentacao", "moradia", "energia", "combustiveis", "transporte", "saude", "educacao", "vestuario", "lazer",
                    "servicos", "importados", "insumos", "materiais_construcao", "salarios")
CATEGORY_LABEL = {"alimentacao": "Alimentação", "moradia": "Moradia", "transporte": "Transporte", "saude": "Saúde",
                  "educacao": "Educação", "energia": "Energia", "insumos": "Insumos empresariais", "combustiveis": "Combustíveis",
                  "materiais_construcao": "Materiais de construção", "lazer": "Lazer", "vestuario": "Vestuário",
                  "servicos": "Serviços", "importados": "Produtos importados", "salarios": "Salários (mercado)"}
# sensibilidade de cada categoria à inflação geral e volatilidade própria
BETA = {"alimentacao": (1.3, 1.2), "moradia": (0.9, 0.5), "transporte": (1.0, 0.8), "saude": (1.2, 0.5),
        "educacao": (0.9, 0.3), "energia": (1.1, 1.4), "insumos": (1.0, 1.0), "materiais_construcao": (1.1, 0.9),
        "lazer": (0.8, 0.6), "vestuario": (0.7, 0.6)}
FOOD_SEGMENTS = ("RESTAURANT", "CAFE", "SUPERMARKET", "BAKERY")
INITIAL = {"inflation": 4.5, "interest": 10.5, "unemployment": 8.0, "growth": 2.0, "demand": 100.0, "confidence": 55.0}


# ----------------------------------------------------------------------------------------------------------
# Decisões do mês: uma por mês, ANTES do resumo financeiro do fechamento. Financeiras ou pessoais, com resultado incerto.
# cond(macro, ctx) -> 0 impede; > 0 é o peso do sorteio.
def _o(key, label, hint, *outcomes, cost=0, default=False):
    return Option(key, label, hint, tuple(outcomes), cost=cost, default=default)


def _oc(prob, text, effects=None, duration=1):
    return Outcome(prob, text, effects or {}, duration)


def _in(amount, label, price_cat="lazer"):
    return {"kind": "INCOME", "amount": amount, "price_cat": price_cat, "label": label}


def _out(amount, label, price_cat="lazer"):
    return {"kind": "EXPENSE", "amount": amount, "price_cat": price_cat, "label": label}


_has_rel = lambda m, c: 1.0 if c.get("relationships") else 0.0               # noqa: E731
_has_friends = lambda m, c: 1.0 if c.get("friends", 0) > 0 else 0.0                # noqa: E731  — "um amigo te chamou" só com amigos de verdade
_has_salary = lambda m, c: 1.0 if c["salary"] > 0 else 0.0                    # noqa: E731
_always = lambda m, c: 1.0                                                    # noqa: E731

MONTHLY: tuple[EventDef, ...] = (
    # ------------------------------------------------------------ financeiras
    EventDef("d_bonus", "Você recebeu um bônus!", "A empresa pagou um bônus de R$ 1.200. O que fazer com o dinheiro?", "FINANCIAL", "USER", True, 1, (1, 1), 1.0, _has_salary,
             options=(_o("guardar", "Guardar tudo", "Segurança para o futuro.", _oc(1.0, "Você guardou o bônus e ficou mais tranquilo.", {"oneoff": [_in(1200, "Bônus recebido")], "life": {"satisfaction": 1}}), default=True),
                      _o("presente", "Comprar algo especial", "Gasta uma parte, mas traz alegria.", _oc(1.0, "Você se presenteou: valeu a pena!", {"oneoff": [_in(1200, "Bônus recebido"), _out(700, "Presente para você")], "life": {"wellbeing": 4, "satisfaction": 3}})))),
    EventDef("d_aumento", "Pedir um aumento?", "Você sente que está na hora de conversar com o chefe sobre o salário.", "FINANCIAL", "USER", True, 1, (1, 1), 0.8,
             lambda m, c: _has_salary(m, c) * (1.0 if c["months"] >= 6 else 0.0),
             options=(_o("pedir", "Pedir o aumento", "Pode dar certo... ou não.", _oc(0.4, "Seu chefe aprovou: salário maior por um ano!", {"raise_pct": 8, "life": {"satisfaction": 3}}),
                         _oc(0.6, "Dessa vez não deu, mas você mostrou iniciativa.", {"life": {"wellbeing": -2}})),
                      _o("esperar", "Esperar mais um pouco", "Sem risco.", _oc(1.0, "Você decidiu esperar.", {}), default=True))),
    EventDef("d_bico", "Bico de fim de semana", "Um conhecido ofereceu um trabalho extra por R$ 900.", "FINANCIAL", "USER", True, 1, (1, 1), 1.0, _always,
             options=(_o("aceitar", "Aceitar o bico", "Dinheiro a mais, mas cansa.", _oc(0.8, "Deu tudo certo e o dinheiro entrou.", {"oneoff": [_in(900, "Bico de fim de semana")], "life": {"wellbeing": -2}}),
                         _oc(0.2, "O cliente atrasou o pagamento e deu dor de cabeça.", {"oneoff": [_in(450, "Bico (pago pela metade)")], "life": {"wellbeing": -4}})),
                      _o("recusar", "Recusar", "Descanso garantido.", _oc(1.0, "Você descansou no fim de semana.", {"life": {"wellbeing": 2}}), default=True))),
    EventDef("d_eletro", "A geladeira quebrou", "Os alimentos estragaram. Consertar ou trocar?", "FINANCIAL", "USER", False, 1, (1, 1), 0.8, _always,
             options=(_o("consertar", "Consertar", "Mais barato agora, pode quebrar de novo.", _oc(0.7, "O conserto resolveu.", {"oneoff": [_out(450, "Conserto da geladeira", "moradia")]}),
                         _oc(0.3, "Quebrou de novo depois de um tempo.", {"oneoff": [_out(450, "Conserto da geladeira", "moradia"), _out(450, "Novo conserto", "moradia")]})),
                      _o("trocar", "Comprar uma nova", "Mais caro, mas é para durar.", _oc(1.0, "Geladeira nova funcionando.", {"oneoff": [_out(2300, "Geladeira nova", "moradia")], "life": {"satisfaction": 2}}), default=False),
                      _o("reaproveitar", "Esperar e ver", "Pode piorar.", _oc(1.0, "Você ficou sem geladeira por uns dias.", {"oneoff": [_out(900, "Comida perdida e delivery", "alimentacao")], "life": {"wellbeing": -3}}), default=True))),
    EventDef("d_restituicao", "Restituição do imposto de renda", "Chegou uma restituição de R$ 800.", "FINANCIAL", "USER", True, 1, (1, 1), 0.6, _always,
             options=(_o("reserva", "Colocar na reserva", "Boa decisão de longo prazo.", _oc(1.0, "Você reforçou a reserva de emergência.", {"oneoff": [_in(800, "Restituição do IR")], "life": {"satisfaction": 2}}), default=True),
                      _o("passeio", "Fazer um passeio", "Dinheiro curtido hoje.", _oc(1.0, "Passeio ótimo!", {"oneoff": [_in(800, "Restituição do IR"), _out(650, "Passeio")], "life": {"wellbeing": 4}})))),
    EventDef("d_curso_fin", "Curso de finanças pessoais", "Um curso online promete ensinar a controlar melhor o dinheiro (R$ 300).", "FINANCIAL", "USER", True, 1, (1, 1), 0.8, _has_salary,
             options=(_o("fazer", "Fazer o curso", "Investir em conhecimento.", _oc(0.65, "Você aprendeu a negociar e o salário subiu um pouco.", {"income_pct": 3, "life": {"quality": 2}}, 12),
                         _oc(0.35, "O curso foi fraco, mas ensinou algumas coisas.", {"life": {"quality": 1}}), cost=300),
                      _o("pular", "Pular", "Sem custo.", _oc(1.0, "Você deixou o curso passar.", {}), default=True))),
    EventDef("d_amigo_emprestimo", "Amigo pede dinheiro emprestado", "Um amigo pede R$ 500 emprestados para uma emergência.", "FINANCIAL", "USER", False, 1, (1, 1), 0.7, _has_friends,
             options=(_o("emprestar", "Emprestar", "Pode voltar, pode não voltar.", _oc(0.55, "Ele devolveu direitinho!", {"life": {"satisfaction": 2}}),
                         _oc(0.45, "Ele não devolveu o dinheiro.", {"oneoff": [_out(500, "Empréstimo não devolvido")], "life": {"satisfaction": -2}})),
                      _o("negar", "Dizer que não pode", "Preserva o caixa.", _oc(1.0, "O amigo entendeu, mas ficou chateado.", {"life": {"satisfaction": -1}}), default=True))),
    EventDef("d_promocao_mercado", "Liquidação de tecnologia", "Um notebook novo está com 30% de desconto (R$ 3.200).", "FINANCIAL", "USER", True, 1, (1, 1), 0.7, _always,
             options=(_o("comprar", "Comprar", "Ferramenta de trabalho e diversão.", _oc(0.7, "O notebook ajudou muito nos estudos e no trabalho.", {"oneoff": [_out(3200, "Notebook novo")], "life": {"quality": 3, "satisfaction": 2}}),
                         _oc(0.3, "Você mal usou o notebook novo.", {"oneoff": [_out(3200, "Notebook novo")], "life": {"satisfaction": 1}})),
                      _o("passar", "Deixar passar", "Sem gasto.", _oc(1.0, "Você resistiu à promoção.", {}), default=True))),
    EventDef("d_plano_saude", "Plano de saúde mais barato", "Há uma oferta de plano de saúde mais barato, mas com menos cobertura.", "FINANCIAL", "USER", True, 1, (1, 1), 0.6, _always,
             options=(_o("trocar", "Trocar de plano", "Economiza, mas é mais arriscado.", _oc(0.6, "Economia boa e nenhum problema.", {"oneoff": [_in(250, "Economia no plano de saúde", "saude")]}),
                         _oc(0.4, "Precisou de um atendimento fora da cobertura.", {"oneoff": [_out(700, "Atendimento fora da cobertura", "saude")]})),
                      _o("manter", "Manter o plano", "Segurança.", _oc(1.0, "Você manteve o plano.", {}), default=True))),
    EventDef("d_investir_dica", "Dica quente de investimento", "Um colega de trabalho jura que uma aplicação vai dobrar o dinheiro (R$ 1.000).", "FINANCIAL", "USER", False, 1, (1, 1), 0.7, _has_salary,
             options=(_o("entrar", "Entrar com R$ 1.000", "Alto risco: pode perder tudo.", _oc(0.2, "Deu certo! O dinheiro dobrou.", {"oneoff": [_in(1000, "Lucro da aplicação")]}),
                         _oc(0.8, "A promessa era exagerada e você perdeu o dinheiro.", {"oneoff": [_out(1000, "Prejuízo na aplicação")], "life": {"wellbeing": -3}})),
                      _o("ignorar", "Ignorar a dica", "Promessa fácil costuma ser perigosa.", _oc(1.0, "Você ignorou e dormiu tranquilo.", {"life": {"quality": 1}}), default=True))),
    # ------------------------------------------------------------ pessoais
    EventDef("d_checkup", "Hora do check-up", "Já faz tempo que você não vai ao médico (R$ 250).", "PERSONAL", "USER", True, 1, (1, 1), 1.0, _always,
             options=(_o("fazer", "Fazer os exames", "Cuidar da saúde.", _oc(1.0, "Está tudo bem e você descobriu pontos para melhorar.", {"life": {"health": 4}}), cost=250),
                      _o("adiar", "Adiar", "Sem custo, mas arriscado.", _oc(1.0, "Você adiou o check-up.", {"life": {"health": -1}}), default=True))),
    EventDef("d_viagem", "Convite para uma viagem", "Amigos convidam você para um fim de semana na praia (R$ 900).", "PERSONAL", "USER", True, 1, (1, 1), 0.9, _has_friends,
             options=(_o("ir", "Viajar", "Diversão e novas amizades.", _oc(0.8, "Foi incrível!", {"life": {"wellbeing": 5, "satisfaction": 3, "social": 4}}), _oc(0.2, "Choveu o tempo todo, mas foi divertido mesmo assim.", {"life": {"wellbeing": 2, "social": 3}}), cost=900),
                      _o("ficar", "Ficar em casa", "Economiza.", _oc(1.0, "Você ficou em casa.", {"life": {"social": -1}}), default=True))),
    EventDef("d_pet", "Adotar um pet?", "Um cachorrinho precisa de um lar (R$ 600 para começar).", "PERSONAL", "USER", True, 1, (1, 1), 0.6, _always,
             options=(_o("adotar", "Adotar", "Companhia e responsabilidade.", _oc(1.0, "O pet trouxe alegria para a casa!", {"life": {"wellbeing": 5, "health": 1}}, 1), cost=600),
                      _o("nao", "Agora não", "Talvez mais tarde.", _oc(1.0, "Você decidiu esperar.", {}), default=True))),
    EventDef("d_academia", "Matrícula na academia", "Uma academia perto de casa está com matrícula grátis (R$ 120/mês no começo).", "PERSONAL", "USER", True, 1, (1, 1), 0.8, _always,
             options=(_o("matricular", "Matricular-se", "Mais saúde, se você for mesmo.", _oc(0.6, "Você foi com frequência e se sente ótimo.", {"life": {"health": 4, "wellbeing": 2}}), _oc(0.4, "Foi só nas primeiras semanas.", {"life": {"health": 1}}), cost=120),
                      _o("nao", "Deixar para lá", "Sem custo.", _oc(1.0, "Você ficou sem academia.", {}), default=True))),
    EventDef("d_turma", "Reunir a turma", "Que tal chamar as pessoas que você conhece para um encontro (R$ 150)?", "PERSONAL", "USER", True, 1, (1, 1), 1.0, _has_friends,
             options=(_o("chamar", "Organizar o encontro", "Fortalece os laços.", _oc(0.85, "Todos vieram e foi ótimo!", {"relationship_affinity": 4, "life": {"social": 4, "wellbeing": 2}}), _oc(0.15, "Poucos puderam ir.", {"relationship_affinity": 1, "life": {"social": 1}}), cost=150),
                      _o("nao", "Deixar quieto", "As relações esfriam sem contato.", _oc(1.0, "Passou o mês sem encontro.", {"relationship_affinity": -1}), default=True))),
    EventDef("d_casamento_amigo", "Casamento de um amigo", "Você foi convidado para o casamento de um amigo querido (R$ 400 entre roupa e presente).", "PERSONAL", "USER", True, 1, (1, 1), 0.7, _has_friends,
             options=(_o("ir", "Ir à festa", "Um dia especial.", _oc(1.0, "Festa linda, você reviu muita gente.", {"life": {"social": 4, "wellbeing": 3}}), cost=400),
                      _o("nao", "Mandar um abraço", "Economiza.", _oc(1.0, "Seu amigo entendeu.", {"life": {"social": -1}}), default=True))),
    EventDef("d_descanso", "Um mês puxado", "O trabalho tem estado pesado. Tirar uns dias de descanso?", "PERSONAL", "USER", True, 1, (1, 1), 0.8,
             lambda m, c: 1.0 if c.get("work_level") != "REDUCED" else 0.2,
             options=(_o("descansar", "Descansar", "Recarregar as energias.", _oc(1.0, "Você voltou renovado.", {"life": {"wellbeing": 5, "health": 2}}), cost=200),
                      _o("seguir", "Seguir trabalhando", "Mais produtivo hoje, mais cansado depois.", _oc(0.5, "Aguentou firme.", {}), _oc(0.5, "O cansaço pesou.", {"life": {"wellbeing": -4, "health": -2}}), default=True))),
    EventDef("d_festa_surpresa", "Festa surpresa", "Amigos querem fazer uma festa de aniversário para você. Aceitar a ajuda ou preferir algo simples?", "PERSONAL", "USER", True, 1, (1, 1), 0.7, _has_friends,
             options=(_o("festa", "Fazer a festa", "Mais alegria e mais gasto.", _oc(1.0, "A festa foi inesquecível!", {"life": {"social": 5, "wellbeing": 4, "satisfaction": 3}}), cost=350),
                      _o("simples", "Algo simples em casa", "Barato e acolhedor.", _oc(1.0, "Um jantar tranquilo foi suficiente.", {"life": {"wellbeing": 2}}), default=True))),
    EventDef("d_voluntariado", "Convite para ser voluntário", "Uma ONG da sua cidade precisa de ajuda no próximo mês.", "PERSONAL", "USER", True, 1, (1, 1), 0.7, _always,
             options=(_o("aceitar", "Ajudar", "Faz bem para você e para os outros.", _oc(1.0, "Você se sentiu muito realizado e conheceu gente nova.", {"life": {"satisfaction": 4, "social": 3, "wellbeing": 3}})),
                      _o("recusar", "Dessa vez não", "Falta de tempo.", _oc(1.0, "Você não pôde ajudar agora.", {}), default=True))),
)
_has_employees = lambda m, c: 1.0 if any(v > 0 for v in c.get("co_employees", {}).values()) else 0.0     # noqa: E731
_has_partners = lambda m, c: 1.0 if any(v > 0 for v in c.get("co_partners", {}).values()) else 0.0       # noqa: E731
_has_vehicle = lambda m, c: 1.0 if c.get("has_vehicle") else 0.0                                        # noqa: E731
_has_rented = lambda m, c: 1.0 if c.get("has_rented") else 0.0                                          # noqa: E731

MONTHLY = MONTHLY + (
    # ------------------------------------------------------------ processos jurídicos nas decisões do mês
    EventDef("d_multa", "Multa de trânsito", "Você recebeu uma multa de R$ 195 (R$ 130 se pagar logo). Pagar ou recorrer?", "FINANCIAL", "USER", False, 1, (1, 1), 0.9, _has_vehicle,
             options=(_o("pagar", "Pagar com desconto", "Resolve na hora.", _oc(1.0, "Multa paga com desconto.", {"oneoff": [_out(130, "Multa de trânsito", "transporte")]}), default=True),
                      _o("recorrer", "Recorrer (com advogado)", "O advogado custa R$ 400 e o resultado é incerto.",
                         _oc(0.4, "O recurso foi aceito: a multa foi cancelada.", {"oneoff": [_out(400, "Advogado (recurso de multa)", "transporte")]}),
                         _oc(0.6, "O recurso foi negado: você pagou a multa e o advogado.", {"oneoff": [_out(400, "Advogado (recurso de multa)", "transporte"), _out(195, "Multa de trânsito", "transporte")], "life": {"wellbeing": -2}})))),
    EventDef("d_inquilino", "Inquilino atrasou o aluguel", "O inquilino de um dos seus imóveis está com o aluguel atrasado. Negociar ou entrar na justiça?", "FINANCIAL", "USER", False, 1, (1, 1), 1.2, _has_rented,
             options=(_o("negociar", "Negociar um parcelamento", "Perde parte do valor, evita briga.", _oc(1.0, "Vocês chegaram a um acordo e você perdoou parte da dívida.", {"oneoff": [_out(600, "Aluguel perdoado", "moradia")]}), default=True),
                      _o("processar", "Entrar com ação de despejo", "Advogado de R$ 1.200; pode demorar e dar errado.",
                         _oc(0.65, "A justiça decidiu a seu favor e o inquilino quitou o atraso.", {"oneoff": [_out(1200, "Advogado (ação de despejo)", "moradia"), _in(1500, "Aluguéis atrasados recebidos")]}),
                         _oc(0.35, "O processo se arrastou e o inquilino não pagou.", {"oneoff": [_out(1200, "Advogado (ação de despejo)", "moradia")], "life": {"wellbeing": -3}})))),
    EventDef("d_acidente", "Batida leve no trânsito", "Você bateu de leve no carro de outra pessoa. Acordo amigável ou acionar o seguro?", "PERSONAL", "USER", False, 1, (1, 1), 0.8, _has_vehicle,
             options=(_o("acordo", "Acordo amigável", "Você paga o conserto dele(a).", _oc(1.0, "Vocês resolveram na hora.", {"oneoff": [_out(900, "Conserto no acordo amigável", "transporte")]}), default=True),
                      _o("seguro", "Acionar o seguro", "Franquia de R$ 700; a outra parte pode ir à justiça.",
                         _oc(0.6, "O seguro cobriu tudo.", {"oneoff": [_out(700, "Franquia do seguro", "transporte")]}),
                         _oc(0.4, "A outra parte processou e você teve gastos extras.", {"oneoff": [_out(700, "Franquia do seguro", "transporte"), _out(1500, "Custas e indenização", "transporte")], "life": {"wellbeing": -4}})))),
    EventDef("d_vizinho", "Vizinho ameaça processar", "Um vizinho reclama do barulho de uma reforma e ameaça ir à justiça.", "PERSONAL", "USER", False, 1, (1, 1), 0.7, _always,
             options=(_o("acordo", "Fazer um acordo", "Paga uma compensação e encerra.", _oc(1.0, "Você fez as pazes com o vizinho.", {"oneoff": [_out(500, "Acordo com o vizinho", "moradia")]}), default=True),
                      _o("enfrentar", "Enfrentar na justiça", "Advogado de R$ 500; pode ganhar ou perder.",
                         _oc(0.5, "A justiça deu razão a você.", {"oneoff": [_out(500, "Advogado", "moradia")]}),
                         _oc(0.5, "Você perdeu e teve que indenizar.", {"oneoff": [_out(500, "Advogado", "moradia"), _out(1800, "Indenização ao vizinho", "moradia")], "life": {"wellbeing": -3}})))),
)
MONTHLY_BY_KEY = {e.key: e for e in MONTHLY}
CATALOG_BY_KEY.update(MONTHLY_BY_KEY)


# ----------------------------------------------------------------------------------------------------------
# Conhecer gente nova através das decisões: efeito {"meet": {"prob", "where", "interest"}} aplicado aos resultados da opção indicada
import dataclasses as _dc

_MEET = {  # decisão: (opção, probabilidade, onde, interesse, resultados afetados (None = todos))
    "d_viagem": ("ir", 0.55, "durante a viagem", "viagens", None), "d_casamento_amigo": ("ir", 0.65, "no casamento do seu amigo", "música", None),
    "d_academia": ("matricular", 0.50, "na academia", "esporte", None), "d_voluntariado": ("aceitar", 0.75, "no trabalho voluntário", "causas", None),
    "d_curso_fin": ("fazer", 0.35, "no curso de finanças", "finanças", None), "d_festa_surpresa": ("festa", 0.55, "na sua festa de aniversário", None, None),
    "d_bico": ("aceitar", 0.20, "no bico de fim de semana", None, (0,)), "d_pet": ("adotar", 0.45, "passeando com o pet", "animais", None),
    "d_turma": ("chamar", 0.40, "no encontro (um amigo levou alguém)", None, (0,)),
}


def _with_meet(d: EventDef) -> EventDef:
    spec = _MEET.get(d.key)
    if spec is None:
        return d
    opt_key, prob, where, interest, which = spec
    opts = []
    for o in d.options:
        if o.key == opt_key:
            outs = tuple(_dc.replace(x, effects={**x.effects, "meet": {"prob": prob, "where": where, "interest": interest}}) if (which is None or i in which) else x
                         for i, x in enumerate(o.outcomes))
            o = _dc.replace(o, outcomes=outs)
        opts.append(o)
    return _dc.replace(d, options=tuple(opts))


# ------------------------------------------------------------ trabalho e decisões com várias escolhas (3 ou 4 opções)
_has_job = lambda m, c: 1.0 if c["salary"] > 0 and c["months"] >= 3 else 0.0       # noqa: E731
_has_degree = lambda m, c: 1.0 if c.get("has_degree") else 0.0                     # noqa: E731  — pós-graduação/MBA exige graduação
MONTHLY = MONTHLY + (
    EventDef("d_trab_projeto", "Projeto importante na empresa", "Sua equipe precisa entregar um projeto grande. O que você faz?", "FINANCIAL", "USER", True, 1, (1, 1), 1.0, _has_job,
             options=(_o("extra", "Assumir e fazer hora extra", "Cansa, mas a chefia nota.", _oc(0.4, "A entrega foi um sucesso e você foi reconhecido(a): aumento!", {"merit": 20, "raise_pct": 6, "life": {"health": -1, "wellbeing": -1, "satisfaction": 3}}),
                                                          _oc(0.6, "Você se esforçou muito e a diretoria percebeu.", {"merit": 20, "life": {"health": -1, "wellbeing": -2}})),
                      _o("combinado", "Fazer só o combinado", "Sem sobrecarga.", _oc(1.0, "Você cumpriu o que foi pedido.", {"merit": 3})),
                      _o("melhoria", "Propor um jeito de economizar para a empresa", "Exige pensar fora da caixa.", _oc(0.35, "A ideia economizou muito dinheiro para a empresa e rendeu um aumento!", {"merit": 14, "raise_pct": 5, "life": {"satisfaction": 3}}),
                         _oc(0.65, "A ideia foi elogiada e anotada.", {"merit": 12, "life": {"satisfaction": 1}})),
                      _o("recusar", "Dizer que não dá", "Preserva o seu tempo.", _oc(1.0, "A chefia ficou desapontada.", {"merit": -6, "life": {"wellbeing": 1}}), default=True))),
    EventDef("d_trab_cliente", "Cliente difícil", "Um cliente importante está insatisfeito e ameaça cancelar o contrato com a empresa.", "FINANCIAL", "USER", False, 1, (1, 1), 0.9, _has_job,
             options=(_o("resolver", "Ficar até resolver o problema", "Desgasta, mas salva o cliente.", _oc(0.6, "O cliente ficou e a empresa agradeceu muito.", {"merit": 18, "life": {"wellbeing": -1, "satisfaction": 2}}),
                         _oc(0.4, "Mesmo com esforço, o cliente saiu. Mas viram sua dedicação.", {"merit": 9, "life": {"wellbeing": -2}})),
                      _o("equipe", "Chamar a equipe para dividir o problema", "Mais seguro e divide o mérito.", _oc(1.0, "Em equipe, o problema foi resolvido.", {"merit": 8, "life": {"satisfaction": 1}})),
                      _o("passar", "Passar o caso para o chefe", "Sem risco para você.", _oc(1.0, "O chefe resolveu, mas notou a sua omissão.", {"merit": -4}), default=True))),
    EventDef("d_trab_proposta", "Outra empresa quer contratar você", "Um recrutador ofereceu uma vaga parecida na concorrência, pagando mais.", "FINANCIAL", "USER", True, 1, (1, 1), 0.6,
             lambda m, c: _has_job(m, c) * (1.0 if c["months"] >= 8 else 0.0),
             options=(_o("negociar", "Usar a proposta para negociar um aumento", "Arriscado: o chefe pode se irritar.", _oc(0.4, "Para não perder você, a empresa cobriu a oferta!", {"raise_pct": 10, "merit": 4, "life": {"satisfaction": 3}}),
                         _oc(0.35, "O chefe não gostou da chantagem.", {"merit": -12, "life": {"wellbeing": -2}}), _oc(0.25, "Nada mudou, mas ficou combinado conversar depois.", {})),
                      _o("agradecer", "Agradecer e ficar onde está", "Lealdade vale pontos.", _oc(1.0, "A chefia soube da sua lealdade.", {"merit": 6, "life": {"satisfaction": 1}}), default=True),
                      _o("conversar", "Pedir mais responsabilidades à empresa", "Mostra ambição sem ameaçar.", _oc(0.5, "Você ganhou um cargo maior e um aumento!", {"raise_pct": 7, "merit": 8, "life": {"satisfaction": 3}}),
                         _oc(0.5, "Você ganhou novas tarefas, por enquanto sem reajuste.", {"merit": 10, "life": {"wellbeing": -1}})))),
    EventDef("d_fim_de_semana", "Como usar o seu fim de semana?", "Você tem um fim de semana livre pela frente.", "PERSONAL", "USER", True, 1, (1, 1), 1.0, _always,
             options=(_o("descansar", "Descansar em casa", "Recupera as energias.", _oc(1.0, "Você descansou e voltou renovado(a).", {"life": {"health": 2, "wellbeing": 3}}), default=True),
                      _o("passear", "Passear com quem você gosta (R$ 200)", "Diversão e convivência.", _oc(1.0, "O passeio foi ótimo.", {"oneoff": [_out(200, "Passeio de fim de semana")], "life": {"satisfaction": 3, "social": 2}}), cost=200),
                      _o("estudar", "Estudar algo novo", "Investe em você.", _oc(1.0, "Você aprendeu bastante.", {"life": {"quality": 2, "wellbeing": -1}, "merit": 3})),
                      _o("bico", "Fazer um bico (R$ 300)", "Dinheiro extra, menos descanso.", _oc(1.0, "O bico rendeu um dinheirinho.", {"oneoff": [_in(300, "Bico de fim de semana", "outros")], "life": {"wellbeing": -2}})))),
    EventDef("d_dinheiro_sobrando", "Sobrou um dinheiro", "No fim do mês sobraram R$ 1.500. O que fazer?", "FINANCIAL", "USER", True, 1, (1, 1), 0.9, _has_salary,
             options=(_o("reserva", "Reforçar a reserva de emergência", "Mais segurança.", _oc(1.0, "Você ficou mais tranquilo(a) com a reserva maior.", {"life": {"satisfaction": 2}}), default=True),
                      _o("curso", "Pagar um curso (R$ 600)", "Investe na carreira.", _oc(1.0, "O curso abriu portas no trabalho.", {"oneoff": [_out(600, "Curso de aperfeiçoamento", "educacao")], "life": {"quality": 2}, "merit": 6}), cost=600),
                      _o("viagem", "Fazer uma viagem (R$ 1.200)", "Memórias e descanso.", _oc(1.0, "A viagem foi inesquecível!", {"oneoff": [_out(1200, "Viagem")], "life": {"satisfaction": 4, "wellbeing": 3}}), cost=1200),
                      _o("dividas", "Antecipar o pagamento de dívidas", "Menos juros no futuro.", _oc(1.0, "Você se sentiu mais leve sem tantas parcelas.", {"life": {"satisfaction": 2, "wellbeing": 1}})))),
)

# ------------------------------------------------------------ mais decisões (carreira, estudo, dinheiro, negócios e vida)
_has_vehicle_or_job = lambda m, c: 1.0 if (c["salary"] > 0 or c.get("has_vehicle")) else 0.0                      # noqa: E731
MONTHLY = MONTHLY + (
    EventDef("d_pos_graduacao", "Pós-graduação ou MBA?", "Uma boa instituição abriu vagas de pós-graduação na sua área. Vale o investimento?", "FINANCIAL", "USER", True, 1, (1, 1), 0.7, lambda m, c: _has_job(m, c) * _has_degree(m, c),
             options=(_o("fazer", "Fazer o MBA (R$ 3.000 de entrada)", "Currículo mais forte; exige tempo.", _oc(0.55, "O MBA abriu portas e a chefia notou: aumento!", {"oneoff": [_out(3000, "Matrícula do MBA", "educacao")], "merit": 16, "raise_pct": 6, "life": {"quality": 3, "wellbeing": -1}}),
                         _oc(0.45, "O curso foi bom, mas o retorno virá devagar.", {"oneoff": [_out(3000, "Matrícula do MBA", "educacao")], "merit": 10, "life": {"quality": 2, "wellbeing": -2}}), cost=3000),
                      _o("depois", "Deixar para depois", "Sem gastos agora.", _oc(1.0, "Você adiou a decisão.", {}), default=True))),
    EventDef("d_mentoria", "Convite para ter um mentor", "Um profissional experiente da sua área se ofereceu para mentorar você.", "PERSONAL", "USER", True, 1, (1, 1), 0.6, _has_job,
             options=(_o("aceitar", "Aceitar e se dedicar", "Exige encontros mensais.", _oc(0.7, "A mentoria acelerou a sua carreira.", {"merit": 14, "life": {"quality": 3, "satisfaction": 2}}), _oc(0.3, "Foi agradável, mas sem grandes mudanças.", {"merit": 4, "life": {"satisfaction": 1}})),
                      _o("recusar", "Agradecer e recusar", "Sem compromisso.", _oc(1.0, "Você recusou educadamente.", {}), default=True))),
    EventDef("d_mudar_cidade", "Vaga em outra cidade", "Uma empresa em outra cidade oferece um cargo maior, mas exige mudança.", "FINANCIAL", "USER", True, 1, (1, 1), 0.5,
             lambda m, c: _has_job(m, c) * (1.0 if c["months"] >= 12 else 0.0),
             options=(_o("aceitar", "Aceitar e se mudar (R$ 4.000 de mudança)", "Salário maior, longe dos seus.", _oc(0.7, "A mudança deu certo: cargo e salário melhores.", {"oneoff": [_out(4000, "Mudança de cidade", "moradia")], "raise_pct": 15, "merit": 10, "life": {"satisfaction": 2, "social": -3}}),
                         _oc(0.3, "O custo de vida pesou e a saudade também.", {"oneoff": [_out(4000, "Mudança de cidade", "moradia")], "raise_pct": 8, "life": {"wellbeing": -4, "social": -3}}), cost=4000),
                      _o("ficar", "Ficar onde está", "Sem riscos.", _oc(1.0, "Você ficou perto de quem ama.", {"life": {"satisfaction": 1}}), default=True))),
    EventDef("d_concurso", "Concurso público", "Abriram um concurso com bom salário e estabilidade. Vale se preparar?", "FINANCIAL", "USER", True, 1, (1, 1), 0.7, _always,
             options=(_o("estudar", "Estudar por meses (R$ 800)", "Muito esforço e resultado incerto.", _oc(0.25, "Você foi aprovado(a)! Cargo público estável.", {"oneoff": [_out(800, "Material do concurso", "educacao")], "merit": 18, "raise_pct": 12, "life": {"satisfaction": 5, "wellbeing": -1}}),
                         _oc(0.75, "Não passou desta vez, mas aprendeu muito.", {"oneoff": [_out(800, "Material do concurso", "educacao")], "merit": 5, "life": {"wellbeing": -3}}), cost=800),
                      _o("ignorar", "Ignorar", "Segue a vida.", _oc(1.0, "Você não participou.", {}), default=True))),
    EventDef("d_idioma_intercambio", "Intercâmbio de idioma", "Uma agência oferece um curso de idiomas no exterior por 2 meses.", "PERSONAL", "USER", True, 1, (1, 1), 0.5, _has_salary,
             options=(_o("ir", "Fazer o intercâmbio (R$ 9.000)", "Currículo e experiência de vida.", _oc(1.0, "Foi marcante e abriu o seu currículo.", {"oneoff": [_out(9000, "Intercâmbio", "educacao")], "merit": 12, "life": {"quality": 4, "satisfaction": 4}}), cost=9000),
                      _o("nao", "Não é o momento", "Segue o plano.", _oc(1.0, "Você ficou.", {}), default=True))),
    EventDef("d_amigo_investimento", "Amigo propõe um 'negócio garantido'", "Um amigo jura que um investimento rende 10% ao mês e pede R$ 5.000 para você entrar.", "FINANCIAL", "USER", False, 1, (1, 1), 0.8, _has_salary,
             options=(_o("entrar", "Entrar com R$ 5.000", "Promessa alta demais...", _oc(0.1, "Deu certo, por sorte: você recebeu R$ 7.000.", {"oneoff": [_out(5000, "Aporte no negócio do amigo"), _in(7000, "Retorno do negócio do amigo", "outros")]}),
                         _oc(0.9, "Era pirâmide: você perdeu o dinheiro.", {"oneoff": [_out(5000, "Aporte no negócio do amigo")], "life": {"wellbeing": -4}}), cost=5000),
                      _o("recusar", "Recusar e alertar", "Desconfiar de lucro fácil protege.", _oc(1.0, "Você evitou um golpe.", {"life": {"satisfaction": 1}}), default=True))),
    EventDef("d_parente_emprestimo", "Parente pede dinheiro emprestado", "Um parente próximo pede R$ 3.000 emprestados.", "PERSONAL", "USER", False, 1, (1, 1), 0.8, _has_salary,
             options=(_o("emprestar", "Emprestar", "Pode voltar... ou não.", _oc(0.5, "Ele devolveu tudo, com agradecimento.", {"life": {"social": 2, "satisfaction": 1}}), _oc(0.5, "O dinheiro não voltou.", {"oneoff": [_out(3000, "Empréstimo não devolvido")], "life": {"social": -1}}), cost=0),
                      _o("negar", "Dizer que não pode", "Preserva o seu caixa.", _oc(1.0, "Houve um climão, mas passou.", {"life": {"social": -1}}), default=True))),
    EventDef("d_carro_quebrou", "O carro precisa de uma grande revisão", "O mecânico diz que o carro precisa de uma revisão grande (R$ 2.400).", "FINANCIAL", "USER", False, 1, (1, 1), 0.9, _has_vehicle,
             options=(_o("revisar", "Fazer a revisão completa", "Mais segurança e durabilidade.", _oc(1.0, "O carro ficou ótimo.", {"oneoff": [_out(2400, "Revisão completa do carro", "transporte")]}), default=True),
                      _o("remendar", "Só o essencial (R$ 900)", "Barato, mas pode dar problema depois.", _oc(0.6, "Foi suficiente por enquanto.", {"oneoff": [_out(900, "Reparo essencial", "transporte")]}), _oc(0.4, "O problema voltou e saiu mais caro.", {"oneoff": [_out(900, "Reparo essencial", "transporte"), _out(2200, "Novo conserto", "transporte")]})))),
    EventDef("d_reforma_casa", "Reforma na casa", "A casa pede uma reforma (R$ 6.000): telhado, pintura e hidráulica.", "FINANCIAL", "USER", False, 1, (1, 1), 0.7, _always,
             options=(_o("reformar", "Reformar agora", "Valoriza e evita problemas.", _oc(1.0, "A casa ficou renovada.", {"oneoff": [_out(6000, "Reforma da casa", "moradia")], "life": {"satisfaction": 3, "quality": 2}}), cost=6000),
                      _o("adiar", "Adiar", "O problema pode aumentar.", _oc(0.5, "Nada aconteceu por enquanto.", {}), _oc(0.5, "Uma infiltração piorou o estrago.", {"oneoff": [_out(3500, "Reparo emergencial", "moradia")], "life": {"wellbeing": -2}}), default=True))),
    EventDef("d_terreno_oportunidade", "Terreno em área que vai valorizar", "Um corretor oferece um terreno de R$ 30.000 que, segundo ele, vai dobrar de preço.", "FINANCIAL", "USER", True, 1, (1, 1), 0.5, _has_salary,
             options=(_o("comprar", "Comprar o terreno", "Risco de não valorizar.", _oc(0.35, "O terreno valorizou e você o revendeu com lucro.", {"oneoff": [_out(30000, "Compra de terreno", "outros"), _in(45000, "Venda do terreno", "outros")]}),
                         _oc(0.65, "O terreno não valorizou; você o revendeu no prejuízo.", {"oneoff": [_out(30000, "Compra de terreno", "outros"), _in(26000, "Venda do terreno", "outros")]}), cost=30000),
                      _o("passar", "Passar", "Sem risco.", _oc(1.0, "Você passou a oportunidade.", {}), default=True))),
    EventDef("d_anjo_investidor", "Investidor-anjo quer entrar na empresa", "Um investidor-anjo propõe comprar parte da sua empresa para impulsionar o negócio.", "FINANCIAL", "USER", True, 1, (1, 1), 0.6, _has_company,
             options=(_o("aceitar", "Aceitar o aporte", "Dinheiro agora, menos controle.", _oc(0.6, "O investidor agregou contatos e você recebeu um bônus.", {"oneoff": [_in(8000, "Bônus do aporte do investidor", "outros")], "life": {"satisfaction": 2}}), _oc(0.4, "Houve atritos com o investidor.", {"oneoff": [_in(3000, "Bônus do aporte do investidor", "outros")], "life": {"wellbeing": -3}})),
                      _o("recusar", "Recusar e crescer sozinho(a)", "Mantém o controle.", _oc(1.0, "Você seguiu independente.", {}), default=True))),
    EventDef("d_greve_equipe", "Equipe pede reajuste", "Os funcionários da sua empresa pedem um reajuste coletivo e ameaçam parar.", "FINANCIAL", "USER", False, 1, (1, 1), 0.6, _has_company,
             options=(_o("conceder", "Conceder o reajuste (R$ 2.000 de impacto)", "Equipe motivada.", _oc(1.0, "A equipe agradeceu e o clima melhorou.", {"oneoff": [_out(2000, "Reajuste da equipe", "outros")], "life": {"satisfaction": 2}}), cost=2000),
                      _o("negociar", "Negociar um meio-termo", "Metade agora.", _oc(0.7, "Chegaram a um acordo.", {"oneoff": [_out(1000, "Reajuste parcial da equipe", "outros")]}), _oc(0.3, "Houve paralisação de alguns dias.", {"oneoff": [_out(1500, "Prejuízo da paralisação", "outros")], "life": {"wellbeing": -3}}), default=True),
                      _o("recusar", "Recusar", "Mantém os custos.", _oc(0.4, "Eles aceitaram a situação.", {}), _oc(0.6, "A equipe parou por uma semana.", {"oneoff": [_out(3500, "Prejuízo da paralisação", "outros")], "life": {"wellbeing": -4}})))),
    EventDef("d_concorrente_parceria", "Concorrente propõe parceria", "Um concorrente da sua região propõe dividir fornecedores e campanhas.", "FINANCIAL", "USER", True, 1, (1, 1), 0.6, _has_company,
             options=(_o("aceitar", "Aceitar a parceria", "Ganho de escala, risco de dependência.", _oc(0.6, "A parceria reduziu custos e rendeu uma economia.", {"oneoff": [_in(4000, "Economia da parceria", "outros")], "life": {"satisfaction": 2}}), _oc(0.4, "A parceria atrapalhou mais do que ajudou.", {"oneoff": [_out(2000, "Prejuízo da parceria", "outros")]})),
                      _o("recusar", "Recusar", "Sem mudanças.", _oc(1.0, "Você manteve a sua independência.", {}), default=True))),
    EventDef("d_feira_negocios", "Feira de negócios", "Uma grande feira do seu setor está com vagas de expositor.", "FINANCIAL", "USER", True, 1, (1, 1), 0.7, _has_company,
             options=(_o("expor", "Montar um estande (R$ 4.000)", "Visibilidade e contatos.", _oc(0.55, "Fechou ótimos contatos e vendas.", {"oneoff": [_out(4000, "Estande na feira", "outros"), _in(7500, "Vendas na feira", "outros")], "life": {"satisfaction": 2}}), _oc(0.45, "Poucos visitantes; não cobriu o custo.", {"oneoff": [_out(4000, "Estande na feira", "outros"), _in(2000, "Vendas na feira", "outros")]}), cost=4000),
                      _o("visitar", "Só visitar (R$ 300)", "Ver as tendências.", _oc(1.0, "Você voltou com ideias novas.", {"oneoff": [_out(300, "Visita à feira", "outros")], "life": {"quality": 1}}), cost=300),
                      _o("ignorar", "Não ir", "Sem gastos.", _oc(1.0, "Você ficou no trabalho.", {}), default=True))),
    EventDef("d_checkup_anual", "Check-up anual completo", "Faz tempo que você não faz exames. Fazer um check-up completo (R$ 700)?", "PERSONAL", "USER", True, 1, (1, 1), 0.8, _sick,
             options=(_o("fazer", "Fazer o check-up", "Prevenir é melhor.", _oc(0.4, "Os exames pegaram um problema cedo.", {"oneoff": [_out(700, "Check-up completo", "saude")], "life": {"health": 4, "wellbeing": 1}}), _oc(0.6, "Está tudo bem: tranquilidade.", {"oneoff": [_out(700, "Check-up completo", "saude")], "life": {"health": 1, "wellbeing": 2}}), cost=700),
                      _o("adiar", "Deixar para depois", "Economiza hoje.", _oc(1.0, "Você adiou.", {"life": {"health": -1}}), default=True))),
    EventDef("d_doacao", "Campanha de doação", "Uma causa que você apoia faz uma campanha de arrecadação.", "PERSONAL", "USER", True, 1, (1, 1), 0.6, _has_salary,
             options=(_o("doar", "Doar R$ 300", "Ajuda quem precisa.", _oc(1.0, "Sua doação ajudou muita gente.", {"oneoff": [_out(300, "Doação", "outros")], "life": {"satisfaction": 3, "social": 1}}), cost=300),
                      _o("nao", "Não doar agora", "Fica para outra vez.", _oc(1.0, "Você não participou.", {}), default=True))),
)

# ------------------------------------------------------------ decisões de grande impacto (carreira, família, patrimônio, negócios)
_has_company_or_salary = lambda m, c: 1.0 if (c["companies"] or c["salary"] > 0) else 0.0                      # noqa: E731
_has_partner = lambda m, c: 1.0 if c["partner"] else 0.0                                                      # noqa: E731
MONTHLY = MONTHLY + (
    EventDef("d_promocao_gerencia", "Convite para virar gerente", "A empresa quer promover você a gerente: mais salário e responsabilidade, mas muito mais pressão.", "FINANCIAL", "USER", True, 2, (1, 1), 0.5,
             lambda m, c: _has_job(m, c) * (1.0 if c["months"] >= 18 else 0.0),
             options=(_o("aceitar", "Aceitar a promoção", "Salário bem maior; estresse maior.", _oc(0.7, "Você foi bem na gestão e o salário subiu muito.", {"raise_pct": 22, "merit": 14, "life": {"wellbeing": -5, "health": -3, "satisfaction": 4}}),
                         _oc(0.3, "A pressão foi grande, mas você manteve o cargo com o aumento.", {"raise_pct": 15, "life": {"wellbeing": -9, "health": -5}})),
                      _o("recusar", "Recusar e continuar na função", "Sem mudanças.", _oc(1.0, "Você preferiu a tranquilidade.", {"life": {"wellbeing": 2}}), default=True))),
    EventDef("d_demissao_voluntaria", "Pedir demissão para empreender?", "Uma ideia de negócio não sai da sua cabeça. Largar o emprego e se arriscar?", "FINANCIAL", "USER", True, 2, (1, 1), 0.35, _stable,
             options=(_o("sair", "Pedir demissão e empreender", "Alto risco, alto retorno.", _oc(0.35, "O negócio decolou e rendeu muito.", {"oneoff": [_in(35000, "Lucro do novo negócio", "outros")], "income_pct": 0, "life": {"satisfaction": 8, "wellbeing": 3}}),
                         _oc(0.65, "O negócio não deu certo e você perdeu economias.", {"oneoff": [_out(24000, "Prejuízo do negócio fracassado", "outros")], "life": {"satisfaction": -4, "wellbeing": -9}})),
                      _o("ficar", "Continuar empregado e testar nas horas livres", "Mais seguro, mais devagar.", _oc(1.0, "Você tocou o projeto aos poucos.", {"merit": -2, "life": {"quality": 2}}), default=True))),
    EventDef("d_casa_propria", "Oportunidade de casa própria", "Uma casa abaixo do preço de mercado apareceu (entrada de R$ 40.000 e prestações altas).", "FINANCIAL", "USER", True, 2, (1, 1), 0.4, _has_salary,
             options=(_o("comprar", "Comprar com a entrada", "Patrimônio, mas aperta o orçamento.", _oc(1.0, "Você fechou o negócio: a casa é sua.", {"oneoff": [_out(40000, "Entrada da casa", "moradia")], "life": {"satisfaction": 7, "quality": 4}}), cost=40000),
                      _o("passar", "Deixar passar", "Segue como está.", _oc(1.0, "Você deixou passar.", {}), default=True))),
    EventDef("d_cripto_oportunidade", "Mercado em pânico: comprar na queda?", "O mercado despencou e muita gente está vendendo. Você tem R$ 20.000 parados.", "FINANCIAL", "USER", True, 2, (1, 1), 0.5, _has_salary,
             options=(_o("comprar", "Colocar os R$ 20.000", "Pode multiplicar ou afundar.", _oc(0.45, "O mercado se recuperou e o aporte rendeu muito.", {"oneoff": [_out(20000, "Aporte na queda"), _in(34000, "Resgate valorizado", "outros")]}),
                         _oc(0.55, "A queda continuou e você perdeu parte do aporte.", {"oneoff": [_out(20000, "Aporte na queda"), _in(11000, "Resgate com prejuízo", "outros")], "life": {"wellbeing": -3}}), cost=20000),
                      _o("esperar", "Esperar passar", "Sem risco.", _oc(1.0, "Você ficou de fora.", {}), default=True))),
    EventDef("d_filho_escola", "Escola dos filhos", "A escola pública do bairro está ruim. Colocar os filhos em uma escola particular (R$ 2.500/mês) ou reforçar em casa?", "PERSONAL", "USER", False, 2, (1, 1), 0.7,
             lambda m, c: 1.0 if c["children"] else 0.0,
             options=(_o("particular", "Escola particular", "Desenvolvimento melhor, custo alto.", _oc(1.0, "Os filhos se adaptaram e melhoraram.", {"oneoff": [_out(2500, "Matrícula e mensalidade da escola", "educacao")], "life": {"satisfaction": 4, "quality": 2}}), cost=2500),
                      _o("casa", "Reforçar em casa", "Mais tempo seu, menos dinheiro.", _oc(1.0, "Você se dedicou aos estudos deles.", {"life": {"wellbeing": -2, "satisfaction": 2}}), default=True))),
    EventDef("d_crise_relacionamento", "Crise no relacionamento", "Você e seu par estão brigando muito. Terapia de casal, viagem para reaproximar ou deixar como está?", "PERSONAL", "USER", False, 2, (1, 1), 0.6, _has_partner,
             options=(_o("terapia", "Terapia de casal (R$ 1.500)", "Investimento na relação.", _oc(0.7, "A terapia aproximou vocês.", {"oneoff": [_out(1500, "Terapia de casal", "saude")], "relationship_affinity": 12, "life": {"wellbeing": 3}}),
                         _oc(0.3, "A terapia ajudou pouco.", {"oneoff": [_out(1500, "Terapia de casal", "saude")], "relationship_affinity": 3}), cost=1500),
                      _o("viagem", "Viagem a dois (R$ 4.000)", "Memórias novas.", _oc(0.6, "A viagem renovou o clima.", {"oneoff": [_out(4000, "Viagem a dois", "lazer")], "relationship_affinity": 15, "life": {"satisfaction": 4}}),
                         _oc(0.4, "Brigaram na viagem.", {"oneoff": [_out(4000, "Viagem a dois", "lazer")], "relationship_affinity": -8}), cost=4000),
                      _o("nada", "Deixar como está", "A relação pode esfriar.", _oc(1.0, "O clima continuou pesado.", {"relationship_affinity": -10, "life": {"wellbeing": -3}}), default=True))),
    EventDef("d_burnout_ferias", "Esgotamento no trabalho", "Você está exausto(a). Tirar um mês de licença sem salário, reduzir a jornada ou seguir no ritmo?", "PERSONAL", "USER", False, 2, (1, 1), 0.6, _has_job,
             options=(_o("licenca", "Licença de um mês (perde ~R$ 4.000)", "Recupera tudo.", _oc(1.0, "Você voltou renovado(a).", {"oneoff": [_out(4000, "Renda perdida na licença", "outros")], "life": {"health": 8, "wellbeing": 10}})),
                      _o("reduzir", "Reduzir a jornada", "Menos renda, mais vida.", _oc(1.0, "A rotina ficou mais leve.", {"merit": -4, "life": {"health": 4, "wellbeing": 6}})),
                      _o("seguir", "Seguir no ritmo", "Pode cobrar o preço.", _oc(0.5, "Você aguentou.", {"merit": 4}), _oc(0.5, "Seu corpo não aguentou: afastamento e gastos.", {"oneoff": [_out(3500, "Tratamento e afastamento", "saude")], "life": {"health": -10, "wellbeing": -9}}), default=True))),
    EventDef("d_heranca_conflito", "Herança em disputa", "Parentes disputam um imóvel deixado por um familiar. Fazer acordo ou ir à justiça?", "FINANCIAL", "USER", False, 2, (1, 1), 0.3, _always,
             options=(_o("acordo", "Fazer acordo e dividir", "Rápido, menor ganho.", _oc(1.0, "A família chegou a um acordo.", {"oneoff": [_in(18000, "Parte da herança", "outros")], "relationship_affinity": 3}), default=True),
                      _o("justica", "Ir à justiça (R$ 6.000 em custas)", "Pode render mais, desgasta a família.", _oc(0.45, "Você ganhou a maior parte.", {"oneoff": [_out(6000, "Custas judiciais"), _in(60000, "Herança recebida", "outros")], "relationship_affinity": -10}),
                         _oc(0.55, "O processo foi longo e rendeu pouco.", {"oneoff": [_out(6000, "Custas judiciais"), _in(14000, "Herança recebida", "outros")], "relationship_affinity": -12, "life": {"wellbeing": -5}}), cost=6000))),
    EventDef("d_proposta_exterior", "Proposta de trabalho no exterior", "Uma multinacional oferece um cargo bem melhor em outro país, com mudança paga pela empresa.", "FINANCIAL", "USER", True, 2, (1, 1), 0.35,
             lambda m, c: _has_job(m, c) * (1.0 if c["months"] >= 12 else 0.0),
             options=(_o("aceitar", "Aceitar e se mudar", "Salário maior; vida social abalada.", _oc(0.65, "A mudança deu certo: você ganha bem mais.", {"raise_pct": 28, "merit": 10, "relationship_affinity": -6, "life": {"satisfaction": 4, "social": -6}}),
                         _oc(0.35, "A adaptação foi difícil.", {"raise_pct": 14, "relationship_affinity": -9, "life": {"wellbeing": -8, "social": -8}})),
                      _o("recusar", "Recusar", "Fica onde está.", _oc(1.0, "Você ficou perto de quem ama.", {"relationship_affinity": 3}), default=True))),
    EventDef("d_denuncia_chefe", "Irregularidade no trabalho", "Você descobriu uma irregularidade grave na empresa. Denunciar, ficar calado(a) ou negociar vantagem?", "FINANCIAL", "USER", False, 2, (1, 1), 0.3, _has_job,
             options=(_o("denunciar", "Denunciar", "Certo, porém arriscado.", _oc(0.5, "A denúncia foi acatada e você foi reconhecido(a).", {"merit": 16, "life": {"satisfaction": 5}}), _oc(0.5, "Você sofreu retaliação e perdeu espaço.", {"merit": -22, "life": {"wellbeing": -8}})),
                      _o("calar", "Ficar calado(a)", "Sem confusão, consciência pesada.", _oc(1.0, "Você ignorou o caso.", {"life": {"satisfaction": -3}}), default=True),
                      _o("negociar", "Negociar vantagem", "Antiético e perigoso.", _oc(0.4, "Você ganhou uma vantagem.", {"raise_pct": 12, "life": {"satisfaction": -5}}), _oc(0.6, "Descobriram e você foi advertido(a).", {"merit": -30, "life": {"wellbeing": -10}})))),
    EventDef("d_investir_negocio_amigo", "Sociedade com um amigo", "Um amigo propõe abrir um negócio juntos (você entra com R$ 25.000).", "FINANCIAL", "USER", True, 2, (1, 1), 0.45, _has_salary,
             options=(_o("entrar", "Entrar na sociedade", "Pode render bem; pode acabar com a amizade.", _oc(0.4, "O negócio rendeu e a amizade ficou.", {"oneoff": [_out(25000, "Aporte na sociedade"), _in(52000, "Retorno da sociedade", "outros")], "relationship_affinity": 4}),
                         _oc(0.6, "O negócio quebrou e a amizade também.", {"oneoff": [_out(25000, "Aporte na sociedade"), _in(5000, "Sobra do negócio", "outros")], "relationship_affinity": -10, "life": {"wellbeing": -6}}), cost=25000),
                      _o("recusar", "Recusar", "Mantém a amizade e o dinheiro.", _oc(1.0, "Você recusou com jeito.", {}), default=True))),
    EventDef("d_saude_cirurgia", "Cirurgia eletiva", "O médico recomenda uma cirurgia que melhora muito sua qualidade de vida. Pelo plano há fila de 8 meses; particular custa R$ 12.000.", "PERSONAL", "USER", False, 2, (1, 1), 0.4, _sick,
             options=(_o("particular", "Fazer particular", "Rápido e caro.", _oc(1.0, "A cirurgia correu bem.", {"oneoff": [_out(12000, "Cirurgia particular", "saude")], "life": {"health": 14, "wellbeing": 8}}), cost=12000),
                      _o("fila", "Esperar na fila", "Barato, mas o problema persiste.", _oc(1.0, "Você seguiu na fila, com desconforto.", {"life": {"health": -4, "wellbeing": -4}}), default=True))),
    EventDef("d_curso_dinheiro_bolsa", "Bolsa de estudos", "Você ganhou uma bolsa parcial para um curso muito concorrido, mas exige muito tempo.", "PERSONAL", "USER", True, 2, (1, 1), 0.5, _has_salary,
             options=(_o("aceitar", "Aceitar a bolsa", "Currículo mais forte, agenda cheia.", _oc(1.0, "Você se dedicou e saiu na frente.", {"merit": 14, "life": {"quality": 4, "wellbeing": -3}})),
                      _o("recusar", "Recusar", "Sem sobrecarga.", _oc(1.0, "Você deixou a vaga para outra pessoa.", {}), default=True))),
    EventDef("d_roubo_assalto", "Assalto", "Você foi vítima de um assalto e perdeu pertences e documentos.", "PERSONAL", "USER", False, 2, (1, 1), 0.4, _always,
             options=(_o("registrar", "Registrar e repor tudo (R$ 3.500)", "Reposição completa.", _oc(1.0, "Você repôs o que perdeu.", {"oneoff": [_out(3500, "Reposição de pertences", "outros")], "life": {"wellbeing": -4}}), default=True),
                      _o("so_basico", "Repor só o essencial (R$ 1.200)", "Economiza, com transtornos.", _oc(1.0, "Você resolveu o básico.", {"oneoff": [_out(1200, "Reposição básica", "outros")], "life": {"wellbeing": -6, "quality": -2}})))),
)

from backend.services import economy_stories as _st  # noqa: E402  — situações com 4 opções e cadeias de consequências

MONTHLY = tuple(_dc.replace(d, prob=d.prob * _st.RARE.get(d.key, 1.0)) for d in MONTHLY) + _st.STORIES
MONTHLY = tuple(_with_meet(d) for d in MONTHLY)
MONTHLY_BY_KEY = {e.key: e for e in MONTHLY}
CATALOG_BY_KEY.update(MONTHLY_BY_KEY)
