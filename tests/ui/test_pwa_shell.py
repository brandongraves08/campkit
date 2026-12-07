import json
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.staticfiles import finders


@pytest.mark.django_db
def test_manifest_serves_installable_pwa_and_brand_icons(client):
    response = client.get("/manifest.webmanifest")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/manifest+json"
    manifest = json.loads(b"".join(response.streaming_content))
    assert manifest["name"] == "CampKit"
    assert manifest["short_name"] == "CampKit"
    assert manifest["start_url"] == "/"
    assert manifest["scope"] == "/"
    assert manifest["display"] == "standalone"
    assert manifest["theme_color"]
    assert manifest["background_color"]
    icons = {icon["sizes"]: icon for icon in manifest["icons"]}
    for size in ("192x192", "512x512"):
        assert size in icons
    for icon in manifest["icons"]:
        asset_path = icon["src"].removeprefix("/static/")
        asset_file = finders.find(asset_path)
        assert asset_file is not None
        image = Path(asset_file).read_bytes()
        assert image[:8] == b"\x89PNG\r\n\x1a\n"
        dimensions = (int.from_bytes(image[16:20], "big"), int.from_bytes(image[20:24], "big"))
        width, height = map(int, icon["sizes"].split("x"))
        assert dimensions == (width, height)
    touch_file = Path(finders.find("pwa/apple-touch-icon.png"))
    touch = touch_file.read_bytes()
    assert touch[:8] == b"\x89PNG\r\n\x1a\n"
    assert int.from_bytes(touch[16:20], "big") == 180
    assert int.from_bytes(touch[20:24], "big") == 180


@pytest.mark.django_db
def test_pwa_shell_registration_meta_and_ios_install_docs(client, owner):
    client.force_login(owner)
    html = client.get("/").content.decode()
    assert '<link rel="manifest" href="/manifest.webmanifest">' in html
    assert '<link rel="apple-touch-icon" sizes="180x180" href="/static/pwa/apple-touch-icon.png">' in html
    assert 'name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"' in html
    assert 'name="theme-color" content="#244b3a"' in html
    assert 'name="apple-mobile-web-app-capable" content="yes"' in html
    javascript = (settings.BASE_DIR / "static/js/campkit.js").read_text()
    assert "serviceWorker.register('/service-worker.js'" in javascript
    readme = (Path(settings.BASE_DIR) / "README.md").read_text()
    assert "Safari" in readme and "Share" in readme and "Add to Home Screen" in readme


def test_root_service_worker_never_runtime_caches_authenticated_or_api_responses(client):
    response = client.get("/service-worker.js")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/javascript"
    assert response["Service-Worker-Allowed"] == "/"
    source = b"".join(response.streaming_content).decode()
    assert "addEventListener('fetch'" in source or 'addEventListener("fetch"' in source
    assert "event.respondWith(fetch(request, { cache: 'no-store' }))" in source
    assert "cache: 'no-store'" in source
    assert "caches.open" not in source
    assert "cache.put" not in source
    assert "/api/" not in source
