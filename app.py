"""ORIEL · Tienda virtual de relojes (Flask + Supabase).

Todas las operaciones privilegiadas usan la clave SECRETA de Supabase,
que vive solo en el servidor (variables de entorno).
"""
import os
import re
import secrets
from io import BytesIO
from functools import wraps
from types import SimpleNamespace

from dotenv import load_dotenv
from flask import (Flask, abort, flash, make_response, redirect, render_template,
                   request, send_file, session, url_for)
from itsdangerous import BadSignature, URLSafeSerializer
from supabase import create_client
from notifications import invoice_pdf, qr_png_data, send_invoice_email, send_whatsapp, whatsapp_number

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("FLASK_ENV") == "production",
    MAX_CONTENT_LENGTH=1024 * 1024,
)

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_SECRET_KEY = os.getenv("SUPABASE_SECRET_KEY", "")
SUPABASE_CONFIGURED = bool(
    SUPABASE_URL
    and SUPABASE_SECRET_KEY
    and "TU-PROYECTO" not in SUPABASE_URL
    and "TU_CLAVE" not in SUPABASE_SECRET_KEY
)
invoice_signer = URLSafeSerializer(
    os.getenv("INVOICE_SIGNING_KEY") or SUPABASE_SECRET_KEY or app.secret_key,
    salt="oriel-order-invoice",
)


class OfflineQuery:
    def __init__(self, rows):
        self.rows = rows
        self.filters = []
        self.orders = []
        self.max_rows = None

    def select(self, *args, **kwargs):
        return self

    def insert(self, *args, **kwargs):
        return self

    def update(self, *args, **kwargs):
        return self

    def delete(self, *args, **kwargs):
        return self

    def eq(self, *args, **kwargs):
        field, value = args
        self.filters.append(lambda row: row.get(field) == value)
        return self

    def neq(self, *args, **kwargs):
        field, value = args
        self.filters.append(lambda row: row.get(field) != value)
        return self

    def ilike(self, *args, **kwargs):
        field, pattern = args
        needle = pattern.strip("%")
        self.filters.append(lambda row: needle.casefold() in str(row.get(field) or "").casefold())
        return self

    def in_(self, *args, **kwargs):
        field, values = args
        accepted = set(values)
        self.filters.append(lambda row: row.get(field) in accepted)
        return self

    def gte(self, *args, **kwargs):
        field, value = args
        self.filters.append(lambda row: row.get(field) is not None and row[field] >= value)
        return self

    def lte(self, *args, **kwargs):
        field, value = args
        self.filters.append(lambda row: row.get(field) is not None and row[field] <= value)
        return self

    def gt(self, *args, **kwargs):
        field, value = args
        self.filters.append(lambda row: row.get(field) is not None and row[field] > value)
        return self

    def lt(self, *args, **kwargs):
        field, value = args
        self.filters.append(lambda row: row.get(field) is not None and row[field] < value)
        return self

    def order(self, *args, **kwargs):
        self.orders.append((args[0], kwargs.get("desc", False)))
        return self

    def limit(self, *args, **kwargs):
        self.max_rows = args[0]
        return self

    def execute(self):
        rows = [row.copy() for row in self.rows if all(test(row) for test in self.filters)]
        for field, descending in reversed(self.orders):
            rows.sort(key=lambda row: row.get(field) or "", reverse=descending)
        if self.max_rows is not None:
            rows = rows[:self.max_rows]
        return SimpleNamespace(data=rows, count=len(rows))


