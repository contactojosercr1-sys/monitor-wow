import json
import os
import re
from playwright.sync_api import sync_playwright
import requests

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")

BASE_URL = f"https://www.playerauctions.com/wow-forever-account/"
PAGINAS_A_REVISAR = 3
ARCHIVO_DB = "wow_forever_ofertas.json"


def enviar_telegram(mensaje):
    if not TELEGRAM_TOKEN or not CHAT_ID:
        print("Faltan credenciales de Telegram.")
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {"chat_id": CHAT_ID, "text": mensaje, "parse_mode": "HTML"}
    try:
        requests.post(url, data=payload, timeout=10)
    except Exception as e:
        print(f"Error enviando a Telegram: {e}")


def escanear_paginas():
    ofertas_encontradas = {}

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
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

        for pagina in range(1, PAGINAS_A_REVISAR + 1):
            url = f"{BASE_URL}?PageIndex={pagina}" if pagina > 1 else BASE_URL
            print(f"Escaneando página {pagina}...")

            try:
                page.goto(url, wait_until="networkidle", timeout=60000)
                # Esperamos específicamente a que aparezca algún precio ($) o tarjeta de oferta
                try:
                    page.wait_for_selector("text=/\\$\\s*\\d+/", timeout=15000)
                except Exception:
                    pass

                page.mouse.wheel(0, 2000)
                page.wait_for_timeout(3000)

                # Buscamos en todo el HTML de la página cualquier enlace con formato de oferta
                html_completo = page.content()
                # Capturamos rutas de ofertas tipo /wow-forever-account/123456789o/titulo-de-cuenta/
                rutas = re.findall(
                    r'href="(/wow-forever-account/(\d{7,12})o/[^"]+)"',
                    html_completo,
                )

                for ruta, oid in rutas:
                    if oid not in ofertas_encontradas:
                        # Extraemos el título limpio desde la propia URL de la oferta
                        partes = ruta.strip("/").split("/")
                        titulo_slug = (
                            partes[-1].replace("-", " ").title()
                            if len(partes) > 2
                            else f"Cuenta WoW Forever #{oid}"
                        )

                        # Intentamos localizar el precio cercano a ese ID en la página
                        precio = "Ver enlace"
                        try:
                            el = page.locator(f"a[href*='{oid}o']").first
                            if el.count() > 0:
                                bloque = el.locator(
                                    "xpath=ancestor::div[3]"
                                ).inner_text()
                                p_match = re.search(
                                    r"\$\s*(\d+(?:,\d{3})*(?:\.\d{2})?)",
                                    bloque,
                                )
                                if p_match:
                                    precio = f"${p_match.group(1)}"
                        except Exception:
                            pass

                        ofertas_encontradas[oid] = {
                            "titulo": titulo_slug,
                            "precio": precio,
                            "url": "".join(
                                [
                                    "https://",
                                    "www.playerauctions",
                                    f".com{ruta}",
                                ]
                            ),
                        }

                if pagina == 1 and not ofertas_encontradas:
                    texto_visible = page.locator("body").inner_text()[:400]
                    print(
                        "Texto visible en pág 1:",
                        texto_visible.replace("\n", " "),
                    )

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

    if len(ofertas_actuales) < 5:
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
                    f"📜 <b>Cuenta:</b> {datos['titulo']}\n"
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
