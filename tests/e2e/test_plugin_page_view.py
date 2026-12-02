"""Playwright test for a plugin's own page in the Programmer.

A plugin declares a view whose ``renderer`` is ``page``, and the IDE shows
the file it names, from the plugin's folder, in a frame that fills the view.
On a system with a Programmer password the page reaches the plugin's own
routes with the token the IDE hands it, follows the plugin's own state and
the IDE's theme, and the IDE asks before leaving while the page says it has
unsaved changes.

Boots a real ``openavc.main`` subprocess (the ``server_factory`` fixture in
conftest) and drives a real Chromium. An invented plugin ("Acme Widget").
"""

from __future__ import annotations

import secrets

from playwright.sync_api import Page, expect

EXPECT_TIMEOUT = 15_000
PLUGIN_ID = "e2e_acme_widget"
VIEW = "Widget Designer"

PLUGIN_SOURCE = f'''\
"""An invented plugin with a page of its own."""

from fastapi import APIRouter


class AcmeWidgetPlugin:
    PLUGIN_INFO = {{
        "id": "{PLUGIN_ID}",
        "name": "Acme Widget",
        "version": "1.0.0",
        "author": "OpenAVC",
        "description": "Draws its own page in the Programmer.",
        "category": "utility",
        "license": "MIT",
        "platforms": ["all"],
        "capabilities": ["state_write", "http_endpoints"],
    }}
    EXTENSIONS = {{
        "views": [{{
            "id": "designer",
            "label": "{VIEW}",
            "renderer": "page",
            "page": "ui/designer.html",
            "sandbox_permissions": ["allow-same-origin"],
            "ext_auth": True,
        }}],
    }}

    async def start(self, api):
        self.api = api
        self.level = 3
        await api.state_set("level", self.level)
        router = APIRouter()

        @router.get("/design")
        async def design():
            return {{"name": "Hall design"}}

        @router.post("/raise")
        async def raise_level():
            self.level += 1
            await api.state_set("level", self.level)
            return {{"level": self.level}}

        api.register_router(router)

    async def stop(self):
        pass
'''

PAGE_SOURCE = '''\
<!doctype html>
<html>
<body>
  <p id="scheme"></p>
  <p id="accent"></p>
  <p id="level"></p>
  <p id="design"></p>
  <p id="refused"></p>
  <input id="name" aria-label="Design name">
  <button id="save">Save design</button>
  <button id="raise">Raise level</button>
  <button id="devices">Open Devices</button>
  <script>
    const EXT = location.pathname.replace(/\\/files\\/.*$/, '/ext');
    const show = (id, text) => { document.getElementById(id).textContent = text; };
    let token;

    function theme(msg) {
      show('scheme', 'scheme: ' + msg.scheme);
      show('accent', 'accent: ' + msg.theme['--accent']);
    }

    async function ask(path, method, withToken) {
      const headers = withToken && token ? { 'x-openavc-plugin-token': token } : {};
      const res = await fetch(EXT + path, { method, headers });
      return res.ok ? await res.json() : { status: res.status };
    }

    window.addEventListener('message', async (event) => {
      const msg = event.data;
      if (msg.type === 'openavc:init') {
        token = msg.ext_token;
        theme(msg);
        show('level', 'level: ' + msg.state['plugin.e2e_acme_widget.level']);
        show('refused', 'without the token: ' + (await ask('/design', 'GET', false)).status);
        show('design', 'design: ' + (await ask('/design', 'GET', true)).name);
      }
      if (msg.type === 'openavc:theme') theme(msg);
      if (msg.type === 'openavc:state' && msg.key === 'plugin.e2e_acme_widget.level') {
        show('level', 'level: ' + msg.value);
      }
    });

    const unsaved = (value) => parent.postMessage({ type: 'openavc:unsaved', unsaved: value }, '*');
    document.getElementById('name').addEventListener('input', () => unsaved(true));
    document.getElementById('save').addEventListener('click', () => unsaved(false));
    document.getElementById('raise').addEventListener('click', () => ask('/raise', 'POST', true));
    document.getElementById('devices').addEventListener('click', () => {
      parent.postMessage({ type: 'openavc:navigate', view: 'devices' }, '*');
    });
  </script>
</body>
</html>
'''


