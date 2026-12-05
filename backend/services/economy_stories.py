"""Situações com 4 opções e consequências no futuro (dados). Complementa `economy_events.MONTHLY`.

Efeitos novos de uma opção (além dos do motor):
  work_level  "REDUCED" | "NORMAL" | "INTENSE": muda a jornada de verdade (horas livres e renda)
  lose_job    True: encerra os empregos ativos
  jail        meses de prisão (ver jail_service)
  follow      {"key", "delay", "prob"}: daqui a `delay` meses, com probabilidade `prob`, surge a decisão `key` (cadeia de situações)
Eventos "de cadeia" (cond = _never) nunca são sorteados: só aparecem como consequência de uma escolha anterior.
"""
import math

from backend.services.economy_events import EventDef, _in, _o, _oc, _out

_never = lambda m, c: 0.0                                                          # noqa: E731
_job = lambda m, c: 1.0 if c["salary"] > 0 and c["months"] >= 3 else 0.0           # noqa: E731
_adult = lambda m, c: 1.0 if c.get("age", 30) >= 18 and not c.get("in_jail") else 0.0   # noqa: E731


def _follow(key: str, delay: int, prob: float = 1.0) -> dict:
    return {"key": key, "delay": delay, "prob": prob}


def _jail(months: int, why: str) -> dict:
    return {"jail": months, "follow": _follow("s_recomeco", months), "life": {"wellbeing": -10, "satisfaction": -10}, "why": why}


def _court(key: str, name: str, desc: str, sev: int, lawyer: int) -> EventDef:
    """Audiência: o que você diz ao juiz muda a sentença. `sev` = meses de pena-base do crime."""
    c = lambda f: max(1, math.ceil(sev * f))                                         # noqa: E731
    return EventDef(key, name, desc, "PERSONAL", "USER", False, 3, (1, 1), 1.0, _never, options=(
        _o("confessar", "Confessar e colaborar com a Justiça", "Costuma reduzir a pena, mas é uma confissão.",
           _oc(0.7, "O juiz reconheceu a confissão e aplicou pena reduzida.", _jail(c(0.4), name)),
           _oc(0.3, "Mesmo com a confissão, o juiz foi duro com você.", _jail(c(0.7), name)), default=True),
        _o("negar", "Negar tudo", "Pode livrar você... ou piorar muito.",
           _oc(0.45, "As provas não bastaram: você foi absolvido(a).", {"life": {"wellbeing": 3, "satisfaction": 2}}),
           _oc(0.55, "O juiz não acreditou e a pena foi agravada.", _jail(c(1.5), name))),
        _o("advogado", f"Contratar um bom advogado (R$ {lawyer:,})".replace(",", "."), "Caro, mas aumenta muito as suas chances.",
           _oc(0.55, "O advogado conseguiu a absolvição.", {"life": {"wellbeing": 2}}),
           _oc(0.45, "O advogado reduziu a pena ao mínimo.", _jail(c(0.5), name)), cost=lawyer),
        _o("delatar", "Entregar quem estava por trás de tudo", "Pode render um acordo, mas cria inimigos.",
           _oc(0.5, "A delação foi aceita: pena bem pequena, mas você passou a ter medo.", {**_jail(c(0.2), name), "life": {"wellbeing": -14, "satisfaction": -8, "social": -6}}),
           _oc(0.5, "Ninguém acreditou na sua versão.", _jail(c(1.0), name))),
    ))


