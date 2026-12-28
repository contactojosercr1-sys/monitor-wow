from datetime import datetime, timedelta, timezone
import html
import json
import os
import re
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
import requests

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")

# URLs construidas por partes para evitar recortes al copiar
DOMINIO_PA = "www." + "playerauctions" + ".com"
BASE_URL_PA = "https://" + DOMINIO_PA + "/wow-forever-account/"
MAX_PAGINAS_PA = 50  # Suficiente para cubrir las ~44 páginas (1,300+ cuentas)

DOMINIO_FP = "funpay" + ".com"
URL_FP = "https://" + DOMINIO_FP + "/en/lots/4784/"

DOMINIO_G2G = "www." + "g2g" + ".com"
BASE_URL_G2G = "https://" + DOMINIO_G2G + "/categories/wow-forever-accounts"
MAX_PAGINAS_G2G = 100

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)

DOCS_DIR = "docs"
ARCHIVO_NOTIFICACIONES = os.path.join(DOCS_DIR, "notificaciones.json")
ARCHIVO_CATALOGO_WEB = os.path.join(DOCS_DIR, "catalogo.json")
ARCHIVO_RESUMEN_SEMANAL = os.path.join(DOCS_DIR, "resumen_semanal.json")
DIAS_RETENCION = 7

# Reglas opcionales para filtrar alertas en Telegram (la web siempre guarda todo)
EXCLUIR_SERVICIOS_TG = True
MIN_PRECIO_ALERTA_TG = 0.0  # Ej: 50.0 para ignorar alertas menores a $50 en Telegram
SOLO_NIVEL_60_TG = False    # Cambiar a True si solo quieres alertas de nivel 60 en Telegram

SERVICIO_REGEX = re.compile(
    r"\b(create\s+(?:pvp\s+|pve\s+)?(?:horde\s+|alliance\s+)?character|boosting|power\s*level|carry|coaching|gold\s+only)\b",
    re.IGNORECASE,
)


def es_servicio(titulo):
    return bool(SERVICIO_REGEX.search(titulo or ""))


def pasa_filtro_telegram(titulo, precio_str):
    if EXCLUIR_SERVICIOS_TG and es_servicio(titulo):
        return False
    precio_num = parsear_precio(precio_str)
    if MIN_PRECIO_ALERTA_TG > 0 and (precio_num is None or precio_num < MIN_PRECIO_ALERTA_TG):
        return False
    if SOLO_NIVEL_60_TG and not re.search(r"\b(?:lvl?|level)?\s*60\b", titulo or "", re.IGNORECASE):
        return False
    return True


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


def escanear_playerauctions():
    ofertas_encontradas = {}

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        context = browser.new_context(
            user_agent=USER_AGENT,
            viewport={"width": 1920, "height": 1080},
            locale="en-US",
        )
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )
        page = context.new_page()

        for pagina in range(1, MAX_PAGINAS_PA + 1):
            url = f"{BASE_URL_PA}?PageIndex={pagina}" if pagina > 1 else BASE_URL_PA

            try:
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(1800)

                html_content = page.content()
                matches = re.findall(
                    r'(/wow-forever-account/(\d{7,12})a!([^"\'?#]*))', html_content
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
                            "fuente": "PlayerAuctions",
                        }

                print(
                    f"[PlayerAuctions] Página {pagina}: +{nuevas_en_pagina} cuentas (Acumulado: {len(ofertas_encontradas)})"
                )

                if nuevas_en_pagina == 0:
                    print("[PlayerAuctions] Fin del listado alcanzado.")
                    break

            except Exception as e:
                print(f"[PlayerAuctions] Error en página {pagina}: {e}")

        browser.close()
    return ofertas_encontradas


def escanear_funpay():
    ofertas_encontradas = {}
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}
    cookies = {"cy": "usd"}

    try:
        resp = requests.get(URL_FP, headers=headers, cookies=cookies, timeout=30)
        resp.raise_for_status()
    except Exception as e:
        print(f"[FunPay] Error descargando listado: {e}")
        return ofertas_encontradas

    soup = BeautifulSoup(resp.text, "html.parser")
    for item in soup.select("a.tc-item"):
        href = item.get("href", "")
        id_match = re.search(r"id=(\d+)", href)
        if not id_match:
            continue
        oid = id_match.group(1)

        desc_el = item.select_one(".tc-desc-text")
        server_el = item.select_one(".tc-server")
        side_el = item.select_one(".tc-side")
        price_el = item.select_one(".tc-price")

        desc = desc_el.get_text(" ", strip=True) if desc_el else f"Oferta FunPay #{oid}"
        prefijos = [
            el.get_text(" ", strip=True)
            for el in (server_el, side_el)
            if el and el.get_text(strip=True)
        ]
        titulo = f"[{' | '.join(prefijos)}] {desc}" if prefijos else desc

        precio = "Ver enlace"
        if price_el:
            raw_price = price_el.get_text(" ", strip=True)
            p_match = re.search(r"(\d+(?:[.,]\d+)?)", raw_price)
            if p_match:
                unit_el = price_el.select_one(".unit")
                simbolo = unit_el.get_text(strip=True) if unit_el else "$"
                precio = f"${p_match.group(1)}" if simbolo == "$" else f"{p_match.group(1)} {simbolo}"

        url = href if href.startswith("http") else f"https://{DOMINIO_FP}{href}"
        ofertas_encontradas[oid] = {
            "titulo": titulo,
            "precio": precio,
            "url": url,
            "fuente": "FunPay",
        }

    print(f"[FunPay] Total cuentas leídas: {len(ofertas_encontradas)}")
    return ofertas_encontradas