def _signed_in(server_factory, page: Page):
    password = secrets.token_urlsafe(24)
    handle = server_factory(
        env={
            "OPENAVC_PROGRAMMER_USERNAME": "admin",
            "OPENAVC_PROGRAMMER_PASSWORD": password,
            "OPENAVC_ALLOW_ANONYMOUS": "false",
        },
        project_overrides={"plugins": {PLUGIN_ID: {"enabled": True, "config": {}}}},
        plugins={PLUGIN_ID: {
            f"{PLUGIN_ID}_plugin.py": PLUGIN_SOURCE,
            "ui/designer.html": PAGE_SOURCE,
        }},
    )
    page.set_default_timeout(EXPECT_TIMEOUT)
    page.goto(handle.base_url + "/programmer/", wait_until="domcontentloaded")
    page.get_by_label("Username").fill("admin")
    page.get_by_label("Password").fill(password)
    page.get_by_role("button", name="Sign In", exact=True).click()
    return handle


def _open_the_page(page: Page):
    page.locator(f'button[aria-label="{VIEW}"]').click()
    frame = page.frame_locator(f'iframe[title="{VIEW}"]')
    expect(frame.locator("#design")).to_have_text("design: Hall design")
    return frame


def test_a_plugins_page_reaches_its_own_routes_and_follows_its_state_and_the_theme(
    server_factory, page: Page,
):
    _signed_in(server_factory, page)
    frame = _open_the_page(page)

    # Its file, in a frame granted what the view asked for, filling the view.
    host = page.locator(f'iframe[title="{VIEW}"]')
    assert host.get_attribute("src").endswith(f"/api/plugins/{PLUGIN_ID}/files/ui/designer.html")
    assert host.get_attribute("sandbox") == "allow-scripts allow-same-origin"
    box, view = host.bounding_box(), page.viewport_size
    assert box["width"] > view["width"] * 0.9 and box["height"] > view["height"] * 0.8

    # The plugin's own routes take the token the IDE handed over, and
    # nothing without it: the frame cannot send the IDE's own sign-in.
    expect(frame.locator("#refused")).to_have_text("without the token: 401")

    # The plugin's own state, at the start and as it changes.
    expect(frame.locator("#level")).to_have_text("level: 3")
    frame.locator("#raise").click()
    expect(frame.locator("#level")).to_have_text("level: 4")

    # The IDE's theme, at the start and as it changes.
    expect(frame.locator("#scheme")).to_have_text("scheme: dark")
    dark = frame.locator("#accent").text_content()
    page.evaluate("document.documentElement.dataset.theme = 'light'")
    expect(frame.locator("#scheme")).to_have_text("scheme: light")
    expect(frame.locator("#accent")).not_to_have_text(dark)


def test_the_ide_asks_before_leaving_a_page_with_unsaved_changes(server_factory, page: Page):
    _signed_in(server_factory, page)
    frame = _open_the_page(page)

    # Nothing unsaved: the page's own link opens another view at once.
    frame.locator("#devices").click()
    expect(page.locator('button[aria-label="Devices"][aria-current="page"]')).to_be_visible()

    frame = _open_the_page(page)
    frame.locator("#name").fill("Hall")
    page.locator('button[aria-label="Devices"]').click()
    dialog = page.get_by_role("alertdialog")
    expect(dialog.get_by_text(f"Leave {VIEW}?")).to_be_visible()
    dialog.get_by_role("button", name="Stay").click()
    expect(frame.locator("#name")).to_have_value("Hall")

    # Saved in the page: nothing to ask about.
    frame.locator("#save").click()
    page.locator('button[aria-label="Devices"]').click()
    expect(page.get_by_role("alertdialog")).to_have_count(0)
    expect(page.locator('button[aria-label="Devices"][aria-current="page"]')).to_be_visible()

    frame = _open_the_page(page)
    frame.locator("#name").fill("Hall")
    page.locator('button[aria-label="Devices"]').click()
    page.get_by_role("alertdialog").get_by_role("button", name="Discard & Leave").click()
    expect(page.locator('button[aria-label="Devices"][aria-current="page"]')).to_be_visible()
    expect(page.locator(f'iframe[title="{VIEW}"]')).to_have_count(0)
