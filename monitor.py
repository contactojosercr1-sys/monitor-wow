import json
import os
import re
from playwright.sync_api import sync_playwright
import requests

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")

BASE_URL = "https://www.playerauctions.com/wow-forever-account/"
PAGINAS_A_REVISAR = 3
ARCHIVO_DB = "wow_forever_ofertas.json"


def enviar_telegram(mensaje):
    if not TELEGRAM_TOKEN or not CHAT_ID:
        print("Faltan credenciales de Telegram.")
        return
    url = f"api.telegram.org8932271966:AAErAXv0Sah-Go0fXArrA-k-g6c_e1j6Jc8/sendMessage"
    payload = {"chat_id": CHAT_ID, "text": mensaje, "parse_mode": "HTML"}
    try:
        requests.post(url, data=payload, timeout=10)
    except Exception as e:
        print(f"Error enviando a Telegram: {e}")


def escanear_paginas():
    ofertas_encontradas = {}

    with sync_playwright() as p:
        # Ocultamos la bandera de automatización para evitar el bloqueo de Cloudflare
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            viewport={"width": 1366, "height": 768},
            locale="en-US",
        )
        # Eliminamos la propiedad navigator.webdriver que delata a los bots
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )
        page = context.new_page()

        for pagina in range(1, PAGINAS_A_REVISAR + 1):
            url = f"{BASE_URL}?PageIndex={pagina}" if pagina > 1 else BASE_URL
            print(f"Escaneando página {pagina}...")

            try:
                page.goto(url, wait_until="networkidle", timeout=45000)
                page.wait_for_timeout(5000)

                if pagina == 1:
                    print(f"Título cargado: {page.title()}")

                # Buscamos cualquier enlace que contenga un ID de oferta (ej. /305501482o/)
                enlaces = page.locator("a[href*='o/']").all()

                for enlace in enlaces:
                    href = enlace.get_attribute("href") or ""
                    match = re.search(r"/(\d{7,11})o/", href)
                    if match:
                        oid = match.group(1)
                        titulo = enlace.inner_text().strip()

                        if (
                            oid not in ofertas_encontradas
                            and len(titulo) > 8
                            and "BUY NOW" not in titulo.upper()
                        ):
                            contenedor = enlace.locator("xpath=ancestor::div[3]")
                            texto_bloque = (
                                contenedor.inner_text()
                                if contenedor.count() > 0
                                else ""
                            )

                            precio_match = re.search(
                                r"\$\s*(\d+(?:\.\d{2})?)", texto_bloque
                            )
                            precio = (
                                f"${precio_match.group(1)}"
                                if precio_match
                                else "Precio no detectado"
                            )

                            ofertas_encontradas[oid] = {
                                "titulo": titulo.replace("\n", " "),
                                "precio": precio,
                                "url": (
                                    f"https://www.playerauctions.com{href}"
                                    if href.startswith("/")
                                    else href
                                ),
                            }
            except Exception as e:
                print(f"Error en página {pagina}: {e}")

        browser.close()
    return ofertas_encontradas


def monitorear():
    if os.path.exists(ARCHIVO_DB):
        with open(ARCHIVO_DB, "r", encoding="utf-8") as f:
            ofertas_anteriores = json.load(f)
    else:
        ofertas_anteriores = {}

    ofertas_actuales = escanear_paginas()

    if len(ofertas_actuales) < 10:
        print(
            f"Advertencia: Solo se detectaron {len(ofertas_actuales)} ofertas. Abortando."
        )
        return

    print(f"Total ofertas activas detectadas: {len(ofertas_actuales)}")

    if ofertas_anteriores:
        for oid, datos in ofertas_anteriores.items():
            if oid not in ofertas_actuales:
                mensaje = (
                    f"⚔️ <b>Cuenta de WoW Forever Vendida / Retirada</b>\n\n"
                    f"📜 <b>Título:</b> {datos['titulo']}\n"
                    f"💰 <b>Precio:</b> {datos['precio']}\n"
                    f"🆔 <b>ID:</b> <code>{oid}</code>\n"
                    f"🔗 <a href='{datos['url']}'>Ver enlace original</a>"
                )
                enviar_telegram(mensaje)
                print(f"¡Alerta enviada! ID: {oid}")

    with open(ARCHIVO_DB, "w", encoding="utf-8") as f:
        json.dump(ofertas_actuales, f, ensure_ascii=False, indent=4)


if __name__ == "__main__":
    monitorear()
