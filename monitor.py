import json
import os
import re
from playwright.sync_api import sync_playwright
import requests

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")

# Construimos las URLs por partes para que nunca se corten al copiar
DOMINIO_PA = "www." + "playerauctions" + ".com"
BASE_URL = "https://" + DOMINIO_PA + "/wow-forever-account/"
PAGINAS_A_REVISAR = 3
ARCHIVO_DB = "wow_forever_ofertas.json"

def enviar_telegram(mensaje):
    if not TELEGRAM_TOKEN or not CHAT_ID:
        print("Faltan credenciales de Telegram.")
        return
    dominio_tg = "api." + "telegram" + ".org"
    url = f"https://{dominio_tg}/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {"chat_id": CHAT_ID, "text": mensaje, "parse_mode": "HTML"}
    try:
        requests.post(url, data=payload, timeout=10)
    except Exception as e:
        print(f"Error enviando a Telegram: {e}")

def escanear_paginas():
    ofertas_encontradas = {}
    apis_detectadas = []

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
            viewport={"width": 1920, "height": 1080},
            locale="en-US",
        )
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )
        page = context.new_page()

        # Escuchamos las respuestas JSON que recibe la página en segundo plano
        def capturar_respuesta(response):
            try:
                if "json" in response.headers.get("content-type", ""):
                    apis_detectadas.append(response.url)
                    texto = response.text()
                    # Buscamos patrones de IDs de oferta (8 a 11 dígitos) y precios en el JSON
                    if "offerId" in texto or "OfferId" in texto or "unitPrice" in texto:
                        data = response.json()
                        texto_str = json.dumps(data)
                        ids = re.findall(r'"(?:offerId|OfferId|id)"\s*:\s*(\d{7,12})', texto_str)
                        for oid in ids:
                            if oid not in ofertas_encontradas:
                                ofertas_encontradas[oid] = {
                                    "titulo": f"Cuenta WoW Forever #{oid}",
                                    "precio": "Ver en web",
                                    "url": f"https://{DOMINIO_PA}/wow-forever-account/{oid}o/"
                                }
            except Exception:
                pass

        page.on("response", capturar_respuesta)

        for pagina in range(1, PAGINAS_A_REVISAR + 1):
            url = f"{BASE_URL}?PageIndex={pagina}" if pagina > 1 else BASE_URL
            print(f"Escaneando página {pagina}...")

            try:
                page.goto(url, wait_until="networkidle", timeout=60000)
                page.mouse.wheel(0, 2500)
                page.wait_for_timeout(5000)

                # También revisamos si en el HTML renderizado aparecen elementos con atributos data-* o precios
                html = page.content()
                matches = re.findall(r'/(\d{7,12})o/', html)
                for oid in matches:
                    if oid not in ofertas_encontradas:
                        ofertas_encontradas[oid] = {
                            "titulo": f"Cuenta WoW Forever #{oid}",
                            "precio": "Ver en web",
                            "url": f"https://{DOMINIO_PA}/wow-forever-account/{oid}o/"
                        }

            except Exception as e:
                print(f"Error en página {pagina}: {e}")

        if not ofertas_encontradas:
            print("APIs JSON detectadas:", apis_detectadas[:10])
            # Imprimimos cualquier texto que contenga el símbolo $ en la página
            precios = re.findall(r'.{0,30}\$\s*\d+(?:\.\d{2})?.{0,30}', page.locator("body").inner_text())
            print("Muestra de textos con precio ($):", precios[:5])

        browser.close()
    return ofertas_encontradas

def monitorear():
    if os.path.exists(ARCHIVO_DB):
        with open(ARCHIVO_DB, "r", encoding="utf-8") as f:
            ofertas_anteriores = json.load(f)
    else:
        ofertas_anteriores = {}

    ofertas_actuales = escanear_paginas()

    if len(ofertas_actuales) < 5:
        print(f"Advertencia: Solo se detectaron {len(ofertas_actuales)} ofertas. Abortando.")
        return

    print(f"Total ofertas activas detectadas: {len(ofertas_actuales)}")

    if ofertas_anteriores:
        for oid, datos in ofertas_anteriores.items():
            if oid not in ofertas_actuales:
                mensaje = (
                    f"⚔️ <b>Cuenta de WoW Forever Vendida / Retirada</b>\n\n"
                    f"📜 <b>Cuenta:</b> {datos['titulo']}\n"
                    f"🆔 <b>ID:</b> <code>{oid}</code>\n"
                    f"🔗 <a href='{datos['url']}'>Ver enlace original</a>"
                )
                enviar_telegram(mensaje)
                print(f"¡Alerta enviada! ID: {oid}")

    with open(ARCHIVO_DB, "w", encoding="utf-8") as f:
        json.dump(ofertas_actuales, f, ensure_ascii=False, indent=4)

if __name__ == "__main__":
    monitorear()