def escanear_g2g():
    ofertas_encontradas = {}
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}
    cookies = {
        "g2g_regional": json.dumps(
            {"country": "US", "language": "en", "currency": "USD"}
        )
    }

    for pagina in range(1, MAX_PAGINAS_G2G + 1):
        url = f"{BASE_URL_G2G}?sort=lowest_price&page={pagina}"
        try:
            resp = requests.get(url, headers=headers, cookies=cookies, timeout=30)
            resp.raise_for_status()
        except Exception as e:
            print(f"[G2G] Error en página {pagina}: {e}")
            break

        soup = BeautifulSoup(resp.text, "html.parser")
        cards = soup.select('div[role="group"][aria-label="Product Card"]')
        nuevas_en_pagina = 0

        for card in cards:
            link_el = card.select_one('a[href*="/offer/"]')
            if not link_el:
                continue
            href = link_el.get("href", "")
            id_match = re.search(r"/offer/(G[A-Z0-9]+)", href)
            if not id_match:
                continue
            oid = id_match.group(1)

            if oid in ofertas_encontradas:
                continue

            nuevas_en_pagina += 1
            title_el = card.select_one("span.line-clamp-2")
            if title_el and title_el.get_text(strip=True):
                titulo = title_el.get_text(" ", strip=True)
            else:
                aria = link_el.get("aria-label", "")
                titulo = re.sub(r"^View\s+", "", aria).strip() or f"Oferta G2G #{oid}"

            precio = "Ver enlace"
            price_el = card.select_one("span.text-base.font-bold")
            if price_el:
                p_text = price_el.get_text(strip=True)
                if re.search(r"\d", p_text):
                    precio = f"${p_text}"

            full_url = href if href.startswith("http") else f"https://{DOMINIO_G2G}{href}"
            ofertas_encontradas[oid] = {
                "titulo": html.unescape(titulo),
                "precio": precio,
                "url": full_url,
                "fuente": "G2G",
            }

        print(
            f"[G2G] Página {pagina}: +{nuevas_en_pagina} cuentas (Acumulado: {len(ofertas_encontradas)})"
        )
        if nuevas_en_pagina == 0:
            print("[G2G] Fin del listado alcanzado.")
            break

    return ofertas_encontradas