class OfflineSupabase:
    def __init__(self):
        categories = [
            {"id": 1, "nombre": "Clásicos", "descripcion": "Esferas limpias y proporciones atemporales.", "estado": "activa"},
            {"id": 2, "nombre": "Deportivos", "descripcion": "Cajas robustas y buena resistencia al agua.", "estado": "activa"},
            {"id": 3, "nombre": "Minimalistas", "descripcion": "Diseño esencial, sin ruido visual.", "estado": "activa"},
        ]
        category_by_id = {category["id"]: category for category in categories}
        products = [
            ("Meridiano 38", "Reloj de vestir con esfera plateada y manecillas doradas. Producto de demostración.", 18500, "ORIEL", "MER-38", 1, "meridiano-38.jpg", "Acero inoxidable", "Plateado", "Cuarzo", "30 m", 8, True),
            ("Meridiano Noche", "Versión de esfera negra del Meridiano. Producto de demostración.", 19800, "ORIEL", "MER-38N", 1, "meridiano-noche.jpg", "Acero inoxidable", "Negro", "Cuarzo", "30 m", 5, True),
            ("Regata 42", "Caja de 42 mm con bisel giratorio. Producto de demostración.", 24900, "Nord Atelier", "REG-42", 2, "regata-42.jpg", "Acero y caucho", "Azul", "Automático", "100 m", 4, True),
            ("Regata Grafito", "Acabado grafito mate. Producto de demostración.", 27400, "Nord Atelier", "REG-42G", 2, "regata-grafito.jpg", "Acero PVD", "Grafito", "Automático", "100 m", 0, False),
            ("Linea 36", "Esfera sin numerales y caja delgada. Producto de demostración.", 15900, "ORIEL", "LIN-36", 3, "linea-36.jpg", "Acero inoxidable", "Blanco", "Cuarzo", "30 m", 12, True),
            ("Linea Oro", "Detalles en tono dorado. Producto de demostración.", 21200, "Nord Atelier", "LIN-36D", 3, "linea-oro.jpg", "Acero con baño dorado", "Champán", "Cuarzo", "50 m", 6, False),
        ]
        self.tables = {"categorias": categories, "productos": []}
        for index, product in enumerate(products, start=1):
            nombre, descripcion, precio, marca, modelo, categoria_id, imagen, material, color, movimiento, resistencia_agua, stock, destacado = product
            self.tables["productos"].append({
                "id": index, "nombre": nombre, "descripcion": descripcion, "precio": precio,
                "marca": marca, "modelo": modelo, "categoria_id": categoria_id,
                "categorias": category_by_id[categoria_id], "imagen": f"/static/img/{imagen}",
                "imagenes_adicionales": [], "material": material, "color": color,
                "movimiento": movimiento, "resistencia_agua": resistencia_agua,
                "stock": stock, "destacado": destacado, "estado": "activo",
                "fecha_creacion": f"2026-11-{21 - index:02d}T00:00:00+00:00",
            })

    def table(self, *args, **kwargs):
        return OfflineQuery(self.tables.get(args[0], []))

    def rpc(self, *args, **kwargs):
        return OfflineQuery([])


db = create_client(SUPABASE_URL, SUPABASE_SECRET_KEY) if SUPABASE_CONFIGURED else OfflineSupabase()

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^[0-9+()\-\s]{7,20}$")
MAX_QTY = 10
ESTADOS_PEDIDO = ["pendiente", "confirmado", "enviado", "entregado", "cancelado"]


# ----------------------------------------------------------------- utilidades
def clean(value, n=500):
    return (value or "").strip()[:n]


def to_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def money(v):
    return f"RD$ {float(v or 0):,.2f}"


def fecha(v):
    return (v or "")[:16].replace("T", " ")


app.add_template_filter(money, "money")
app.add_template_filter(fecha, "fecha")


# Photos for the six sample models. Existing databases still point to the
# original SVG samples, so translate only those known demo records here.
DEMO_WATCH_PHOTOS = {
    "MER-38": "meridiano-38.jpg",
    "MER-38N": "meridiano-noche.jpg",
    "REG-42": "regata-42.jpg",
    "REG-42G": "regata-grafito.jpg",
    "LIN-36": "linea-36.jpg",
    "LIN-36D": "linea-oro.jpg",
}
DEMO_WATCH_PLACEHOLDERS = {f"/static/img/reloj{i}.svg" for i in range(1, 7)}


def product_image(product):
    image = (product or {}).get("imagen")
    model = (product or {}).get("modelo")
    # Always use the bundled, known-good photo for sample models. Older
    # Supabase rows can contain stale URLs that silently fail in the browser.
    if model in DEMO_WATCH_PHOTOS:
        return url_for("static", filename=f"img/{DEMO_WATCH_PHOTOS[model]}")
    return image


