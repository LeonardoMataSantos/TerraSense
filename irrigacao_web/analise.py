import argparse
import csv
import hashlib
import math
import os
import sqlite3
import statistics as st
from collections import defaultdict
from datetime import datetime

LIMIAR_SECO = 50
ENCHIMENTO_S = 0.0
LIMIAR_ENCHARCADO = 80


def _num(v, tipo=float):
    if v is None or v == "":
        return None
    try:
        return tipo(float(v))
    except ValueError:
        return None


def carregar(args):
    if args.db:
        conn = sqlite3.connect(args.db)
        conn.row_factory = sqlite3.Row
        linhas = [dict(r) for r in conn.execute("SELECT * FROM leituras ORDER BY id")]
        conn.close()
        origem = args.db
    else:
        with open(args.csv, newline="", encoding="utf-8") as f:
            linhas = list(csv.DictReader(f))
        origem = args.csv

    dados = []
    for r in linhas:
        solo = _num(r.get("solo"), int)
        bomba = (r.get("bomba") or "")
        d = {
            "id": _num(r.get("id"), int),
            "data_hora": datetime.fromisoformat(r["data"]),
            "temperatura": _num(r.get("temperatura")),
            "solo": solo if solo is not None and solo >= 0 else None,
            "bomba_on": bomba.startswith("Ligada"),
            "modo": r.get("modo") or "",
            "tempo_irrigando_s": _num(r.get("tempo_irrigando")) or 0.0,
            "acionamentos": _num(r.get("acionamentos"), int),
        }
        dia = d["data_hora"].date().isoformat()
        if args.inicio and dia < args.inicio:
            continue
        if args.fim and dia > args.fim:
            continue
        dados.append(d)

    with open(origem, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()

    return dados, origem, sha


def grupo_modo(modo):
    if modo.startswith("fuzzy"):
        return "fuzzy"
    if modo.startswith("manual"):
        return "manual/cronometrado"
    return modo or "sem_modo"


def classe(solo):
    if solo is None:
        return "sensor_fora"
    if solo < LIMIAR_SECO:
        return "seco"
    if solo <= LIMIAR_ENCHARCADO:
        return "umido"
    return "encharcado"


def media_dp(valores):
    valores = [v for v in valores if v is not None]
    if not valores:
        return None, None, 0
    if len(valores) == 1:
        return valores[0], 0.0, 1
    return st.mean(valores), st.stdev(valores), len(valores)


def deltas_acumulados(registros):
    anterior = None
    for r in registros:
        if anterior is None:
            r["d_tempo"], r["d_acion"] = 0.0, 0
        else:
            t, ta = r["tempo_irrigando_s"], anterior["tempo_irrigando_s"]
            r["d_tempo"] = t if t < ta else t - ta

            a, aa = r["acionamentos"], anterior["acionamentos"]
            if a is not None and aa is not None:
                r["d_acion"] = a if a < aa else a - aa
            else:
                r["d_acion"] = 1 if r["bomba_on"] and not anterior["bomba_on"] else 0
        anterior = r


def intervalo_medio(registros):
    gaps = [(b["data_hora"] - a["data_hora"]).total_seconds()
            for a, b in zip(registros, registros[1:])]
    gaps = [g for g in gaps if g < 600]
    return (st.mean(gaps), st.median(gaps)) if gaps else (None, None)


def _metricas_periodo(rs, vazao):
    validos = [r for r in rs if r["solo"] is not None]
    m, dp, n = media_dp([r["solo"] for r in validos])
    tm, _, _ = media_dp([r["temperatura"] for r in rs])
    im, imed = intervalo_medio(rs)
    horas = (len(rs) * im / 3600) if im else 0
    dias = horas / 24 if horas else None
    cont = defaultdict(int)
    for r in validos:
        cont[classe(r["solo"])] += 1
    acion = sum(r["d_acion"] for r in rs)
    tempo = sum(r["d_tempo"] for r in rs)
    linha = {
        "leituras": len(rs),
        "leituras_validas": n,
        "intervalo_medio_s": _r(im, 1),
        "intervalo_mediano_s": _r(imed, 1),
        "horas_monitoradas": _r(horas, 1),
        "umidade_inicial": validos[0]["solo"] if validos else "",
        "umidade_final": validos[-1]["solo"] if validos else "",
        "umidade_media": _r(m, 1),
        "umidade_dp": _r(dp, 1),
        "umidade_min": min((r["solo"] for r in validos), default=""),
        "umidade_max": max((r["solo"] for r in validos), default=""),
        "pct_seco": _pct(cont["seco"], n),
        "pct_umido": _pct(cont["umido"], n),
        "pct_encharcado": _pct(cont["encharcado"], n),
        "temperatura_media": _r(tm, 1),
        "acionamentos": acion,
        "acionamentos_por_dia": _r(acion / dias, 2) if dias else "",
        "tempo_bomba_s": _r(tempo, 1),
        "tempo_bomba_s_por_dia": _r(tempo / dias, 1) if dias else "",
    }
    if vazao:
        tempo_util = max(0.0, tempo - acion * ENCHIMENTO_S)
        litros = tempo_util / 60 * vazao
        linha["volume_L"] = _r(litros, 3)
        linha["volume_L_por_dia"] = _r(litros / dias, 3) if dias else ""
    return linha


def resumo_diario(regs, vazao):
    por_dia = defaultdict(list)
    for r in regs:
        por_dia[r["data_hora"].date()].append(r)
    linhas = []
    for dia, rs in sorted(por_dia.items()):
        linha = {
            "data": dia.isoformat(),
            "inicio": rs[0]["data_hora"].strftime("%H:%M"),
            "fim": rs[-1]["data_hora"].strftime("%H:%M"),
            "modos": ",".join(sorted({grupo_modo(r["modo"]) for r in rs})),
        }
        linha.update(_metricas_periodo(rs, vazao))
        linhas.append(linha)
    return linhas


def blocos(regs, lacuna_max_s=600):
    atual, saida = [], []
    for r in regs:
        if atual:
            mudou = grupo_modo(r["modo"]) != grupo_modo(atual[-1]["modo"])
            lacuna = (r["data_hora"] - atual[-1]["data_hora"]).total_seconds() > lacuna_max_s
            if mudou or lacuna:
                saida.append(atual)
                atual = []
        atual.append(r)
    if atual:
        saida.append(atual)
    return saida


def resumo_por_bloco(regs, vazao, duracao_min_h=1.0):
    linhas = []
    for i, rs in enumerate(blocos(regs), start=1):
        dur_h = (rs[-1]["data_hora"] - rs[0]["data_hora"]).total_seconds() / 3600
        linha = {
            "bloco": i,
            "modo": grupo_modo(rs[0]["modo"]),
            "inicio": rs[0]["data_hora"].strftime("%d/%m %H:%M"),
            "fim": rs[-1]["data_hora"].strftime("%d/%m %H:%M"),
            "duracao_h": _r(dur_h, 1),
            "considerado": "sim" if dur_h >= duracao_min_h else "nao (curto demais)",
        }
        linha.update(_metricas_periodo(rs, vazao))
        linhas.append(linha)
    return linhas


def resumo_por_modo(regs, vazao, duracao_min_h=1.0):
    por_modo = defaultdict(list)
    n_blocos = defaultdict(int)
    for rs in blocos(regs):
        dur_h = (rs[-1]["data_hora"] - rs[0]["data_hora"]).total_seconds() / 3600
        if dur_h < duracao_min_h:
            continue
        modo = grupo_modo(rs[0]["modo"])
        por_modo[modo].extend(rs)
        n_blocos[modo] += 1
    linhas = []
    for modo, rs in sorted(por_modo.items()):
        linha = {"modo": modo, "blocos": n_blocos[modo]}
        m = _metricas_periodo(rs, vazao)
        for k in ("umidade_inicial", "umidade_final", "umidade_min", "umidade_max"):
            m.pop(k)
        linha.update(m)
        linhas.append(linha)
    return linhas


def concordancia_fuzzy(registros):
    from fuzzy_logic import calcular_decisao_fuzzy

    vp = vn = fp = fn = 0
    for r in registros:
        if r["solo"] is None or r["temperatura"] is None:
            continue
        limiar = r["solo"] < LIMIAR_SECO
        fz = calcular_decisao_fuzzy(r["solo"], r["temperatura"])["liga_bomba"]
        if limiar and fz:
            vp += 1
        elif not limiar and not fz:
            vn += 1
        elif not limiar and fz:
            fp += 1
        else:
            fn += 1
    n = vp + vn + fp + fn
    if n == 0:
        return None
    po = (vp + vn) / n
    pe = ((vp + fn) * (vp + fp) + (fp + vn) * (fn + vn)) / (n * n)
    kappa = (po - pe) / (1 - pe) if pe < 1 else 1.0
    return {
        "n_leituras": n,
        "ambos_irrigar": vp,
        "ambos_nao_irrigar": vn,
        "so_fuzzy_irriga": fp,
        "so_limiar_irriga": fn,
        "concordancia_pct": _r(po * 100, 1),
        "kappa_cohen": _r(kappa, 3),
    }


def calibracao(arquivo, adc_seco, adc_molhado):
    pontos = []
    with open(arquivo, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            x, y = _num(r.get("adc")), _num(r.get("umidade_grav"))
            if x is not None and y is not None:
                pontos.append((x, y))
    n = len(pontos)
    if n < 3:
        raise SystemExit("A calibracao precisa de pelo menos 3 pontos (recomendado: 15 ou mais).")

    xs, ys = [p[0] for p in pontos], [p[1] for p in pontos]
    mx, my = st.mean(xs), st.mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in pontos)
    b = sxy / sxx
    a = my - b * mx

    def metricas(pred):
        erros = [p - y for p, y in zip(pred, ys)]
        sse = sum(e * e for e in erros)
        sst = sum((y - my) ** 2 for y in ys)
        return {
            "R2": _r(1 - sse / sst, 4) if sst else "",
            "MAE": _r(st.mean(abs(e) for e in erros), 2),
            "RMSE": _r(math.sqrt(sse / n), 2),
        }

    reg = metricas([a + b * x for x in xs])

    def mapa_firmware(x):
        v = (x - adc_seco) * 100 / (adc_molhado - adc_seco)
        return max(0, min(100, v))

    fw = metricas([mapa_firmware(x) for x in xs])

    return {
        "n_pontos": n,
        "intercepto_a": _r(a, 4),
        "inclinacao_b": _r(b, 6),
        "equacao": f"umidade_grav = {a:.4f} + ({b:.6f}) * adc",
        "R2_regressao": reg["R2"],
        "MAE_regressao_pp": reg["MAE"],
        "RMSE_regressao_pp": reg["RMSE"],
        "R2_mapa_firmware": fw["R2"],
        "MAE_mapa_firmware_pp": fw["MAE"],
        "RMSE_mapa_firmware_pp": fw["RMSE"],
    }, pontos, (a, b)


def _r(v, casas):
    return "" if v is None else round(v, casas)


def _pct(parte, total):
    return round(parte * 100 / total, 1) if total else ""


def salvar_csv(caminho, linhas):
    if not linhas:
        return
    with open(caminho, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(linhas[0].keys()))
        w.writeheader()
        w.writerows(linhas)


def tabela_md(linhas):
    if not linhas:
        return "_sem dados_\n"
    cab = list(linhas[0].keys())
    out = "| " + " | ".join(cab) + " |\n|" + "---|" * len(cab) + "\n"
    for l in linhas:
        out += "| " + " | ".join(str(l[c]) for c in cab) + " |\n"
    return out


def graficos(regs, saida, pontos_cal, coef):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return []

    gerados = []
    validos = [r for r in regs if r["solo"] is not None]
    if validos:
        fig, ax = plt.subplots(figsize=(11, 4))
        cores = {"automatico": "#7FB069", "fuzzy": "#7C5CBF", "manual/cronometrado": "#4A7FA7"}
        for rs in blocos(regs):
            modo = grupo_modo(rs[0]["modo"])
            ax.axvspan(rs[0]["data_hora"], rs[-1]["data_hora"],
                       color=cores.get(modo, "#DDDDDD"), alpha=0.12, linewidth=0)
            ax.text(rs[0]["data_hora"], 97, modo, fontsize=7, va="top")
        ax.plot([r["data_hora"] for r in validos], [r["solo"] for r in validos],
                linewidth=0.8, color="black", label="Umidade do solo (%)")
        on = [r for r in regs if r["d_acion"] > 0]
        ax.scatter([r["data_hora"] for r in on], [LIMIAR_SECO] * len(on),
                   marker="v", s=30, color="tab:red", label="Acionamento da bomba", zorder=3)
        ax.axhline(LIMIAR_SECO, linestyle="--", linewidth=0.8, color="gray")
        ax.axhline(LIMIAR_ENCHARCADO, linestyle=":", linewidth=0.8, color="gray")
        ax.set_ylim(0, 100)
        ax.set_ylabel("Umidade (%)")
        ax.set_title("Umidade do solo ao longo do ensaio (faixas = modo de operação)")
        ax.legend(loc="lower right")
        fig.autofmt_xdate()
        fig.tight_layout()
        nome = os.path.join(saida, "umidade_ensaio.png")
        fig.savefig(nome, dpi=150)
        plt.close(fig)
        gerados.append(nome)

    if pontos_cal:
        a, b = coef
        xs = [p[0] for p in pontos_cal]
        fig, ax = plt.subplots(figsize=(6, 4))
        ax.scatter(xs, [p[1] for p in pontos_cal], label="Medições")
        lx = [min(xs), max(xs)]
        ax.plot(lx, [a + b * x for x in lx], color="tab:red", label="Regressão linear")
        ax.set_xlabel("Leitura do ADC")
        ax.set_ylabel("Umidade gravimétrica (%)")
        ax.set_title("Calibração do sensor capacitivo")
        ax.legend()
        fig.tight_layout()
        nome = os.path.join(saida, "calibracao.png")
        fig.savefig(nome, dpi=150)
        plt.close(fig)
        gerados.append(nome)

    return gerados


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    fonte = ap.add_mutually_exclusive_group(required=True)
    fonte.add_argument("--db")
    fonte.add_argument("--csv")
    ap.add_argument("--saida", default="resultados")
    ap.add_argument("--vazao", type=float, default=0.0)
    ap.add_argument("--enchimento", type=float, default=0.0,
                    help="tempo (s) que a agua leva para encher a mangueira; descontado de cada acionamento")
    ap.add_argument("--calibracao")
    ap.add_argument("--adc-seco", type=int, default=4095)
    ap.add_argument("--adc-molhado", type=int, default=1500)
    ap.add_argument("--bloco-min-h", type=float, default=1.0,
                    help="duracao minima (h) para um bloco entrar no resumo por modo")
    ap.add_argument("--inicio")
    ap.add_argument("--fim")
    args = ap.parse_args()

    global ENCHIMENTO_S
    ENCHIMENTO_S = args.enchimento

    os.makedirs(args.saida, exist_ok=True)

    dados, origem, sha = carregar(args)
    if not dados:
        raise SystemExit("Nenhuma medicao encontrada com esses filtros.")

    regs = sorted(dados, key=lambda r: (r["data_hora"], r["id"] or 0))
    deltas_acumulados(regs)

    diario = resumo_diario(regs, args.vazao)
    por_bloco = resumo_por_bloco(regs, args.vazao, args.bloco_min_h)
    modos = resumo_por_modo(regs, args.vazao, args.bloco_min_h)
    c = concordancia_fuzzy(regs)
    conc = [c] if c else []

    salvar_csv(os.path.join(args.saida, "resumo_diario.csv"), diario)
    salvar_csv(os.path.join(args.saida, "resumo_por_bloco.csv"), por_bloco)
    salvar_csv(os.path.join(args.saida, "resumo_por_modo.csv"), modos)
    salvar_csv(os.path.join(args.saida, "concordancia_fuzzy_limiar.csv"), conc)

    cal, pontos, coef = (None, None, None)
    if args.calibracao:
        cal, pontos, coef = calibracao(args.calibracao, args.adc_seco, args.adc_molhado)
        salvar_csv(os.path.join(args.saida, "calibracao_resultado.csv"), [cal])

    pngs = graficos(regs, args.saida, pontos, coef)

    inicio = min(r["data_hora"] for r in dados)
    fim = max(r["data_hora"] for r in dados)

    md = []
    md.append("# Relatório de resultados - TerraSense\n")
    md.append(f"Gerado em {datetime.now():%d/%m/%Y %H:%M} por analise.py.\n")
    md.append("## Origem dos dados\n")
    md.append(f"- Arquivo: `{origem}`\n- SHA-256: `{sha}`\n"
              f"- Período: {inicio:%d/%m/%Y %H:%M} a {fim:%d/%m/%Y %H:%M}\n"
              f"- Total de medições: {len(dados)}\n"
              f"- Vazão usada no cálculo de volume: "
              f"{str(args.vazao) + ' L/min (medida)' if args.vazao else 'não informada'}\n"
              f"- Tempo de enchimento da mangueira descontado por acionamento: {args.enchimento} s\n")
    md.append("\n## Resumo diário\n")
    md.append(tabela_md(diario))
    md.append("\n## Resumo por bloco\n")
    md.append(tabela_md(por_bloco))
    md.append(f"\nBlocos com menos de {args.bloco_min_h} h (ex.: testes manuais rápidos) não entram no resumo por modo.\n")
    md.append("\n## Resumo por modo de operação\n")
    md.append(tabela_md(modos))
    md.append("\nTempo de bomba e acionamentos = contadores do ESP32 (reinícios tratados). "
              "Volume = (tempo de bomba − acionamentos × enchimento da mangueira) × vazão medida.\n")
    md.append("\n## Concordância entre limiar fixo e lógica fuzzy\n")
    md.append("Mede quanto as duas políticas concordam nas mesmas leituras; "
              "**não é acurácia**.\n\n")
    md.append(tabela_md(conc))
    if cal:
        md.append("\n## Calibração gravimétrica do sensor\n")
        md.append(tabela_md([cal]))
        md.append("\nMAE e RMSE em pontos percentuais de umidade gravimétrica. "
                  "\"mapa_firmware\" avalia a conversão linear fixa usada no ESP32.\n")
    if pngs:
        md.append("\n## Gráficos gerados\n")
        md.extend(f"- `{os.path.basename(p)}`\n" for p in pngs)

    with open(os.path.join(args.saida, "relatorio.md"), "w", encoding="utf-8") as f:
        f.write("".join(md))

    print("".join(md))


if __name__ == "__main__":
    main()
