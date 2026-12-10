# ORIEL · Tienda virtual de relojes (Flask + Supabase)

## Puesta en marcha
1. Crea un proyecto en Supabase y ejecuta en el SQL Editor, en orden: `sql/01_schema.sql` y (opcional) `sql/02_datos_demo.sql`.
2. Copia `.env.example` a `.env` y completa las claves (URL, clave publicable y clave secreta).
3. `python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt`
4. `flask --app app run` → http://127.0.0.1:5000

## Crear el primer administrador
1. Supabase → Authentication → Users → *Add user* (correo y contraseña).
2. En el SQL Editor: `insert into administradores(user_id, correo) select id, email from auth.users where email = 'tu@correo.com';`
3. Entra en `/admin/login`.

## Seguridad
- La clave secreta (`SUPABASE_SECRET_KEY`) solo se usa en `app.py`. `.env` está en `.gitignore`.
- RLS activo en todas las tablas: el público solo lee productos y categorías activos.
- El precio y el total se calculan en PostgreSQL (`crear_pedido`) dentro de una transacción con bloqueo de filas; si algo falla no queda nada registrado.
- Idempotencia: cada formulario de checkout lleva una clave única (`clave_idempotencia` única en `pedidos`).
- Formularios protegidos con token CSRF; rutas `/admin` verifican el rol en el servidor en cada petición.

## Producción
`FLASK_ENV=production gunicorn app:app` detrás de HTTPS.

## Comprobantes y avisos de pedido
- El cliente puede marcar una casilla opcional para aceptar la confirmación transaccional por WhatsApp. El comprobante se envía al correo capturado en el pedido.
- El QR abre una página firmada que muestra el pedido y sus productos, sin exponer dirección, teléfono ni correo del comprador. El PDF lleva el mismo QR. Es un comprobante comercial de pedido, no una factura fiscal/NCF.
- En una base existente, ejecuta `sql/03_facturas_whatsapp.sql` en Supabase antes de desplegar el código. La columna de consentimiento queda guardada junto al pedido.
- Configura `PUBLIC_BASE_URL`, `RESEND_API_KEY` y `EMAIL_FROM` en Render. El remitente debe pertenecer a un dominio verificado en Resend.
- Configura `WHATSAPP_ACCESS_TOKEN` y `WHATSAPP_PHONE_NUMBER_ID` de Meta Cloud API. En WhatsApp Manager crea y aprueba una plantilla de categoría Utility llamada `oriel_pedido_confirmado`, idioma `es`, cuerpo: `Hola. Recibimos tu pedido {{1}} en ORIEL. Consulta tu comprobante aquí: {{2}}.` Los parámetros son número de pedido y enlace del comprobante.
- Si faltan credenciales o el proveedor rechaza un envío, el pedido se conserva y la página de confirmación sigue mostrando el QR y el enlace al PDF.