app.add_template_filter(product_image, "product_image")


def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def verificar_csrf():
    if request.method == "POST":
        sent = request.form.get("_csrf", "")
        if not sent or not secrets.compare_digest(sent, session.get("_csrf", "")):
            abort(400, "Solicitud inválida. Recarga la página e inténtalo de nuevo.")


@app.after_request
def cabeceras(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    return resp


@app.get("/health")
def health():
    """Comprueba la configuración sin exponer credenciales."""
    if not SUPABASE_CONFIGURED:
        return {"status": "configuracion_pendiente", "database": "supabase_no_configurado"}, 503
    try:
        db.table("categorias").select("id").limit(1).execute()
        return {"status": "ok", "database": "conectada"}
    except Exception:
        app.logger.exception("Error comprobando la conexión con Supabase")
        return {"status": "error", "database": "sin_conexion"}, 503


@app.context_processor
def globales():
    return {
        "cart_count": sum(session.get("cart", {}).values()),
        "store": {
            "email": os.getenv("STORE_EMAIL", "contacto@tutienda.com"),
            "phone": os.getenv("STORE_PHONE", "+1 (809) 000-0000"),
            "address": os.getenv("STORE_ADDRESS", "Santo Domingo, República Dominicana"),
        },
    }


def enlace_factura(numero, token=None, formato=None):
    token = token or invoice_signer.dumps({"numero": numero})
    path = url_for("factura_publica", numero=numero, token=token, formato=formato)
    base = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if not base and os.getenv("FLASK_ENV") == "production":
        base = "https://oriel-2mo8.onrender.com"
    return f"{base}{path}" if base else url_for(
        "factura_publica", numero=numero, token=token, formato=formato, _external=True
    )


@app.errorhandler(400)
def err400(e):
    return render_template("error.html", titulo="Solicitud inválida", detalle=e.description), 400


@app.errorhandler(404)
def err404(e):
    return render_template("error.html", titulo="Página no encontrada",
                           detalle="La página que buscas no existe o fue movida."), 404


@app.errorhandler(500)
def err500(e):
    return render_template("error.html", titulo="Algo salió mal",
                           detalle="Ocurrió un error en el servidor. Inténtalo de nuevo en unos minutos."), 500


# ------------------------------------------------------------------- carrito
def cart_lines():
    """Devuelve (líneas, total) con datos REALES de la base de datos y depura el carrito."""
    cart = session.get("cart", {})
    if not cart:
        return [], 0.0
    ids = [int(k) for k in cart]
    rows = (db.table("productos").select("id,nombre,precio,imagen,stock,marca")
            .in_("id", ids).eq("estado", "activo").execute().data)
    by_id = {r["id"]: r for r in rows}
    lines, total, changed = [], 0.0, False
    for k, q in list(cart.items()):
        p = by_id.get(int(k))
        if not p or p["stock"] < 1:
            del cart[k]
            changed = True
            continue
        qty = max(1, min(int(q), p["stock"], MAX_QTY))
        if qty != q:
            cart[k] = qty
            changed = True
        sub = float(p["precio"]) * qty
        lines.append({"p": p, "qty": qty, "sub": sub})
        total += sub
    if changed:
        session["cart"] = cart
        session.modified = True
        flash("Actualizamos tu carrito según la disponibilidad actual.", "info")
    return lines, total


def get_producto(pid):
    r = (db.table("productos").select("*, categorias(nombre)")
         .eq("id", pid).eq("estado", "activo").limit(1).execute().data)
    return r[0] if r else None


@app.post("/carrito/agregar")
def carrito_agregar():
    pid = to_int(request.form.get("id"))
    qty = to_int(request.form.get("cantidad"), 1)
    destino = request.form.get("next", "")
    if not destino.startswith("/") or destino.startswith("//"):
        destino = url_for("carrito")
    p = get_producto(pid) if pid else None
    if not p:
        flash("Ese reloj ya no está disponible.", "error")
        return redirect(destino)
    if qty is None or qty < 1 or qty > MAX_QTY:
        flash(f"La cantidad debe estar entre 1 y {MAX_QTY}.", "error")
        return redirect(destino)
    if p["stock"] < 1:
        flash(f"{p['nombre']} está agotado.", "error")
        return redirect(destino)
    cart = session.get("cart", {})
    nueva = min(cart.get(str(pid), 0) + qty, p["stock"], MAX_QTY)
    cart[str(pid)] = nueva
    session["cart"] = cart
    session.modified = True
    flash(f"{p['nombre']} se agregó al carrito.", "ok")
    return redirect(destino)


@app.post("/carrito/actualizar")
def carrito_actualizar():
    pid = to_int(request.form.get("id"))
    accion = request.form.get("accion")
    cart = session.get("cart", {})
    if str(pid) in cart:
        p = get_producto(pid)
        if not p:
            del cart[str(pid)]
        else:
            q = cart[str(pid)] + (1 if accion == "mas" else -1)
            if q < 1:
                del cart[str(pid)]
            elif q > min(p["stock"], MAX_QTY):
                flash("Alcanzaste el máximo disponible para este reloj.", "info")
            else:
                cart[str(pid)] = q
        session["cart"] = cart
        session.modified = True
    return redirect(url_for("carrito"))


@app.post("/carrito/eliminar")
def carrito_eliminar():
    cart = session.get("cart", {})
    cart.pop(str(to_int(request.form.get("id"))), None)
    session["cart"] = cart
    session.modified = True
    return redirect(url_for("carrito"))


@app.get("/carrito")
def carrito():
    lines, total = cart_lines()
    return render_template("carrito.html", lines=lines, total=total)


# ------------------------------------------------------------- páginas públicas
@app.get("/")
def inicio():
    base = db.table("productos").select("*, categorias(nombre)").eq("estado", "activo")
    destacados = base.eq("destacado", True).order("fecha_creacion", desc=True).limit(4).execute().data
    nuevos = (db.table("productos").select("*, categorias(nombre)").eq("estado", "activo")
              .order("fecha_creacion", desc=True).limit(4).execute().data)
    categorias = db.table("categorias").select("*").eq("estado", "activa").order("nombre").execute().data
    return render_template("inicio.html", destacados=destacados, nuevos=nuevos, categorias=categorias)


@app.get("/catalogo")
def catalogo():
    f = {
        "q": clean(re.sub(r"[%,()*]", " ", request.args.get("q", "")), 80),
        "marca": clean(request.args.get("marca"), 80),
        "categoria": to_int(request.args.get("categoria")),
        "min": request.args.get("min", "").strip(),
        "max": request.args.get("max", "").strip(),
        "disp": request.args.get("disp") == "1",
        "orden": request.args.get("orden", "novedades"),
    }
    q = db.table("productos").select("*, categorias(nombre)").eq("estado", "activo")
    if f["q"]:
        q = q.ilike("nombre", f"%{f['q']}%")
    if f["marca"]:
        q = q.eq("marca", f["marca"])
    if f["categoria"]:
        q = q.eq("categoria_id", f["categoria"])
    try:
        if f["min"]:
            q = q.gte("precio", float(f["min"]))
        if f["max"]:
            q = q.lte("precio", float(f["max"]))
    except ValueError:
        flash("Los precios del filtro deben ser números.", "error")
    if f["disp"]:
        q = q.gt("stock", 0)
    if f["orden"] == "precio_asc":
        q = q.order("precio")
    elif f["orden"] == "precio_desc":
        q = q.order("precio", desc=True)
    else:
        f["orden"] = "novedades"
        q = q.order("fecha_creacion", desc=True)
    productos = q.execute().data
    marcas = sorted({r["marca"] for r in
                     db.table("productos").select("marca").eq("estado", "activo").execute().data})
    categorias = db.table("categorias").select("*").eq("estado", "activa").order("nombre").execute().data
    return render_template("catalogo.html", productos=productos, marcas=marcas,
                           categorias=categorias, f=f)


@app.get("/producto/<int:pid>")
def producto(pid):
    p = get_producto(pid)
    if not p:
        abort(404)
    fotos = [x for x in [product_image(p)] + (p.get("imagenes_adicionales") or []) if x]
    idx = to_int(request.args.get("img"), 0)
    idx = idx if 0 <= idx < len(fotos) else 0
    return render_template("producto.html", p=p, fotos=fotos, idx=idx, max_qty=min(p["stock"], MAX_QTY))


@app.get("/nosotros")
def nosotros():
    return render_template("nosotros.html")


@app.route("/contacto", methods=["GET", "POST"])
def contacto():
    datos, errores = {}, {}
    if request.method == "POST":
        datos = {k: clean(request.form.get(k), 2000 if k == "mensaje" else 200)
                 for k in ("nombre", "correo", "telefono", "asunto", "mensaje")}
        if len(datos["nombre"]) < 2:
            errores["nombre"] = "Escribe tu nombre."
        if not EMAIL_RE.match(datos["correo"]):
            errores["correo"] = "Escribe un correo válido."
        if datos["telefono"] and not PHONE_RE.match(datos["telefono"]):
            errores["telefono"] = "Usa solo números, espacios, + o guiones."
        if len(datos["asunto"]) < 3:
            errores["asunto"] = "Indica el asunto."
        if len(datos["mensaje"]) < 10:
            errores["mensaje"] = "El mensaje debe tener al menos 10 caracteres."
        if not errores:
            if not SUPABASE_CONFIGURED:
                flash("El formulario estará disponible cuando se configure Supabase.", "error")
                return render_template("contacto.html", d=datos, e=errores)
            try:
                db.table("mensajes_contacto").insert({
                    **datos, "telefono": datos["telefono"] or None}).execute()
                flash("Recibimos tu mensaje. Te responderemos por correo lo antes posible.", "ok")
                return redirect(url_for("contacto"))
            except Exception:
                app.logger.exception("Error guardando mensaje")
                flash("No pudimos enviar tu mensaje. Inténtalo de nuevo.", "error")
    return render_template("contacto.html", d=datos, e=errores)


# ------------------------------------------------------------------- compra
def validar_cliente(form):
    d = {k: clean(form.get(k), 600 if k == "notas" else 200)
         for k in ("nombre", "telefono", "correo", "direccion", "ciudad", "notas")}
    e = {}
    if len(d["nombre"]) < 3:
        e["nombre"] = "Escribe tu nombre completo."
    if not PHONE_RE.match(d["telefono"]):
        e["telefono"] = "Escribe un teléfono válido."
    if not EMAIL_RE.match(d["correo"]):
        e["correo"] = "Escribe un correo válido."
    if len(d["direccion"]) < 8:
        e["direccion"] = "Indica la dirección de entrega completa."
    if len(d["ciudad"]) < 2:
        e["ciudad"] = "Indica la ciudad o sector."
    return d, e


@app.route("/checkout", methods=["GET", "POST"])
def checkout():
    if not SUPABASE_CONFIGURED:
        flash("El pago estará disponible cuando se configure Supabase.", "error")
        return redirect(url_for("catalogo"))
    lines, total = cart_lines()
    claves = session.get("claves", {})

    if request.method == "POST":
        clave = request.form.get("clave", "")
        # Reenvío del mismo formulario: devolver el pedido ya creado.
        if clave in claves:
            session["ultimo_pedido"] = claves[clave]
            return redirect(url_for("confirmacion", numero=claves[clave]))
        if clave != session.get("checkout_clave") or not lines:
            flash("Tu carrito está vacío o la sesión de compra expiró.", "error")
            return redirect(url_for("carrito"))
        d, e = validar_cliente(request.form)
        whatsapp_opt_in = request.form.get("whatsapp_opt_in") == "yes"
        if whatsapp_opt_in and not whatsapp_number(d["telefono"]):
            e["telefono"] = "Para recibir WhatsApp, incluye un número válido con código de país."
        if e:
            return render_template("checkout.html", lines=lines, total=total, d=d, e=e,
                                   clave=clave)
        # Solo id y cantidad salen del carrito; el precio y el total los calcula la base de datos.
        items = [{"id": l["p"]["id"], "cantidad": l["qty"]} for l in lines]
        try:
            r = db.rpc("crear_pedido", {
                "p_clave": clave, "p_nombre": d["nombre"], "p_telefono": d["telefono"],
                "p_correo": d["correo"], "p_direccion": d["direccion"], "p_ciudad": d["ciudad"],
                "p_notas": d["notas"] or None, "p_items": items}).execute().data
            fila = r[0] if isinstance(r, list) else r
            numero = fila["o_numero"]
            pedido_repetido = bool(fila.get("o_repetido"))
        except Exception as ex:
            msg = str(ex)
            if "STOCK_INSUFICIENTE" in msg:
                flash("Uno de los relojes ya no tiene suficiente inventario. Revisa tu carrito.", "error")
            elif "PRODUCTO_NO_DISPONIBLE" in msg:
                flash("Uno de los relojes ya no está disponible. Revisa tu carrito.", "error")
            else:
                app.logger.exception("Error creando pedido")
                flash("No pudimos registrar tu pedido. No se hizo ningún cobro ni reserva. Inténtalo de nuevo.", "error")
            return redirect(url_for("carrito"))
        claves[clave] = numero
        session["claves"] = claves
        session["ultimo_pedido"] = numero
        session["cart"] = {}
        session.pop("checkout_clave", None)
        if not pedido_repetido:
            invoice_url = enlace_factura(numero)
            entrega = {"numero": numero, "email": False, "whatsapp": False}
            consentimiento_guardado = False
            if whatsapp_opt_in:
                try:
                    db.table("pedidos").update({"whatsapp_opt_in": True}).eq(
                        "numero_pedido", numero
                    ).execute()
                    consentimiento_guardado = True
                except Exception:
                    app.logger.exception("No se pudo guardar el consentimiento de WhatsApp")
            try:
                pedido_db = db.table("pedidos").select("*").eq(
                    "numero_pedido", numero
                ).limit(1).execute().data
                if pedido_db:
                    detalle_db = db.table("detalle_pedidos").select("*").eq(
                        "pedido_id", pedido_db[0]["id"]
                    ).execute().data
                    pdf = invoice_pdf(pedido_db[0], detalle_db, invoice_url, {
                        "email": os.getenv("STORE_EMAIL", ""),
                        "address": os.getenv("STORE_ADDRESS", ""),
                    })
                    entrega["email"] = send_invoice_email(
                        d["correo"], pedido_db[0], pdf, invoice_url
                    )
                    if not entrega["email"]:
                        app.logger.warning("No se pudo enviar el comprobante por email")
                    if whatsapp_opt_in and consentimiento_guardado:
                        entrega["whatsapp"] = send_whatsapp(
                            d["telefono"], pedido_db[0], invoice_url
                        )
                        if not entrega["whatsapp"]:
                            app.logger.warning("No se pudo enviar la confirmación por WhatsApp")
            except Exception:
                app.logger.exception("Pedido guardado; falló la preparación o entrega del comprobante")
            session["entrega_pedido"] = entrega
        return redirect(url_for("confirmacion", numero=numero))

    if not lines:
        flash("Agrega al menos un reloj antes de finalizar tu pedido.", "info")
        return redirect(url_for("catalogo"))
    clave = secrets.token_urlsafe(24)
    session["checkout_clave"] = clave
    return render_template("checkout.html", lines=lines, total=total, d={}, e={}, clave=clave)


@app.get("/pedido/<numero>")
def confirmacion(numero):
    if session.get("ultimo_pedido") != numero:
        abort(404)
    ped = db.table("pedidos").select("*").eq("numero_pedido", numero).limit(1).execute().data
    if not ped:
        abort(404)
    det = db.table("detalle_pedidos").select("*").eq("pedido_id", ped[0]["id"]).execute().data
    invoice_url = enlace_factura(numero)
    invoice_pdf_url = enlace_factura(numero, formato="pdf")
    entrega = session.get("entrega_pedido", {})
    if entrega.get("numero") != numero:
        entrega = {}
    return render_template("confirmacion.html", ped=ped[0], det=det,
                           invoice_url=invoice_url, invoice_qr=qr_png_data(invoice_url),
                           invoice_pdf_url=invoice_pdf_url, entrega=entrega)


@app.get("/factura/<numero>")
def factura_publica(numero):
    token = request.args.get("token", "")
    try:
        claims = invoice_signer.loads(token)
    except BadSignature:
        abort(404)
    if not isinstance(claims, dict) or claims.get("numero") != numero:
        abort(404)
    pedido = db.table("pedidos").select("*").eq(
        "numero_pedido", numero
    ).limit(1).execute().data
    if not pedido:
        abort(404)
    det = db.table("detalle_pedidos").select("*").eq(
        "pedido_id", pedido[0]["id"]
    ).execute().data
    invoice_url = enlace_factura(numero, token)
    if request.args.get("formato") == "pdf":
        content = invoice_pdf(pedido[0], det, invoice_url, {
            "email": os.getenv("STORE_EMAIL", ""),
            "address": os.getenv("STORE_ADDRESS", ""),
        })
        response = send_file(BytesIO(content), mimetype="application/pdf", as_attachment=True,
                             download_name=f"ORIEL-{numero}.pdf")
    else:
        response = make_response(render_template(
            "factura.html", ped=pedido[0], det=det,
            invoice_url=invoice_url, invoice_qr=qr_png_data(invoice_url),
        ))
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


# -------------------------------------------------------------------- admin
def es_admin(uid):
    r = db.table("administradores").select("user_id").eq("user_id", uid).limit(1).execute().data
    return bool(r)


def admin_required(f):
    @wraps(f)
    def inner(*a, **kw):
        adm = session.get("admin")
        if not adm or not es_admin(adm["uid"]):
            session.pop("admin", None)
            return redirect(url_for("admin_login"))
        return f(*a, **kw)
    return inner


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if not SUPABASE_CONFIGURED:
        flash("La administración estará disponible cuando se configure Supabase.", "error")
    if request.method == "POST" and SUPABASE_CONFIGURED:
        correo, clave = clean(request.form.get("correo"), 200), request.form.get("clave", "")[:200]
        try:
            auth = create_client(SUPABASE_URL, os.environ["SUPABASE_PUBLISHABLE_KEY"])
            res = auth.auth.sign_in_with_password({"email": correo, "password": clave})
            uid = res.user.id
            if es_admin(uid):
                session.clear()
                session["admin"] = {"uid": uid, "correo": correo}
                return redirect(url_for("admin_inicio"))
        except Exception:
            pass
        flash("Correo o contraseña incorrectos, o sin permisos de administrador.", "error")
    return render_template("admin/login.html")


@app.post("/admin/logout")
def admin_logout():
    session.pop("admin", None)
    return redirect(url_for("inicio"))


def contar(tabla, **eq):
    q = db.table(tabla).select("id", count="exact")
    for k, v in eq.items():
        q = q.eq(k, v)
    return q.limit(1).execute().count or 0


@app.get("/admin")
@admin_required
def admin_inicio():
    return render_template("admin/inicio.html", n={
        "pedidos": contar("pedidos", estado="pendiente"),
        "mensajes": contar("mensajes_contacto", estado="nuevo"),
        "productos": contar("productos", estado="activo"),
    })


@app.get("/admin/productos")
@admin_required
def admin_productos():
    rows = db.table("productos").select("*, categorias(nombre)").order("id", desc=True).execute().data
    return render_template("admin/productos.html", rows=rows)


def leer_producto(form):
    d = {k: clean(form.get(k), 200) for k in
         ("nombre", "marca", "modelo", "material", "color", "movimiento", "resistencia_agua", "imagen")}
    d["descripcion"] = clean(form.get("descripcion"), 3000)
    e = {}
    try:
        d["precio"] = round(float(form.get("precio", "")), 2)
        if d["precio"] < 0:
            raise ValueError
    except ValueError:
        e["precio"] = "Precio inválido."
    stock = to_int(form.get("stock"))
    if stock is None or stock < 0:
        e["stock"] = "Stock inválido."
    d["stock"] = stock
    if len(d["nombre"]) < 2:
        e["nombre"] = "Nombre requerido."
    if not d["marca"]:
        e["marca"] = "Marca requerida."
    d["categoria_id"] = to_int(form.get("categoria_id"))
    d["estado"] = "activo" if form.get("estado") == "activo" else "inactivo"
    d["destacado"] = form.get("destacado") == "1"
    extras = [u.strip() for u in form.get("imagenes_adicionales", "").splitlines() if u.strip()][:8]
    for u in [d["imagen"]] + extras:
        if u and not re.match(r"^(https://|/static/)", u):
            e["imagen"] = "Las imágenes deben empezar con https:// o /static/."
    d["imagenes_adicionales"] = extras
    for k in ("modelo", "material", "color", "movimiento", "resistencia_agua", "imagen"):
        d[k] = d[k] or None
    return d, e


@app.route("/admin/productos/nuevo", methods=["GET", "POST"])
@app.route("/admin/productos/<int:pid>/editar", methods=["GET", "POST"])
@admin_required
def admin_producto_form(pid=None):
    cats = db.table("categorias").select("*").order("nombre").execute().data
    actual = {}
    if pid:
        r = db.table("productos").select("*").eq("id", pid).limit(1).execute().data
        if not r:
            abort(404)
        actual = r[0]
    e = {}
    if request.method == "POST":
        d, e = leer_producto(request.form)
        if not e:
            if pid:
                db.table("productos").update(d).eq("id", pid).execute()
            else:
                db.table("productos").insert(d).execute()
            flash("Producto guardado.", "ok")
            return redirect(url_for("admin_productos"))
        actual = {**d, "id": pid}
    return render_template("admin/producto_form.html", p=actual, cats=cats, e=e)


@app.post("/admin/productos/<int:pid>/archivar")
@admin_required
def admin_producto_archivar(pid):
    # Eliminación controlada: se desactiva para conservar el historial de pedidos.
    db.table("productos").update({"estado": "inactivo"}).eq("id", pid).execute()
    flash("Producto archivado. Ya no aparece en la tienda.", "ok")
    return redirect(url_for("admin_productos"))


@app.get("/admin/pedidos")
@admin_required
def admin_pedidos():
    rows = db.table("pedidos").select("*").order("fecha_creacion", desc=True).limit(200).execute().data
    return render_template("admin/pedidos.html", rows=rows)


@app.route("/admin/pedidos/<int:pid>", methods=["GET", "POST"])
@admin_required
def admin_pedido(pid):
    if request.method == "POST":
        estado = request.form.get("estado")
        if estado in ESTADOS_PEDIDO:
            try:
                db.rpc("cambiar_estado_pedido", {"p_id": pid, "p_estado": estado}).execute()
                flash("Estado actualizado.", "ok")
            except Exception as ex:
                flash("Un pedido cancelado no puede cambiar de estado."
                      if "YA_CANCELADO" in str(ex) else "No se pudo actualizar el estado.", "error")
        return redirect(url_for("admin_pedido", pid=pid))
    r = db.table("pedidos").select("*").eq("id", pid).limit(1).execute().data
    if not r:
        abort(404)
    det = db.table("detalle_pedidos").select("*").eq("pedido_id", pid).execute().data
    return render_template("admin/pedido.html", ped=r[0], det=det, estados=ESTADOS_PEDIDO)


@app.get("/admin/mensajes")
@admin_required
def admin_mensajes():
    rows = db.table("mensajes_contacto").select("*").order("fecha_creacion", desc=True).limit(200).execute().data
    return render_template("admin/mensajes.html", rows=rows)


@app.post("/admin/mensajes/<int:mid>/leido")
@admin_required
def admin_mensaje_leido(mid):
    db.table("mensajes_contacto").update({"estado": "leido"}).eq("id", mid).execute()
    return redirect(url_for("admin_mensajes"))


if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_ENV") != "production")
