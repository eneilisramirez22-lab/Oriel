import os


os.environ.setdefault("FLASK_SECRET_KEY", "test-secret")
os.environ.setdefault("SUPABASE_URL", "https://TU-PROYECTO.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "sb_secret_TU_CLAVE")

from app import app


app.config.update(TESTING=True)


def test_public_pages_open_without_supabase():
    client = app.test_client()

    for route in ("/", "/catalogo", "/nosotros", "/contacto", "/carrito", "/admin/login"):
        response = client.get(route)
        assert response.status_code == 200, (route, response.status_code)


def test_health_reports_pending_configuration():
    response = app.test_client().get("/health")

    assert response.status_code == 503
    assert response.get_json()["database"] == "supabase_no_configurado"


def test_money_format():
    from app import money

    assert money(8000) == "RD$ 8,000.00"


def test_admin_requires_login():
    response = app.test_client().get("/admin", follow_redirects=False)

    assert response.status_code == 302
    assert "/admin/login" in response.headers["Location"]
