"""Modelos online: preveem a ronda seguinte e só depois aprendem com ela."""
import numpy as np

NOMES = ["< 1,10x", "1,10x a 1,49x", "1,50x a 4,99x", "5x ou mais"]
LIMITES = [1.10, 1.50, 5.00]
RTP = 0.97  # retorno teórico publicado do Aviator
_s = [1.0] + [RTP / x for x in LIMITES] + [0.0]
TEORICO = -np.diff(_s)  # P(X >= x) = 0,97 / x
MODELOS = ["Teórico", "Frequência total", "Últimas 100", "Cadeia de Markov", "Regressão online"]


def classe(v):
    return int(np.searchsorted(LIMITES, v, side="right"))


def _softmax(z):
    e = np.exp(z - z.max())
    return e / e.sum()


def _caracteristicas(hist):
    ult = [np.log(min(v, 50)) - 0.7 for v in hist[-5:]][::-1]
    return np.array([1.0] + ult + [0.0] * (5 - len(ult)))


def correr(valores, sessoes):
    """Percorre o histórico por ordem. Devolve previsão, pesos e avaliação."""
    prior = 50 * TEORICO
    total = np.zeros(4)
    markov = np.zeros((4, 4))
    W = np.zeros((4, 6))
    perdas = np.zeros(len(MODELOS))
    classes, hist, ganho = [], [], []
    anterior, sessao = None, None

    def prever():
        rec = np.bincount(classes[-100:], minlength=4)
        linha = markov[anterior] if anterior is not None else np.zeros(4)
        x = _caracteristicas(hist)
        P = np.array([
            TEORICO,
            (total + prior) / (total.sum() + 50),
            (rec + prior) / (rec.sum() + 50),
            (linha + prior) / (linha.sum() + 50),
            _softmax(np.log(TEORICO) + W @ x),
        ])
        pesos = _softmax(-perdas)  # quem erra menos pesa mais
        return P, pesos, x

    for v, s in zip(valores, sessoes):
        if s != sessao:  # não ligar rondas separadas por uma falha de leitura
            hist, anterior, sessao = [], None, s
        c = classe(v)
        P, pesos, x = prever()
        prob = pesos @ P
        ganho.append(np.log(prob[c]) - np.log(TEORICO[c]))
        perdas -= np.log(P[:, c])
        total[c] += 1
        if anterior is not None:
            markov[anterior, c] += 1
        W += 0.01 * (np.outer(np.eye(4)[c] - P[4], x) - 0.01 * W)
        classes.append(c)
        hist.append(v)
        anterior = c

    P, pesos, _ = prever()
    n = len(ganho)
    z = 0.0
    if n > 1 and np.std(ganho) > 0:
        z = float(np.mean(ganho) / (np.std(ganho, ddof=1) / np.sqrt(n)))
    return {"prob": pesos @ P, "por_modelo": P, "pesos": pesos, "n": n, "z": z,
            "vantagem": n >= 500 and z > 2.33}
