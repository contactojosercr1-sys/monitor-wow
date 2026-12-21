from datetime import datetime, timezone
import json
import os
import re
from playwright.sync_api import sync_playwright
import requests

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")

# URLs construidas por partes para evitar recortes al copiar
DOMINIO_PA = "www." + "playerauctions" + ".com"
BASE_URL = "https://" + DOMINIO_PA + "/wow-forever-account/"
MAX_PAGINAS = 50  # Suficiente para cubrir las ~44 páginas (1,309+ cuentas)
ARCHIVO_DB = "wow_forever_ofertas.json"
DOCS_DIR = "docs"
ARCHIVO_NOTIFICACIONES = os.path.join(DOCS_DIR, "notificaciones.json")
ARCHIVO_CATALOGO_WEB = os.path.join(DOCS_DIR, "catalogo.json")
MAX_NOTIFICACIONES = 500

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

def escanear_todas_las_paginas():
    ofertas_encontradas = {}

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

        for pagina in range(1, MAX_PAGINAS + 1):
            url = f"{BASE_URL}?PageIndex={pagina}" if pagina > 1 else BASE_URL

            try:
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(1800)

                html = page.content()
                matches = re.findall(
                    r'(/wow-forever-account/(\d{7,12})a!([^"\'?#]*))', html
                )

                nuevas_en_pagina = 0
                for ruta, oid, slug in matches:
                    if oid not in ofertas_encontradas:
                        nuevas_en_pagina += 1
                        titulo_limpio = (
                            slug.strip("/").replace("-", " ").title()
                            if slug.strip("/")
                            else f"Cuenta WoW Forever #{oid}"
                        )

                        precio = "Ver enlace"
                        try:
                            el = page.locator(f"a[href*='{oid}a!']").first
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
                            "titulo": titulo_limpio,
                            "precio": precio,
                            "url": f"https://{DOMINIO_PA}{ruta}",
                        }

                print(f"Página {pagina}: +{nuevas_en_pagina} cuentas (Acumulado: {len(ofertas_encontradas)})")

                # Si una página ya no trae cuentas nuevas, llegamos al final del catálogo
                if nuevas_en_pagina == 0:
                    print("Fin del listado alcanzado.")
                    break

            except Exception as e:
                print(f"Error en página {pagina}: {e}")

        browser.close()
    return ofertas_encontradas

def parsear_precio(precio_str):
    if not precio_str:
        return None
    match = re.search(r"(\d+(?:,\d{3})*(?:\.\d{2})?)", str(precio_str))
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except ValueError:
        return None


def guardar_notificaciones(nuevas_alertas):
    os.makedirs(DOCS_DIR, exist_ok=True)
    historial = []
    if os.path.exists(ARCHIVO_NOTIFICACIONES):
        try:
            with open(ARCHIVO_NOTIFICACIONES, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    historial = data
        except Exception:
            historial = []

    actualizado = (nuevas_alertas + historial)[:MAX_NOTIFICACIONES]
    with open(ARCHIVO_NOTIFICACIONES, "w", encoding="utf-8") as f:
        json.dump(actualizado, f, ensure_ascii=False, indent=2)


def guardar_catalogo_web(ofertas_actuales, ahora_iso):
    os.makedirs(DOCS_DIR, exist_ok=True)
    lista_ofertas = []
    for oid, datos in ofertas_actuales.items():
        lista_ofertas.append(
            {
                "id": oid,
                "fuente": datos.get("fuente", "PlayerAuctions"),
                "titulo": datos.get("titulo", ""),
                "precio": datos.get("precio", "Ver enlace"),
                "precio_num": parsear_precio(datos.get("precio")),
                "url": datos.get("url", ""),
            }
        )

    payload = {
        "ultima_actualizacion": ahora_iso,
        "fuentes": sorted({item["fuente"] for item in lista_ofertas}) or ["PlayerAuctions"],
        "total": len(lista_ofertas),
        "ofertas": lista_ofertas,
    }
    with open(ARCHIVO_CATALOGO_WEB, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)


def monitorear():
    if os.path.exists(ARCHIVO_DB):
        with open(ARCHIVO_DB, "r", encoding="utf-8") as f:
            ofertas_anteriores = json.load(f)
    else:
        ofertas_anteriores = {}

    ofertas_actuales = escanear_todas_las_paginas()

    # Seguro anti-fallos: si detecta menos del 80% de las ofertas anteriores, aborta para evitar falsas alarmas
    if ofertas_anteriores and len(ofertas_actuales) < len(ofertas_anteriores) * 0.8:
        print(
            f"Advertencia: Escaneo incompleto ({len(ofertas_actuales)} vs {len(ofertas_anteriores)}). Abortando para evitar falsas alertas."
        )
        return

    if len(ofertas_actuales) < 50:
        print(f"Advertencia: Muy pocas ofertas detectadas ({len(ofertas_actuales)}). Abortando.")
        return

    print(f"✅ Total cuentas activas leídas: {len(ofertas_actuales)}")

    ahora_iso = datetime.now(timezone.utc).isoformat()
    nuevas_alertas = []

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
                nuevas_alertas.append(
                    {
                        "id": oid,
                        "fuente": datos.get("fuente", "PlayerAuctions"),
                        "tipo": "vendida",
                        "titulo": datos.get("titulo", f"Cuenta #{oid}"),
                        "precio": datos.get("precio", "Ver enlace"),
                        "url": datos.get("url", ""),
                        "fecha": ahora_iso,
                    }
                )
                print(f"¡Alerta enviada! ID: {oid}")

    with open(ARCHIVO_DB, "w", encoding="utf-8") as f:
        json.dump(ofertas_actuales, f, ensure_ascii=False, indent=4)

    if nuevas_alertas:
        guardar_notificaciones(nuevas_alertas)
    elif not os.path.exists(ARCHIVO_NOTIFICACIONES):
        guardar_notificaciones([])

    guardar_catalogo_web(ofertas_actuales, ahora_iso)

if __name__ == "__main__":
    monitorear()


