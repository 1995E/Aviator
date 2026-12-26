import time
from datetime import datetime
import os
import pandas as pd
from playwright.sync_api import sync_playwright

ARQUIVO_EXCEL = "historico_aviator.xlsx"
URL_SITE = "https://bantubet.co.ao"


def salvar_no_excel(novo_valor: float):
    """Adiciona uma nova linha com data, hora e multiplicador ao ficheiro Excel."""
    agora = datetime.now()
    nova_linha = pd.DataFrame([{
        "Data": agora.strftime("%Y-%m-%d"),
        "Hora": agora.strftime("%H:%M:%S"),
        "Multiplicador": novo_valor,
    }])

    if os.path.exists(ARQUIVO_EXCEL):
        df_existente = pd.read_excel(ARQUIVO_EXCEL)
        df_final = pd.concat([df_existente, nova_linha], ignore_index=True)
    else:
        df_final = nova_linha

    # Nota: O ficheiro Excel não pode estar aberto no programa Excel enquanto o robô escreve
    df_final.to_excel(ARQUIVO_EXCEL, index=False)
    print(f"[{agora.strftime('%H:%M:%S')}] Novo resultado guardado: {novo_valor}x")


def detectar_novos_valores(anterior: list[float], atual: list[float]) -> list[float]:
    """
    Compara a barra de histórico anterior com a atual para encontrar apenas
    os novos multiplicadores, mantendo valores idênticos consecutivos.
    A barra do Aviator mostra o resultado mais recente à esquerda (índice 0).
    """
    if not anterior:
        # Na primeira leitura, guarda apenas o mais recente para iniciar o acompanhamento
        return [atual[0]] if atual else []

    if atual == anterior:
        return []

    # Procura o maior alinhamento (sobreposição) entre o fim da nova lista e a lista anterior
    max_k = min(len(atual), len(anterior))
    for k in range(max_k, 0, -1):
        if atual[k:] == anterior[: len(anterior) - k]:
            # Os 'k' primeiros elementos são novos (retorna do mais antigo para o mais novo)
            return list(reversed(atual[:k]))

    # Caso tenham ocorrido muitas rondas rápidas de uma vez, guarda o topo
    return [atual[0]]


def iniciar_robo():
    historico_anterior = []

    with sync_playwright() as p:
        # Abre o navegador visível para permitir o login manual e contornar bloqueios
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        page = context.new_page()

        print(f"A abrir {URL_SITE}...")
        page.goto(URL_SITE)

        print("\n" + "=" * 60)
        print("AÇÃO NECESSÁRIA NO NAVEGADOR:")
        print("1. Faça login na sua conta Bantubet.")
        print("2. Abra o jogo Aviator até aparecer a barra de resultados.")
        print("=" * 60 + "\n")

        while True:
            try:
                # O jogo Aviator corre dentro de um iframe (geralmente spribegaming ou launch)
                frame_jogo = None
                for frame in page.frames:
                    if "spribe" in frame.url or "aviator" in frame.url.lower():
                        # Verifica se a barra de histórico existe dentro deste frame
                        if frame.locator(".payouts-wrapper .payout").count() > 0:
                            frame_jogo = frame
                            break

                if frame_jogo:
                    # Lê todos os textos da barra destacada a vermelho (ex: ['3.53x', '4.01x', ...])
                    textos = frame_jogo.locator(".payouts-wrapper .payout").all_inner_texts()

                    # Limpa o 'x' e converte para número decimal
                    valores_atuais = []
                    for t in textos:
                        limpo = t.strip().lower().replace("x", "").replace(",", ".")
                        if limpo:
                            valores_atuais.append(float(limpo))

                    if valores_atuais:
                        novos = detectar_novos_valores(historico_anterior, valores_atuais)
                        for valor in novos:
                            salvar_no_excel(valor)
                        historico_anterior = valores_atuais

                # Verifica a cada 2 segundos
                time.sleep(2)

            except PermissionError:
                print("⚠️ AVISO: Feche o ficheiro 'historico_aviator.xlsx' no Excel para o robô poder gravar!")
                time.sleep(3)
            except Exception as e:
                print(f"A aguardar carregamento do jogo... ({e})")
                time.sleep(3)


if __name__ == "__main__":
    iniciar_robo()
