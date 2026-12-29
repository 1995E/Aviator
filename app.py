import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dados import carregar
from modelos import MODELOS, NOMES, RTP, TEORICO, classe, correr

CORES = ["#C8364A", "#E39B2D", "#2F6FB2", "#178A72"]

st.set_page_config(page_title="Painel Aviator", page_icon="✈️", layout="wide")
st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=Barlow:wght@400;600&family=Barlow+Condensed:wght@600&display=swap');
html, body, [class*="st-"] p, h1, h2, h3 {font-family:'Barlow',sans-serif}
h1, .num {font-family:'Barlow Condensed',sans-serif}
.barra {display:flex;height:22px;border-radius:11px;overflow:hidden;margin:8px 0 18px}
.faixas {display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:18px}
.faixa {border-top:4px solid;padding-top:8px}
.num {font-size:3rem;line-height:1}
</style>""", unsafe_allow_html=True)

st.title("Painel Aviator")
st.caption("Cada ronda do Aviator é sorteada de forma independente. O histórico não revela o próximo "
           "valor, e apostar tem retorno médio negativo (cerca de −3%).")

demo = st.sidebar.toggle("Usar dados simulados")
janela = st.sidebar.slider("Rondas nos gráficos", 50, 2000, 300, 50)


@st.cache_data
def simular(n=800):
    u = np.random.default_rng(7).random(n)
    v = np.maximum(1.0, np.floor(RTP / (1 - u) * 100) / 100)
    return pd.DataFrame({"data_hora": "simulado", "valor": v, "sessao": 1})


@st.cache_data(max_entries=3)
def analisar(valores, sessoes):
    return correr(valores, sessoes)


def estilo(fig, titulo):
    fig.update_layout(title=titulo, height=320, margin=dict(l=10, r=10, t=45, b=10),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      legend=dict(orientation="h"))
    return fig


@st.fragment(run_every="2s")
def painel():
    df = simular() if demo else carregar()
    if df.empty:
        st.info("Ainda não há rondas. Inicie o leitor (python leitor.py) ou ligue os dados simulados.")
        return

    r = analisar(tuple(df.valor), tuple(df.sessao))
    p = r["prob"]
    ultimo = df.valor.iloc[-1]

    st.subheader("Probabilidades para a próxima ronda")
    barra = "".join(f'<div style="width:{x*100}%;background:{c}"></div>' for x, c in zip(p, CORES))
    faixas = "".join(
        f'<div class="faixa" style="border-color:{c}"><div class="num">{x:.1%}</div>{n}<br>'
        f'<small>teórico {t:.1%}</small></div>' for x, c, n, t in zip(p, CORES, NOMES, TEORICO))
    st.markdown(f'<div class="barra">{barra}</div><div class="faixas">{faixas}</div>',
                unsafe_allow_html=True)
    st.write("")

    if ultimo <= 1.0:
        st.error("Saiu 1,00x. Não aposte.")
    # Só há luz verde com vantagem demonstrada E valor esperado positivo.
    if r["vantagem"] and p[2] + p[3] > 1 / 1.5 + 0.02:
        st.success("Faixa de 1,5x ou mais favorável: pode aproveitar. Não há garantia.")
    elif r["vantagem"] and p[3] > 1 / 5 + 0.02:
        st.success("Faixa de 5x ou mais favorável: pode aproveitar. Risco muito alto.")
    elif p[0] > TEORICO[0] + 0.02:
        st.error(f"Não arriscar: risco de sair menos de 1,10x acima do normal ({p[0]:.1%}).")
    else:
        st.warning("Não apostar: não há vantagem que compense o risco.")
    st.caption("Um 1,00x não se consegue antecipar. Pelo modelo teórico, sai abaixo de 1,01x em "
               f"cerca de {1 - RTP / 1.01:.0%} das rondas.")

    st.markdown("**Últimas rondas** (a mais recente à esquerda)")
    st.markdown(" ".join(
        f'<span style="background:{CORES[classe(v)]};color:#fff;padding:3px 10px;'
        f'border-radius:12px;display:inline-block;margin:2px">{v:.2f}x</span>'
        for v in df.valor.iloc[::-1].head(20)), unsafe_allow_html=True)

    d = df.tail(janela)
    a, b, c, e = st.columns(4)
    a.metric("Rondas registadas", len(df))
    b.metric("Mediana", f"{d.valor.median():.2f}x")
    c.metric("Média", f"{d.valor.mean():.2f}x", help="Muito sensível a valores extremos.")
    seguidas = 0
    for v in df.valor.iloc[::-1]:
        if v >= 1.5:
            break
        seguidas += 1
    e.metric("Seguidas abaixo de 1,5x", seguidas)

    esq, dir_ = st.columns(2)
    cortes = [1, 1.1, 1.5, 2, 3, 5, 10, 20, 50, np.inf]
    rot = [f"{x}–{y}" for x, y in zip(cortes[:-2], cortes[1:-1])] + ["50+"]
    h = pd.cut(d.valor, cortes, right=False, labels=rot).value_counts(normalize=True, sort=False)
    surv = np.array([1.0] + [RTP / x for x in cortes[1:-1]] + [0.0])
    fig = go.Figure([go.Bar(x=rot, y=h.values, name="Observado", marker_color="#2F6FB2"),
                     go.Scatter(x=rot, y=-np.diff(surv), name="Teórico", mode="lines+markers",
                                line_color="#C8364A")])
    fig.update_yaxes(tickformat=".0%")
    esq.plotly_chart(estilo(fig, "Distribuição dos multiplicadores"))

    fig = go.Figure(go.Scatter(y=d.valor, mode="lines+markers", line_color="#2F6FB2"))
    fig.update_yaxes(type="log")
    dir_.plotly_chart(estilo(fig, "Evolução (escala logarítmica)"))

    esq, dir_ = st.columns(2)
    fig = go.Figure([go.Scatter(y=np.cumsum(np.where(d.valor >= alvo, alvo - 1, -1)),
                                name=f"Sair sempre em {alvo}x") for alvo in (1.5, 2, 5)])
    esq.plotly_chart(estilo(fig, "Saldo se apostasse 1 em todas as rondas"))

    dir_.markdown("**Os modelos acertam mais do que a teoria?**")
    if r["vantagem"]:
        dir_.write(f"Há um desvio estatístico (z = {r['z']:.2f}). Confirme com mais rondas; "
                   "pode ser acaso ou erro de leitura.")
    else:
        dir_.write(f"Não há prova disso ({r['n']} rondas avaliadas, z = {r['z']:.2f}; "
                   "exige-se z > 2,33 e pelo menos 500 rondas).")
    tab = pd.DataFrame(r["por_modelo"] * 100, columns=NOMES, index=MODELOS).round(1)
    tab["Peso %"] = (r["pesos"] * 100).round(1)
    dir_.dataframe(tab)

    st.download_button("Descarregar histórico (CSV)", df.to_csv(index=False), "historico_aviator.csv")


painel()