STORIES: tuple[EventDef, ...] = (
    # ------------------------------------------------------------ crime e consequências
    EventDef("s_pacote", "Um favor bem pago", "Um conhecido pede que você leve um pacote lacrado a um endereço do outro lado da cidade e paga R$ 1.500 pelo \"favor\".",
             "FINANCIAL", "USER", True, 2, (1, 1), 0.7, _adult, options=(
        _o("levar", "Levar o pacote sem perguntar (R$ 1.500)", "Dinheiro fácil. Será que é só isso?",
           _oc(1.0, "Você entregou o pacote e recebeu o dinheiro. Ninguém falou mais nada... por enquanto.", {"oneoff": [_in(1500, "Entrega de pacote", "outros")], "follow": _follow("s_pacote_corte", 3, 0.6)})),
        _o("perguntar", "Perguntar o que tem dentro", "Ele pode se irritar, mas você fica sabendo.",
           _oc(0.55, "Ele desconversou e retirou a oferta. Você ficou com uma má impressão.", {"life": {"wellbeing": -1}}),
           _oc(0.45, "Disse que eram documentos. Você levou por R$ 1.000 e nada aconteceu.", {"oneoff": [_in(1000, "Entrega de documentos", "outros")]})),
        _o("abrir", "Abrir o pacote antes", "Você descobre o que é, mas já estará envolvido(a).",
           _oc(0.5, "Havia droga. Você devolveu e se afastou; ele ficou furioso.", {"life": {"wellbeing": -6, "satisfaction": -3}}),
           _oc(0.5, "Eram só documentos. Você entregou e recebeu R$ 1.500.", {"oneoff": [_in(1500, "Entrega de documentos", "outros")]})),
        _o("recusar", "Recusar e se afastar dessa pessoa", "Sem dinheiro, sem risco.", _oc(1.0, "Você recusou. Foi a escolha mais segura.", {"life": {"satisfaction": 1}}), default=True),
    )),
    _court("s_pacote_corte", "Intimação: você vai depor", "O pacote que você entregou há alguns meses tinha drogas. Você está na audiência, diante do juiz, e precisa decidir o que dizer.", 10, 8000),
    EventDef("s_briga", "Confusão no bar", "Numa noite com os amigos, um desconhecido provoca você e a discussão esquenta.",
             "PERSONAL", "USER", False, 2, (1, 1), 0.5, lambda m, c: _adult(m, c) * (1.0 if c.get("age", 30) <= 45 else 0.4), options=(
        _o("sair", "Sair de perto e ir embora", "Orgulho ferido, mas sem problemas.", _oc(1.0, "Você foi embora. Dormiu mal, mas sem confusão.", {"life": {"wellbeing": -2}}), default=True),
        _o("conversar", "Tentar acalmar a situação", "Funciona se ele estiver disposto.",
           _oc(0.6, "A conversa funcionou e vocês acabaram rindo.", {"life": {"satisfaction": 2, "social": 2}}),
           _oc(0.4, "Ele não quis papo e te empurrou: você saiu machucado(a).", {"life": {"health": -4, "wellbeing": -3}})),
        _o("brigar", "Revidar", "Você não vai levar desaforo.",
           _oc(0.5, "Você levou a melhor, mas alguém chamou a polícia.", {"life": {"wellbeing": -2}, "follow": _follow("s_briga_corte", 2)}),
           _oc(0.5, "Saiu ferido(a) e ainda foi levado(a) à delegacia.", {"life": {"health": -8, "wellbeing": -5}, "follow": _follow("s_briga_corte", 2)})),
        _o("amigos", "Chamar os amigos para resolver", "A confusão pode ficar muito maior.",
           _oc(0.5, "Os amigos te apoiaram e o sujeito foi embora.", {"life": {"social": 2}}),
           _oc(0.5, "Virou uma briga generalizada e a polícia apareceu.", {"life": {"health": -5, "wellbeing": -4}, "follow": _follow("s_briga_corte", 2)})),
    )),
    _court("s_briga_corte", "Audiência: lesão corporal", "Você responde por lesão corporal após a briga no bar e está diante do juiz.", 4, 4000),
    EventDef("s_sonegacao", "O \"jeitinho\" com o imposto", "O seu contador sugere deixar de declarar parte do faturamento da empresa: \"todo mundo faz, e você economiza R$ 12.000\".",
             "FINANCIAL", "USER", False, 2, (1, 1), 0.6, lambda m, c: _adult(m, c) * (1.0 if c["companies"] else 0.0), options=(
        _o("sonegar", "Aceitar sonegar (economiza R$ 12.000)", "Dinheiro no bolso agora, risco depois.",
           _oc(1.0, "O imposto ficou menor este mês. O contador garantiu que ninguém vai notar.", {"oneoff": [_in(12000, "Imposto não recolhido", "outros")], "follow": _follow("s_sonegacao_corte", 5, 0.5)})),
        _o("regularizar", "Recusar e declarar tudo", "Paga o imposto cheio, dorme tranquilo(a).", _oc(1.0, "Tudo declarado. Mais caro, porém limpo.", {"life": {"satisfaction": 2}}), default=True),
        _o("trocar", "Trocar de contador (R$ 1.500)", "Um profissional sério evita problemas futuros.", _oc(1.0, "O novo contador organizou a contabilidade e achou deduções legais.", {"oneoff": [_in(2500, "Economia tributária legal", "outros")], "life": {"quality": 1}}), cost=1500),
        _o("denunciar", "Denunciar a proposta à Receita", "Ético, mas cria um atrito grande.",
           _oc(0.5, "O contador saiu, e você ganhou fama de correto(a).", {"merit": 4, "life": {"satisfaction": 2}}),
           _oc(0.5, "A Receita cobrou uma auditoria e deu trabalho.", {"oneoff": [_out(3000, "Auditoria fiscal", "outros")], "life": {"wellbeing": -3}})),
    )),
    _court("s_sonegacao_corte", "Processo por sonegação fiscal", "A Receita cruzou os dados e abriu um processo por sonegação contra você. Você está diante do juiz.", 8, 12000),
    EventDef("s_bebado", "Última saideira", "Você bebeu bastante numa festa e precisa voltar para casa. O carro está logo ali.",
             "PERSONAL", "USER", False, 2, (1, 1), 0.6, lambda m, c: _adult(m, c) * (1.0 if c.get("has_vehicle") else 0.0), options=(
        _o("dirigir", "Dirigir até em casa", "Você acha que está bem.",
           _oc(0.7, "Chegou em casa sem problemas, mas com muita sorte.", {"life": {"wellbeing": -1}}),
           _oc(0.3, "Você bateu em outro carro e feriu alguém.", {"life": {"wellbeing": -8, "health": -3}, "oneoff": [_out(4000, "Conserto e indenização", "outros")], "follow": _follow("s_bebado_corte", 2)})),
        _o("taxi", "Pedir um carro por aplicativo (R$ 60)", "Barato perto do risco.", _oc(1.0, "Você chegou bem e deixou o carro para buscar depois.", {"oneoff": [_out(60, "Carro por aplicativo", "transporte")]}), cost=60, default=True),
        _o("dormir", "Dormir no local da festa", "Desconfortável, mas seguro.", _oc(1.0, "Você dormiu num sofá e voltou de manhã.", {"life": {"health": -1, "wellbeing": -1}})),
        _o("carona", "Pedir carona a um amigo sóbrio", "Depende de quem está por perto.",
           _oc(0.7, "Um amigo te levou em segurança.", {"life": {"social": 1}}),
           _oc(0.3, "Ninguém estava sóbrio e você acabou dirigindo.", {"life": {"wellbeing": -2}, "follow": _follow("s_bebado_corte", 2, 0.3)})),
    )),
    _court("s_bebado_corte", "Audiência: embriaguez ao volante", "Você foi flagrado(a) dirigindo alcoolizado(a) e causou um acidente. Está diante do juiz.", 6, 6000),
    EventDef("s_recomeco", "Recomeço depois da cadeia", "Você cumpriu a pena e saiu. Sem emprego, com antecedentes e a vida bagunçada. Como recomeçar?",
             "PERSONAL", "USER", False, 3, (1, 1), 1.0, _never, options=(
        _o("familia", "Pedir ajuda à família e aos amigos", "Orgulho de lado, apoio em volta.", _oc(0.7, "Quem gosta de você abriu a porta e ajudou a se reerguer.", {"relationship_affinity": 5, "life": {"wellbeing": 8, "satisfaction": 6, "social": 5}}),
           _oc(0.3, "Alguns se afastaram, mas outros ficaram.", {"relationship_affinity": -2, "life": {"wellbeing": 3, "social": 2}})),
        _o("curso", "Entrar num curso de reinserção (R$ 300)", "Qualifica para o mercado.", _oc(1.0, "O curso deu um rumo e você conheceu gente boa.", {"oneoff": [_out(300, "Curso de reinserção", "educacao")], "merit": 4, "life": {"quality": 8, "wellbeing": 5}}), cost=300),
        _o("terapia", "Buscar terapia e grupo de apoio", "Cuida da cabeça primeiro.", _oc(1.0, "Aos poucos você voltou a se sentir pessoa.", {"life": {"wellbeing": 12, "satisfaction": 6, "health": 3}})),
        _o("bico", "Aceitar qualquer bico para pagar as contas", "Resolve o aperto, mas não muda a vida.", _oc(1.0, "O dinheiro curto entrou, mas o cansaço também.", {"oneoff": [_in(1200, "Bicos pós-liberdade", "outros")], "life": {"wellbeing": -2, "quality": 2}}), default=True),
    )),
    # ------------------------------------------------------------ trabalho: mais tempo por mais dinheiro, e vice-versa
    EventDef("s_vaga_horas", "Cargo maior, jornada maior", "A chefia ofereceu um cargo de mais responsabilidade, com salário bem maior... e jornada puxada.",
             "FINANCIAL", "USER", True, 2, (1, 1), 1.0, lambda m, c: _job(m, c) * (1.0 if c["months"] >= 6 and c.get("work_level") != "INTENSE" else 0.0), options=(
        _o("intensa", "Aceitar o cargo com jornada intensa", "Mais dinheiro, bem menos tempo livre.",
           _oc(1.0, "Você assumiu o cargo: salário maior e jornada intensa.", {"work_level": "INTENSE", "raise_pct": 18, "merit": 8, "life": {"satisfaction": 2}, "follow": _follow("s_esgotamento", 4, 0.6)})),
        _o("hibrido", "Aceitar só com horário flexível", "Eles podem aceitar ou não.",
           _oc(0.45, "Toparam o horário flexível: aumento sem aumentar a jornada.", {"raise_pct": 10, "merit": 5, "life": {"satisfaction": 3}}),
           _oc(0.55, "Disseram que o cargo exige dedicação total e a oferta caiu.", {"merit": -2})),
        _o("negociar", "Pedir o aumento sem mudar a jornada", "Arriscado.",
           _oc(0.35, "Aceitaram: mais salário, mesmas horas.", {"raise_pct": 12, "merit": 4}),
           _oc(0.4, "Deram só um reajuste pequeno.", {"raise_pct": 4}), _oc(0.25, "A chefia se incomodou com a exigência.", {"merit": -8, "life": {"wellbeing": -2}})),
        _o("recusar", "Recusar e manter a rotina", "Preserva o seu tempo.", _oc(1.0, "Você ficou como estava.", {"merit": -2, "life": {"wellbeing": 2}}), default=True),
    )),
    EventDef("s_esgotamento", "O corpo cobra a conta", "Meses de jornada intensa pesaram: sono ruim, irritação e dor de cabeça.", "PERSONAL", "USER", False, 2, (1, 1), 1.0, _never, options=(
        _o("seguir", "Seguir em frente, a carreira não pode parar", "Pode piorar muito.", _oc(0.5, "Você aguentou, mas a saúde piorou.", {"life": {"health": -10, "wellbeing": -10}}), _oc(0.5, "Você tirou de letra e foi reconhecido(a).", {"merit": 6, "life": {"wellbeing": -4}})),
        _o("reduzir", "Pedir para voltar à jornada normal", "Perde parte do ganho, ganha vida.", _oc(1.0, "Você voltou à jornada normal e respirou.", {"work_level": "NORMAL", "life": {"health": 5, "wellbeing": 8}}), default=True),
        _o("terapia", "Fazer terapia e ajustar a rotina (R$ 1.200)", "Cuida sem largar o cargo.", _oc(1.0, "A terapia ajudou a lidar com a pressão.", {"oneoff": [_out(1200, "Terapia", "saude")], "life": {"health": 4, "wellbeing": 7}}), cost=1200),
        _o("licenca", "Tirar uma licença médica", "Descansa, mas a chefia estranha.", _oc(1.0, "Você descansou algumas semanas e voltou melhor.", {"merit": -4, "life": {"health": 8, "wellbeing": 10}})),
    )),
    EventDef("s_reducao_jornada", "Hora de desacelerar?", "Você anda sem tempo para nada. Dá para negociar uma jornada mais leve, com salário proporcionalmente menor.", "FINANCIAL", "USER", True, 1, (1, 1), 0.6,
             lambda m, c: _job(m, c) * (1.0 if c.get("work_level") != "REDUCED" and (c["health"] < 70 or c.get("stress", 0) > 35) else 0.0), options=(
        _o("reduzir", "Pedir jornada reduzida", "Ganha tempo e saúde, ganha menos.", _oc(0.75, "A empresa aceitou: jornada reduzida e salário menor.", {"work_level": "REDUCED", "life": {"health": 4, "wellbeing": 6}}), _oc(0.25, "Negaram o pedido e acharam que você estava desmotivado(a).", {"merit": -5})),
        _o("manter", "Manter como está", "Sem mudanças.", _oc(1.0, "Você seguiu o ritmo de sempre.", {}), default=True),
        _o("ferias", "Pedir férias adiantadas (R$ 800)", "Respira sem mexer no contrato.", _oc(1.0, "As férias recarregaram as baterias.", {"oneoff": [_out(800, "Descanso", "lazer")], "life": {"health": 3, "wellbeing": 7, "satisfaction": 3}}), cost=800),
        _o("freela", "Reduzir e complementar com freelas", "Mais flexível, renda irregular.", _oc(0.6, "Os freelas compensaram parte da perda.", {"work_level": "REDUCED", "oneoff": [_in(1500, "Freelas", "outros")], "life": {"wellbeing": 4}}), _oc(0.4, "Os freelas foram poucos.", {"work_level": "REDUCED", "oneoff": [_in(400, "Freelas", "outros")]})),
    )),
    EventDef("s_layoff", "Boatos de demissão em massa", "Corre na empresa que haverá cortes. Ninguém confirma, mas o clima está tenso.", "FINANCIAL", "USER", False, 2, (1, 1), 0.45, _job, options=(
        _o("destacar", "Se destacar: fazer hora extra e mostrar resultado", "Cansa, mas protege o emprego.", _oc(1.0, "Você se esforçou e a chefia reconheceu o empenho.", {"merit": 12, "life": {"wellbeing": -3, "health": -1}})),
        _o("procurar", "Atualizar o currículo e procurar outro lugar", "Plano B pronto.", _oc(0.5, "Você fez contatos e recebeu uma proposta melhor: aumento!", {"raise_pct": 8, "merit": 3}), _oc(0.5, "As entrevistas ajudaram a se preparar, nada concreto ainda.", {"merit": 2})),
        _o("pdv", "Aderir ao programa de desligamento voluntário", "Indenização agora, desemprego depois.", _oc(1.0, "Você saiu com a indenização de R$ 10.000.", {"lose_job": True, "oneoff": [_in(10000, "Indenização do desligamento", "outros")], "life": {"wellbeing": -3}})),
        _o("quieto", "Ficar quieto e torcer", "Sem custo, sem controle.", _oc(0.7, "Os cortes não chegaram até você.", {}), _oc(0.3, "Você estava na lista: demitido(a) com R$ 4.000 de acerto.", {"lose_job": True, "oneoff": [_in(4000, "Acerto da demissão", "outros")], "life": {"wellbeing": -8, "satisfaction": -6}}), default=True),
    )),
    EventDef("s_chefe", "Um chefe difícil", "Seu chefe grita em reuniões e atribui o trabalho dos outros a ele mesmo. Você está esgotado(a) com a situação.", "PERSONAL", "USER", False, 2, (1, 1), 0.6, _job, options=(
        _o("rh", "Levar o caso ao RH", "Formal, mas pode virar represália.", _oc(0.5, "O RH tomou providências e o clima melhorou.", {"merit": 4, "life": {"satisfaction": 5}}), _oc(0.5, "O RH não fez nada e o chefe soube da denúncia.", {"merit": -8, "life": {"wellbeing": -6}})),
        _o("conversar", "Conversar diretamente com ele", "Exige coragem.", _oc(0.45, "Ele ouviu e mudou um pouco o trato.", {"life": {"satisfaction": 3}}), _oc(0.55, "Ele reagiu mal.", {"merit": -4, "life": {"wellbeing": -3}})),
        _o("sair", "Pedir demissão", "Libertador e arriscado.", _oc(1.0, "Você saiu. Alívio imediato, aperto financeiro à vista.", {"lose_job": True, "life": {"wellbeing": 4, "satisfaction": -2}})),
        _o("aguentar", "Aguentar em silêncio", "Corrói por dentro.", _oc(1.0, "Você seguiu, mas está cada vez mais cansado(a).", {"life": {"wellbeing": -6, "satisfaction": -5, "health": -2}}), default=True),
    )),
    EventDef("s_sem_diploma", "Falta um diploma", "A chefia comentou que o seu crescimento ali depende de ter uma graduação, e você ainda não tem.", "FINANCIAL", "USER", False, 1, (1, 1), 0.7,
             lambda m, c: _job(m, c) * (1.0 if not c.get("has_degree") and not c.get("enrolled") else 0.0), options=(
        _o("faculdade", "Planejar entrar numa faculdade", "O caminho mais longo e sólido.", _oc(1.0, "Você decidiu estudar: a chefia anotou a sua iniciativa. (Matricule-se na aba Carreira.)", {"merit": 8, "life": {"satisfaction": 2}})),
        _o("tecnico", "Fazer um curso técnico rápido (R$ 1.800)", "Rápido e dá resultado menor.", _oc(1.0, "O curso técnico melhorou o seu desempenho.", {"oneoff": [_out(1800, "Curso técnico", "educacao")], "merit": 10, "life": {"quality": 3}}), cost=1800),
        _o("certificacao", "Tirar certificações online (R$ 500)", "Barato e flexível.", _oc(0.6, "As certificações foram bem vistas.", {"oneoff": [_out(500, "Certificações", "educacao")], "merit": 6}), _oc(0.4, "Poucos deram valor.", {"oneoff": [_out(500, "Certificações", "educacao")], "merit": 2}), cost=500),
        _o("ignorar", "Ignorar e provar valor no trabalho", "Sem custo agora.", _oc(1.0, "Você seguiu como estava.", {}), default=True),
    )),
    # ------------------------------------------------------------ relações e vida
    EventDef("s_parceiro_cidade", "Seu parceiro recebeu uma proposta", "Seu parceiro(a) recebeu uma proposta ótima de emprego em outra cidade e quer saber o que você pensa.", "PERSONAL", "USER", True, 2, (1, 1), 0.5,
             lambda m, c: 1.0 if c.get("partner") and not c.get("in_jail") else 0.0, options=(
        _o("junto", "Ir junto (R$ 3.000 de mudança)", "Recomeço a dois.", _oc(0.7, "A mudança uniu vocês.", {"oneoff": [_out(3000, "Mudança do casal", "moradia")], "relationship_affinity": 6, "life": {"satisfaction": 3}}), _oc(0.3, "A adaptação foi dura e custou caro.", {"oneoff": [_out(3000, "Mudança do casal", "moradia")], "relationship_affinity": 2, "life": {"wellbeing": -4, "social": -4}}), cost=3000),
        _o("distancia", "Namoro à distância", "Depende muito da confiança.", _oc(0.5, "Vocês aguentaram a distância e ficaram mais próximos.", {"relationship_affinity": 3, "life": {"wellbeing": -2}}), _oc(0.5, "A distância esfriou a relação.", {"relationship_affinity": -10, "life": {"wellbeing": -5}})),
        _o("recusar", "Pedir que recuse a proposta", "Egoísta, mas pode dar certo.", _oc(0.4, "Ele(a) aceitou ficar, mas guardou mágoa.", {"relationship_affinity": -6, "life": {"satisfaction": -2}}), _oc(0.6, "Ele(a) ficou ressentido(a) com o pedido.", {"relationship_affinity": -14, "life": {"wellbeing": -5}})),
        _o("apoiar", "Apoiar e deixar a decisão com ele(a)", "Maduro e incerto.", _oc(1.0, "Você apoiou. A conversa aproximou os dois.", {"relationship_affinity": 4, "life": {"satisfaction": 2}}), default=True),
    )),
    EventDef("s_amigo_fianca", "Amigo preso pede ajuda", "Um amigo foi preso numa confusão e pede que você ajude a pagar a fiança de R$ 5.000.", "PERSONAL", "USER", False, 2, (1, 1), 0.4, lambda m, c: 1.0 if c.get("friends", 0) > 0 and c["salary"] > 0 else 0.0, options=(
        _o("pagar", "Pagar a fiança inteira (R$ 5.000)", "Ele deve a vida a você, ou não.", _oc(0.7, "Seu amigo foi solto e ficou muito grato.", {"oneoff": [_out(5000, "Fiança do amigo", "outros")], "relationship_affinity": 8}), _oc(0.3, "Ele sumiu depois de solto, sem agradecer.", {"oneoff": [_out(5000, "Fiança do amigo", "outros")], "life": {"wellbeing": -3}}), cost=5000),
        _o("parte", "Ajudar com uma parte (R$ 2.000)", "Divide o risco.", _oc(1.0, "Com a ajuda de outros, ele foi solto.", {"oneoff": [_out(2000, "Ajuda na fiança", "outros")], "relationship_affinity": 3}), cost=2000),
        _o("advogado", "Indicar um advogado (R$ 500)", "Ajuda sem arriscar muito.", _oc(1.0, "O advogado resolveu a situação.", {"oneoff": [_out(500, "Consulta com advogado", "outros")], "relationship_affinity": 4}), cost=500, default=False),
        _o("recusar", "Dizer que não pode ajudar", "Sem custo, com peso na consciência.", _oc(1.0, "Seu amigo ficou chateado.", {"relationship_affinity": -8, "life": {"wellbeing": -2}}), default=True),
    )),
    EventDef("s_golpe", "Ligação do \"banco\"", "Alguém liga dizendo ser do seu banco: há uma compra suspeita e é preciso \"confirmar seus dados\" agora.", "FINANCIAL", "USER", False, 2, (1, 1), 0.6, lambda m, c: _adult(m, c) * (1.0 if c["salary"] > 0 else 0.0), options=(
        _o("desligar", "Desligar e ligar para o número oficial do banco", "O jeito certo.", _oc(1.0, "Era golpe. Você nem caiu.", {"life": {"satisfaction": 1}}), default=True),
        _o("seguir", "Seguir as instruções da ligação", "Parece urgente.", _oc(0.8, "Era golpe: sumiram com R$ 4.000 da sua conta.", {"oneoff": [_out(4000, "Golpe telefônico", "outros")], "life": {"wellbeing": -6, "satisfaction": -4}}), _oc(0.2, "Era mesmo o banco, e nada foi perdido.", {})),
        _o("dados", "Perguntar os dados da conta para confirmar", "O golpista pode ter respostas.", _oc(0.5, "A pessoa se enrolou e você desligou.", {}), _oc(0.5, "Ele tinha os seus dados e te convenceu: perdeu R$ 2.500.", {"oneoff": [_out(2500, "Golpe telefônico", "outros")], "life": {"wellbeing": -4}})),
        _o("gravar", "Gravar a ligação e registrar queixa", "Dá trabalho, protege os outros.", _oc(1.0, "Você registrou o boletim de ocorrência e foi orientado(a) a bloquear o cartão.", {"life": {"satisfaction": 2}})),
    )),
)

# decisões mais vazias ficam bem mais raras (as situações acima passam a dominar o sorteio)
RARE = {"d_fim_de_semana": 0.15, "d_pet": 0.3, "d_turma": 0.3, "d_academia": 0.4, "d_dinheiro_sobrando": 0.4, "d_promocao_mercado": 0.4}
