def _trapezio(x, a, b, c, d):
    if x <= a or x >= d:
        return 0.0
    if a < x < b:
        return (x - a) / (b - a)
    if b <= x <= c:
        return 1.0
    if c < x < d:
        return (d - x) / (d - c)
    return 0.0


def solo_seco(x):
    return _trapezio(x, -1, 0, 30, 50)


def solo_moderado(x):
    return _trapezio(x, 30, 50, 60, 80)


def solo_umido(x):
    return _trapezio(x, 60, 80, 100, 101)


def temp_baixa(x):
    return _trapezio(x, -10, 0, 18, 24)


def temp_media(x):
    return _trapezio(x, 18, 24, 28, 32)


def temp_alta(x):
    return _trapezio(x, 28, 32, 50, 60)


PONTOS_SAIDA = {
    "nao_irrigar": 10,
    "parcial": 50,
    "intensa": 90,
}

REGRAS = [
    ("seco", "alta", "intensa"),
    ("seco", "media", "intensa"),
    ("seco", "baixa", "parcial"),
    ("moderado", "alta", "parcial"),
    ("moderado", "media", "nao_irrigar"),
    ("moderado", "baixa", "nao_irrigar"),
    ("umido", "alta", "nao_irrigar"),
    ("umido", "media", "nao_irrigar"),
    ("umido", "baixa", "nao_irrigar"),
]

LIMIAR_IRRIGAR = 45


def calcular_decisao_fuzzy(solo, temperatura):

    solo = max(0.0, min(100.0, float(solo)))
    temperatura = max(-10.0, min(60.0, float(temperatura)))

    graus_solo = {
        "seco": solo_seco(solo),
        "moderado": solo_moderado(solo),
        "umido": solo_umido(solo),
    }

    graus_temp = {
        "baixa": temp_baixa(temperatura),
        "media": temp_media(temperatura),
        "alta": temp_alta(temperatura),
    }

    ativacao_saida = {"nao_irrigar": 0.0, "parcial": 0.0, "intensa": 0.0}

    for rotulo_solo, rotulo_temp, saida in REGRAS:
        forca = min(graus_solo[rotulo_solo], graus_temp[rotulo_temp])
        if forca > ativacao_saida[saida]:
            ativacao_saida[saida] = forca

    numerador = sum(ativacao_saida[r] * PONTOS_SAIDA[r] for r in ativacao_saida)
    denominador = sum(ativacao_saida.values())

    if denominador == 0:
        score = 0.0
    else:
        score = numerador / denominador

    if score < 25:
        decisao = "Não irrigar"
    elif score < 60:
        decisao = "Irrigação parcial"
    else:
        decisao = "Irrigação intensa"

    return {
        "solo": solo,
        "temperatura": temperatura,
        "pertinencias_solo": graus_solo,
        "pertinencias_temperatura": graus_temp,
        "ativacao_saida": ativacao_saida,
        "score": round(score, 1),
        "decisao": decisao,
        "liga_bomba": score >= LIMIAR_IRRIGAR,
    }