def parsear_fecha_iso(fecha_str):
    if not fecha_str:
        return None
    try:
        dt = datetime.fromisoformat(str(fecha_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def actualizar_resumen_semanal(expiradas):
    vendidas_exp = [item for item in expiradas if (item.get("tipo") or "vendida") == "vendida"]
    if not vendidas_exp and os.path.exists(ARCHIVO_RESUMEN_SEMANAL):
        return

    resumen = {}
    if os.path.exists(ARCHIVO_RESUMEN_SEMANAL):
        try:
            with open(ARCHIVO_RESUMEN_SEMANAL, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    resumen = data
        except Exception:
            resumen = {}

    for item in vendidas_exp:
        dt = parsear_fecha_iso(item.get("fecha")) or datetime.now(timezone.utc)
        iso_year, iso_week, _ = dt.isocalendar()
        clave = f"{iso_year}-W{iso_week:02d}"
        if clave not in resumen:
            resumen[clave] = {
                "semana": clave,
                "vendidas": 0,
                "suma_usd": 0.0,
                "con_precio": 0,
                "por_fuente": {},
            }
        entry = resumen[clave]
        entry["vendidas"] += 1
        precio_num = parsear_precio(item.get("precio"))
        if precio_num is not None and precio_num > 0:
            entry["suma_usd"] = round(entry["suma_usd"] + precio_num, 2)
            entry["con_precio"] += 1
        fuente = item.get("fuente", "PlayerAuctions")
        entry["por_fuente"][fuente] = entry["por_fuente"].get(fuente, 0) + 1

    with open(ARCHIVO_RESUMEN_SEMANAL, "w", encoding="utf-8") as f:
        json.dump(resumen, f, ensure_ascii=False, indent=2)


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

    ahora = datetime.now(timezone.utc)
    limite = ahora - timedelta(days=DIAS_RETENCION)
    combinado = nuevas_alertas + historial

    recientes = []
    expiradas = []
    for item in combinado:
        dt = parsear_fecha_iso(item.get("fecha"))
        if dt is None or dt >= limite:
            recientes.append(item)
        else:
            expiradas.append(item)

    actualizar_resumen_semanal(expiradas)

    with open(ARCHIVO_NOTIFICACIONES, "w", encoding="utf-8") as f:
        json.dump(recientes, f, ensure_ascii=False, indent=2)


def guardar_catalogo_web(catalogo_por_fuente, ahora_iso):
    os.makedirs(DOCS_DIR, exist_ok=True)
    lista_ofertas = []
    fuentes_activas = []

    for fuente, ofertas in catalogo_por_fuente.items():
        if ofertas:
            fuentes_activas.append(fuente)
        for oid, datos in ofertas.items():
            lista_ofertas.append(
                {
                    "id": oid,
                    "fuente": datos.get("fuente", fuente),
                    "titulo": datos.get("titulo", ""),
                    "precio": datos.get("precio", "Ver enlace"),
                    "precio_num": parsear_precio(datos.get("precio")),
                    "url": datos.get("url", ""),
                }
            )

    payload = {
        "ultima_actualizacion": ahora_iso,
        "fuentes": fuentes_activas or ["PlayerAuctions", "FunPay", "G2G"],
        "total": len(lista_ofertas),
        "ofertas": lista_ofertas,
    }
    with open(ARCHIVO_CATALOGO_WEB, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)


def cargar_ids_vendidos_recientes():
    if not os.path.exists(ARCHIVO_NOTIFICACIONES):
        return set()
    try:
        with open(ARCHIVO_NOTIFICACIONES, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return set()
        return {
            f"{item.get('fuente', '')}:{item.get('id', '')}"
            for item in data[:200]
            if item.get("tipo") == "vendida"
        }
    except Exception:
        return set()


def procesar_fuente(nombre, archivo_db, escanear_fn, min_ofertas, ahora_iso, vendidos_recientes):
    if os.path.exists(archivo_db):
        with open(archivo_db, "r", encoding="utf-8") as f:
            ofertas_anteriores = json.load(f)
    else:
        ofertas_anteriores = {}

    ofertas_actuales = escanear_fn()

    # Seguro anti-fallos: si detecta menos del 80% de las ofertas anteriores, aborta esa fuente
    if ofertas_anteriores and len(ofertas_actuales) < len(ofertas_anteriores) * 0.8:
        print(
            f"[{nombre}] Advertencia: Escaneo incompleto ({len(ofertas_actuales)} vs {len(ofertas_anteriores)}). Abortando fuente."
        )
        return ofertas_anteriores, []

    if len(ofertas_actuales) < min_ofertas:
        print(
            f"[{nombre}] Advertencia: Muy pocas ofertas detectadas ({len(ofertas_actuales)}). Abortando fuente."
        )
        return ofertas_anteriores, []

    print(f"✅ [{nombre}] Total cuentas activas leídas: {len(ofertas_actuales)}")

    if ofertas_anteriores and len(ofertas_anteriores) >= 50:
        desaparecidas = sum(1 for oid in ofertas_anteriores if oid not in ofertas_actuales)
        if desaparecidas > len(ofertas_anteriores) * 0.25:
            print(
                f"[{nombre}] Advertencia: Rotación masiva detectada ({desaparecidas}/{len(ofertas_anteriores)} desaparecidas). "
                f"Actualizando base sin emitir falsas alertas."
            )
            with open(archivo_db, "w", encoding="utf-8") as f:
                json.dump(ofertas_actuales, f, ensure_ascii=False, indent=4)
            return ofertas_actuales, []

    alertas = []
    vendidas_detectadas = []
    precios_detectados = []
    nuevas_detectadas = []
    if ofertas_anteriores:
        # 1. Vendidas o retiradas
        for oid, datos in ofertas_anteriores.items():
            if oid not in ofertas_actuales:
                titulo_raw = datos.get("titulo", f"Cuenta #{oid}")
                precio_raw = datos.get("precio", "Ver enlace")
                url_raw = datos.get("url", "")

                if pasa_filtro_telegram(titulo_raw, precio_raw):
                    vendidas_detectadas.append((oid, titulo_raw, precio_raw, url_raw))

                alertas.append(
                    {
                        "id": oid,
                        "fuente": nombre,
                        "tipo": "vendida",
                        "titulo": titulo_raw,
                        "precio": precio_raw,
                        "url": url_raw,
                        "fecha": ahora_iso,
                    }
                )
                print(f"[{nombre}] ¡Alerta vendida! ID: {oid}")

        # 2. Cambios de precio (mínimo $3 y >= 3% para evitar ruido de tasa de cambio) y nuevas/republicadas
        for oid, datos in ofertas_actuales.items():
            titulo_raw = datos.get("titulo", f"Cuenta #{oid}")
            precio_actual = datos.get("precio", "Ver enlace")
            url_raw = datos.get("url", "")
            titulo_safe = html.escape(titulo_raw)
            precio_safe = html.escape(precio_actual)
            url_safe = html.escape(url_raw)

            if oid in ofertas_anteriores:
                precio_ant_str = ofertas_anteriores[oid].get("precio", "")
                p_ant = parsear_precio(precio_ant_str)
                p_act = parsear_precio(precio_actual)
                if (
                    p_ant is not None
                    and p_act is not None
                    and p_ant > 0
                    and abs(p_act - p_ant) >= 3.0
                    and (abs(p_act - p_ant) / p_ant) >= 0.03
                ):
                    if pasa_filtro_telegram(titulo_raw, precio_actual):
                        flecha = "📉 Bajó" if p_act < p_ant else "📈 Subió"
                        precios_detectados.append(
                            (oid, flecha, titulo_safe, precio_ant_str, precio_safe, url_safe)
                        )
                    alertas.append(
                        {
                            "id": oid,
                            "fuente": nombre,
                            "tipo": "precio",
                            "titulo": titulo_raw,
                            "precio": precio_actual,
                            "precio_anterior": precio_ant_str,
                            "url": url_raw,
                            "fecha": ahora_iso,
                        }
                    )
                    print(f"[{nombre}] ¡Alerta precio! ID: {oid} ({precio_ant_str} -> {precio_actual})")
            else:
                es_republicada = f"{nombre}:{oid}" in vendidos_recientes
                tipo_evento = "republicada" if es_republicada else "nueva"
                alertas.append(
                    {
                        "id": oid,
                        "fuente": nombre,
                        "tipo": tipo_evento,
                        "titulo": titulo_raw,
                        "precio": precio_actual,
                        "url": url_raw,
                        "fecha": ahora_iso,
                    }
                )
                if not es_republicada and pasa_filtro_telegram(titulo_raw, precio_actual):
                    nuevas_detectadas.append((oid, titulo_safe, precio_safe, url_safe))

        # Envío a Telegram: solo cuentas vendidas / retiradas (con protección anti-flood)
        if len(vendidas_detectadas) > 10:
            enviar_telegram(
                f"⚔️ <b>{len(vendidas_detectadas)} Cuentas Vendidas/Retiradas en {nombre}</b>\n"
                f"Revisa la app web para ver el detalle."
            )
        else:
            for oid, titulo_raw, precio_raw, url_raw in vendidas_detectadas:
                enviar_telegram(
                    f"⚔️ <b>Cuenta Vendida / Retirada ({nombre})</b>\n\n"
                    f"📜 <b>Cuenta:</b> {html.escape(titulo_raw)}\n"
                    f"💰 <b>Precio:</b> {html.escape(precio_raw)}\n"
                    f"🆔 <b>ID:</b> <code>{oid}</code>\n"
                    f"🔗 <a href='{html.escape(url_raw)}'>Ver enlace original</a>"
                )

    with open(archivo_db, "w", encoding="utf-8") as f:
        json.dump(ofertas_actuales, f, ensure_ascii=False, indent=4)

    return ofertas_actuales, alertas


def monitorear():
    ahora_iso = datetime.now(timezone.utc).isoformat()
    vendidos_recientes = cargar_ids_vendidos_recientes()
    fuentes_config = [
        ("PlayerAuctions", "wow_forever_ofertas.json", escanear_playerauctions, 50),
        ("FunPay", "funpay_ofertas.json", escanear_funpay, 10),
        ("G2G", "g2g_ofertas.json", escanear_g2g, 10),
    ]

    catalogo_por_fuente = {}
    todas_las_alertas = []

    for nombre, archivo_db, fn, min_ofertas in fuentes_config:
        ofertas, alertas = procesar_fuente(
            nombre, archivo_db, fn, min_ofertas, ahora_iso, vendidos_recientes
        )
        catalogo_por_fuente[nombre] = ofertas
        todas_las_alertas.extend(alertas)

    if todas_las_alertas:
        guardar_notificaciones(todas_las_alertas)
    elif not os.path.exists(ARCHIVO_NOTIFICACIONES):
        guardar_notificaciones([])

    guardar_catalogo_web(catalogo_por_fuente, ahora_iso)


if __name__ == "__main__":
    monitorear()
