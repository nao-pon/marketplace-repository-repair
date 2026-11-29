"""Exercise the app's browser flow and simulated Supervisor lifecycle."""

from contextlib import nullcontext
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import stat
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

from marketplace_repair import app


class BrowserRepairTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        config = Path(temp.name)
        (config / ".storage").mkdir()
        self.path = config / ".storage" / app.STORE_KEY
        self.common = self.path.with_name("marketplace.common")
        self.backup = self.path.with_name(self.path.name + ".before-repository-repair")
        self.recovery = config / "core-restart-pending"
        self.marketplace_recovery = config / "marketplace-resume-pending"
        manifest = config / "custom_components" / "alarmdotcom" / "manifest.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text('{"domain":"alarmdotcom"}', encoding="utf-8")
        self.registry = config / ".storage" / "core.entity_registry"
        self.registry.write_bytes(b"unchanged registry")
        old, new = app.ALARM_DOT_COM_REPOS
        self.document = {
            "key": app.STORE_KEY, "version": 1, "data": {
                "100": {"full_name": old, "category": "integration",
                        "domain": "alarmdotcom", "installed": True},
                "200": {"full_name": new, "category": "integration", "domain": "alarmdotcom"},
            }
        }
        self.original = json.dumps(self.document).encode()
        self.path.write_bytes(self.original)
        self.common_original = b'{"key":"marketplace.common","version":1,"data":{"custom_repositories":["999"]}}'
        self.common.write_bytes(self.common_original)
        self.state = app.AppState()
        self.calls = []
        self.custom_catalog_ids = set()
        self.patch = patch.multiple(
            app, CONFIG=config, RECOVERY_FILE=self.recovery,
            MARKETPLACE_RECOVERY_FILE=self.marketplace_recovery,
            INGRESS_PEER="127.0.0.1", STATE=self.state, supervisor=self.supervisor,
            marketplace_catalog=self.catalog,
            active_marketplace_entry=lambda: "marketplace-entry", set_marketplace_enabled=self.set_marketplace_enabled,
        )
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        worker = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01})
        worker.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/"
        self.addCleanup(self.server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)

    def supervisor(self, action):
        self.calls.append(action)

    def set_marketplace_enabled(self, entry_id, *, enabled):
        self.assertEqual(entry_id, "marketplace-entry")
        self.assertEqual(self.marketplace_recovery.read_text(encoding="utf-8"), entry_id)
        self.calls.append("resume-marketplace" if enabled else "pause-marketplace")

    def catalog(self):
        return {
            repo_id: {
                **record, "installed": record.get("installed", False),
                "custom": repo_id in self.custom_catalog_ids,
            }
            for repo_id, record in self.document["data"].items()
        }

    def request(self, **fields):
        data = urlencode(fields, doseq=True).encode() if fields else None
        try:
            with urlopen(self.url, data=data, timeout=2) as response:
                return response.status, response.read().decode()
        except HTTPError as error:
            with error:
                return error.code, error.read().decode()

    def raw_request(self, path="/", *, fields=None, **headers):
        method = "POST" if fields is not None else "GET"
        if fields is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=2)
        try:
            connection.request(method, path, urlencode(fields, doseq=True) if fields is not None else None, headers)
            response = connection.getresponse()
            return response.status, response.getheader("Location"), response.read().decode()
        finally:
            connection.close()

    def oauth_start(self, preview, *, browser_location=None, **headers):
        fields = {
            "action": "apply", "csrf": self.state.csrf, "preview": preview,
            "backup": "yes", "automatic": "yes",
        }
        if browser_location is not None:
            fields["browser_location"] = browser_location
        return self.raw_request(fields=fields, **headers)

    def backups(self):
        return list(self.path.parent.glob(self.backup.name + "-*"))

    def common_backups(self):
        return list(self.path.parent.glob(self.common.name + ".before-repository-repair-*"))

    def write_profile(self, user_id, language):
        key = f"frontend.user_data_{user_id}"
        path = self.path.with_name(key)
        path.write_text(json.dumps({
            "key": key, "version": 1, "minor_version": 1,
            "data": {"language": {"language": language}},
        }), encoding="utf-8")
        return path

    def preview(self, action="alarm"):
        status, body = self.request(action=action, csrf=self.state.csrf)
        self.assertEqual(status, 200)
        self.assertIn("Review the repair", body)
        self.assertIn("pyalarmdotcom/alarmdotcom", body)
        return self.state.preview_id

    def wait_for_repair(self):
        deadline = monotonic() + 2
        while self.state.busy and monotonic() < deadline:
            sleep(0.01)
        self.assertFalse(self.state.busy, "Repair did not finish")

    def preview_switch(self, target=None, domain="alarmdotcom"):
        return self.preview_batch({domain: target or app.ALARM_DOT_COM_REPOS[1]})

    def request_batch(self, selections):
        return self.request(
            action="switch", csrf=self.state.csrf,
            **{f"target.{domain}": target for domain, target in selections.items()},
        )

    def preview_batch(self, selections):
        status, body = self.request_batch(selections)
        self.assertEqual(status, 200, body)
        self.assertIn("Review the repository switch", body)
        return self.state.preview_id, body

    def add_integration(self, domain, source_id="300", target_id="400", *, conflict=False):
        manifest = self.path.parent.parent / "custom_components" / domain / "manifest.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({"domain": domain, "version": "1.0"}), encoding="utf-8")
        for repo_id, owner, installed in ((source_id, "old", True), (target_id, "new", conflict)):
            self.document["data"][repo_id] = {
                "full_name": f"{owner}/{domain}", "category": "integration",
                "domain": domain, "installed": installed,
            }
        self.path.write_text(json.dumps(self.document), encoding="utf-8")
        return manifest

    def apply_switch(self, preview):
        status, body = self.request(action="apply", csrf=self.state.csrf, preview=preview, backup="yes")
        self.assertEqual(status, 202, body)
        self.wait_for_repair()
        return self.request()[1]

    def test_discovery_landing_page_is_read_only_and_refresh_rereads_storage(self):
        self.document["data"]["100"].update(version_installed="1.0", installed_commit="<stored-commit>")
        current = json.dumps(self.document).encode()
        self.path.write_bytes(current)
        manifest = self.path.parent.parent / "custom_components" / "alarmdotcom" / "manifest.json"
        original_manifest = manifest.read_bytes()
        status, body = self.request()

        self.assertEqual(status, 200)
        self.assertLess(body.index("Switch integration repositories"), body.index("<h3>Alarm.com</h3>"))
        self.assertIn('href="./">Refresh</a>', body)
        self.assertIn("Ready to switch", body)
        self.assertIn("Registered as installed in Marketplace", body)
        self.assertIn("Not registered as installed in Marketplace", body)
        self.assertIn("Integration directory: Present", body)
        self.assertIn("Manifest domain: <code>alarmdotcom</code>", body)
        self.assertIn("Manifest version: Not available", body)
        self.assertIn("Installed version: <code>1.0</code>", body)
        self.assertIn("Installed commit: <code>&lt;stored-commit&gt;</code>", body)
        self.assertIn('name="target.alarmdotcom" value="" checked', body)
        self.assertIn('name="target.alarmdotcom" value="ibasebcast/ha-alarmdotcom">', body)
        self.assertEqual(self.path.read_bytes(), current)

        self.document["data"]["200"]["installed"] = True
        self.document["data"]["300"] = {"full_name": "missing/domain", "category": "integration"}
        updated = json.dumps(self.document).encode()
        self.path.write_bytes(updated)
        status, body = self.request()

        self.assertEqual(status, 200)
        self.assertIn("<strong>Ownership conflict</strong>", body)
        self.assertIn("Ownership conflict: Yes", body)
        self.assertIn("Switch eligibility: Requires an explicit choice", body)
        self.assertNotIn('name="target.alarmdotcom" value="" checked', body)
        self.assertIn("Integration records without a valid domain: 1", body)
        self.assertEqual(self.path.read_bytes(), updated)
        self.assertEqual(manifest.read_bytes(), original_manifest)
        self.assertEqual(self.registry.read_bytes(), b"unchanged registry")
        self.assertEqual(self.calls, [])
        self.assertEqual(self.backups(), [])
        self.assertFalse(self.recovery.exists())
        self.assertIsNone(self.state.pending)

    def test_alarm_com_is_first_only_when_maintained_repository_is_detected(self):
        self.add_integration("aaa")
        self.add_integration("zzz", "500", "600")
        status, body = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(
            re.findall(r"<h3>(.*?)</h3>", body),
            ["Alarm.com", "<code>aaa</code>", "<code>zzz</code>"],
        )
        self.assertNotIn('value="alarm"', body)
        self.assertNotIn('value="alarm_upstream"', body)

        del self.document["data"]["200"]
        self.path.write_text(json.dumps(self.document), encoding="utf-8")
        _, body = self.request()
        self.assertEqual(re.findall(r"<h3>(.*?)</h3>", body), ["<code>aaa</code>", "<code>zzz</code>"])

        self.document["data"]["200"] = {
            "full_name": "another/alarmdotcom", "category": "integration", "domain": "alarmdotcom",
        }
        self.path.write_text(json.dumps(self.document), encoding="utf-8")
        _, body = self.request()
        self.assertEqual(
            re.findall(r"<h3>(.*?)</h3>", body),
            ["<code>aaa</code>", "<code>alarmdotcom</code>", "<code>zzz</code>"],
        )

    def test_discovery_storage_errors_leave_the_manual_repair_controls_visible(self):
        self.path.write_text('{"version":1,"version":1}', encoding="utf-8")
        status, body = self.request()
        self.assertEqual(status, 200)
        self.assertIn("Could not check Marketplace repositories. Duplicate JSON key: version", body)
        self.assertNotIn("<h3>Alarm.com</h3>", body)
        self.assertIn("<summary>Manual repository repair</summary>", body)
        self.assertEqual(self.calls, [])

    def test_discovery_links_only_use_valid_marketplace_ids(self):
        self.document["data"]["//other.example/repository"] = self.document["data"].pop("200")
        self.path.write_text(json.dumps(self.document), encoding="utf-8")
        status, body = self.request()
        self.assertEqual(status, 200)
        self.assertIn("<code>ibasebcast/ha-alarmdotcom</code>", body)
        links = re.findall(r'href="(/marketplace/repository/[^"]+)"', body)
        self.assertEqual(links, ["/marketplace/repository/100"])

    def test_display_language_falls_back_to_browser_and_can_be_overridden(self):
        japanese = Request(self.url, headers={"Accept-Language": "fr, ja-JP;q=0.9, en;q=0.6"})
        with urlopen(japanese, timeout=2) as response:
            self.assertEqual(response.headers["Content-Language"], "ja")
            body = response.read().decode()
        self.assertIn('<html lang="ja">', body)
        self.assertIn("統合リポジトリの切り替え", body)
        self.assertIn('data-plural="{count} 件の統合を選択中"', body)
        self.assertIn("0 件の統合を選択中", body)
        self.assertIn("変更をプレビュー", body)

        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=2)
        try:
            connection.request("GET", "/language?lang=en", headers={
                "X-Ingress-Path": "/api/hassio_ingress/fixture", "X-Forwarded-Proto": "https",
            })
            response = connection.getresponse()
            self.assertEqual(response.status, 303)
            self.assertEqual(response.getheader("Location"), "./")
            preference = response.getheader("Set-Cookie")
            self.assertIn("Path=/api/hassio_ingress/fixture/", preference)
            self.assertIn("SameSite=Lax", preference)
            self.assertIn("Secure", preference)
            self.assertIn("HttpOnly", preference)
        finally:
            connection.close()
        _, _, overridden = self.raw_request(**{
            "Cookie": preference.split(";", 1)[0], "Accept-Language": "ja",
        })
        self.assertIn('<html lang="en">', overridden)
        self.assertIn("Switch integration repositories", overridden)
        self.assertEqual(self.raw_request("/language?lang=unsupported")[0], 400)

    def test_home_assistant_language_wins_over_browser_and_app_cookie(self):
        japanese_user = "a" * 32
        french_user = "b" * 32
        self.write_profile(japanese_user, "ja-JP")
        self.write_profile(french_user, "fr")
        headers = {"X-Remote-User-Id": japanese_user, "Accept-Language": "en",
                   "Cookie": "marketplace_repair_language=en"}
        status, _, body = self.raw_request(**headers)
        self.assertEqual(status, 200)
        self.assertIn('<html lang="ja">', body)
        self.assertIn("統合リポジトリの切り替え", body)
        self.assertNotIn('class="languages"', body)

        headers.update({"X-Remote-User-Id": french_user, "Accept-Language": "ja",
                        "Cookie": "marketplace_repair_language=ja"})
        status, _, body = self.raw_request(**headers)
        self.assertEqual(status, 200)
        self.assertIn('<html lang="en">', body)
        self.assertNotIn('class="languages"', body)

        self.write_profile(french_user, "ja")
        _, _, body = self.raw_request(**headers)
        self.assertIn('<html lang="ja">', body)

    def test_invalid_or_unavailable_home_assistant_profile_uses_browser_language(self):
        user_id = "a" * 32
        self.write_profile(user_id, ["en"])
        broken_user = "b" * 32
        self.path.with_name(f"frontend.user_data_{broken_user}").write_bytes(b"{invalid json")
        for header in (user_id, broken_user, "c" * 32, "../profile"):
            with self.subTest(header=header):
                status, _, body = self.raw_request(**{
                    "X-Remote-User-Id": header, "Accept-Language": "ja",
                })
                self.assertEqual(status, 200)
                self.assertIn('<html lang="ja">', body)
                self.assertIn('class="languages"', body)

    def test_japanese_preview_result_and_installation_errors_use_same_language(self):
        user_id = "a" * 32
        self.write_profile(user_id, "ja")
        japanese = {"X-Remote-User-Id": user_id, "Accept-Language": "en"}
        target = app.ALARM_DOT_COM_REPOS[1]
        fields = {"action": "switch", "csrf": self.state.csrf, "target.alarmdotcom": target}
        status, _, body = self.raw_request(fields=fields, **japanese)
        self.assertEqual(status, 200)
        self.assertIn("リポジトリの切り替えを確認", body)
        self.assertIn("1 件の統合を選択中", body)
        self.assertIn("Home Assistant の完全バックアップを作成しました", body)
        self.assertIn("変更を適用", body)
        self.assertIn("選択したリポジトリを自動でインストールする", body)
        self.assertIn("すべての候補が Marketplace で未インストール扱いになります", body)
        self.assertIn('href="/marketplace/repository/200"', body)
        self.assertIn(f"<code>{target}</code>", body)

        code, _, _ = self.raw_request(fields={
            "action": "apply", "csrf": self.state.csrf,
            "preview": self.state.preview_id, "backup": "yes",
        }, **japanese)
        self.assertEqual(code, 202)
        self.wait_for_repair()
        _, _, localized = self.raw_request("/status", **japanese)
        notice = json.loads(localized)["notice"]
        self.assertIn("1 件の統合の切り替え準備が完了しました", notice)
        self.assertIn("alarmdotcom は、下の一覧から使いたいリポジトリを1つ開き", notice)
        self.assertIn("「インストール」", notice)
        self.assertIn("バックアップを保存しました", notice)

        status, _, body = self.raw_request("/oauth-callback?unexpected=value", **japanese)
        self.assertEqual(status, 400)
        self.assertIn("Home Assistant からの認可応答が無効です", body)

    def test_manual_repository_preview_remains_available(self):
        old, new = app.ALARM_DOT_COM_REPOS
        status, body = self.request(action="preview", csrf=self.state.csrf, old=old, new=new)
        self.assertEqual(status, 200)
        self.assertIn("Review the repair", body)
        self.assertEqual(self.state.pending.new_repo, new)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_switch_and_manual_preview_support_a_hyphenated_domain(self):
        domain = "rad-afval"
        manifest = self.add_integration(domain)
        original_manifest = manifest.read_bytes()
        original_store = self.path.read_bytes()
        status, landing = self.request()
        self.assertEqual(status, 200)
        self.assertIn('<h3><code>rad-afval</code></h3>', landing)
        self.assertIn('name="target.rad-afval" value="new/rad-afval"', landing)
        self.assertNotIn("Integration records without a valid domain", landing)

        status, body = self.request(action="preview", csrf=self.state.csrf, old="old/rad-afval", new="new/rad-afval")
        self.assertEqual(status, 200)
        self.assertIn("Integration <code>rad-afval</code>", body)

        preview, body = self.preview_switch(target="new/rad-afval", domain=domain)
        self.assertIn("<h3><code>rad-afval</code></h3>", body)
        self.assertEqual(self.path.read_bytes(), original_store)
        self.assertEqual(self.calls, [])
        self.assertIn("Switch preparation complete for 1 integration", self.apply_switch(preview))
        actual = json.loads(self.path.read_bytes())["data"]
        self.assertNotIn("installed", actual["300"])
        self.assertEqual(actual["400"], self.document["data"]["400"])
        self.assertEqual([path.read_bytes() for path in self.backups()], [original_store])
        self.assertEqual(manifest.read_bytes(), original_manifest)
        self.assertEqual(self.calls, ["pause-marketplace", "resume-marketplace"])

    def test_single_switch_keeps_uncataloged_candidates_and_downloads_via_marketplace(self):
        self.custom_catalog_ids.update(("100", "200"))
        self.document["data"]["100"].update(installed_commit="old", version_installed="1.0")
        self.path.write_text(json.dumps(self.document), encoding="utf-8")
        original = self.path.read_bytes()
        preview, body = self.preview_switch()
        self.assertIn("ID <code>100</code>", body)
        self.assertIn("ID <code>200</code>", body)
        self.assertIn("custom_repositories", body)
        self.assertIn("<strong>Install</strong>", body)
        self.assertIn("<strong>Add from link</strong>", body)
        self.assertIn("timestamped backups", body)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.common.read_bytes(), self.common_original)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.common_backups(), [])
        self.assertEqual(self.backups(), [])

        body = self.apply_switch(preview)
        self.assertIn("For alarmdotcom, open one of the repositories in the list below and choose Install", body)
        self.assertIn("<strong>Ownership missing</strong>", body)
        self.assertIn("Choose one of the repositories below and select Install in Marketplace.", body)
        for repo_id in ("100", "200"):
            self.assertIn(f'href="/marketplace/repository/{repo_id}" target="_blank" rel="noopener noreferrer"', body)
        self.assertEqual(self.calls, ["pause-marketplace", "resume-marketplace"])
        self.assertEqual([path.read_bytes() for path in self.backups()], [original])
        self.assertEqual([path.read_bytes() for path in self.common_backups()], [self.common_original])
        actual = json.loads(self.path.read_bytes())["data"]
        self.assertEqual(actual["100"], {"full_name": app.ALARM_DOT_COM_REPOS[0], "category": "integration", "domain": "alarmdotcom"})
        self.assertEqual(actual["200"], self.document["data"]["200"])
        self.assertCountEqual(json.loads(self.common.read_bytes())["data"]["custom_repositories"], ["999", "100", "200"])
        self.assertEqual(self.registry.read_bytes(), b"unchanged registry")
        self.assertFalse(self.recovery.exists())

    def test_switch_conflict_releases_multiple_owners_and_keeps_target_metadata(self):
        self.custom_catalog_ids.add("100")
        self.common.write_bytes(self.common_original.replace(b'"999"', b'"999","100"'))
        common_original = self.common.read_bytes()
        target = self.document["data"]["200"]
        target.update(installed=True, installed_commit="target", version_installed="2.0")
        self.document["data"]["300"] = {
            "full_name": "third/alarm", "category": "integration", "domain": "alarmdotcom", "installed": True,
        }
        self.path.write_text(json.dumps(self.document), encoding="utf-8")
        preview, body = self.preview_switch()
        self.assertIn("<strong>Update</strong>", body)
        self.assertIn("stays registered as installed", body)
        self.assertIn("<code>third/alarm</code>", body)
        self.assertNotIn("custom_repositories", body)

        self.assertIn("choose Update", self.apply_switch(preview))
        actual = json.loads(self.path.read_bytes())["data"]
        self.assertEqual(actual["200"], target)
        self.assertNotIn("installed", actual["100"])
        self.assertNotIn("installed", actual["300"])
        self.assertEqual(self.common.read_bytes(), common_original)
        self.assertEqual(self.common_backups(), [])

    def test_switch_refuses_wrong_domain_noop_and_duplicate_form_values(self):
        self.document["data"]["300"] = {
            "full_name": "outside/repo", "category": "integration", "domain": "outside",
        }
        self.path.write_text(json.dumps(self.document), encoding="utf-8")
        for target in ("outside/repo", app.ALARM_DOT_COM_REPOS[0],
                       [app.ALARM_DOT_COM_REPOS[0], app.ALARM_DOT_COM_REPOS[1]]):
            with self.subTest(target=target):
                self.assertEqual(self.request_batch({"alarmdotcom": target})[0], 400)
        for domain in ("../alarmdotcom", "nested/domain", r"nested\domain"):
            with self.subTest(domain=domain):
                status, body = self.request_batch({domain: app.ALARM_DOT_COM_REPOS[1]})
                self.assertEqual(status, 400)
                self.assertIn("Choose a valid integration and repository", body)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.backups(), [])

    def test_switch_cancel_invalidates_the_preview(self):
        preview, _ = self.preview_switch()
        status, body = self.request(action="cancel", csrf=self.state.csrf, preview=preview)
        self.assertEqual(status, 200)
        self.assertIn("Preview cancelled", body)
        self.assertEqual(self.request(action="apply", csrf=self.state.csrf, preview=preview, backup="yes")[0], 400)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(self.common.read_bytes(), self.common_original)

    def test_switch_refuses_an_unconfirmed_catalog_candidate(self):
        catalog = self.catalog()
        catalog.pop("100")
        with patch.object(app, "marketplace_catalog", return_value=catalog):
            status, body = self.request_batch({"alarmdotcom": app.ALARM_DOT_COM_REPOS[1]})
        self.assertEqual(status, 400)
        self.assertIn("could not confirm the catalog status", body)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.backups(), [])

    def test_switch_rejects_related_changes_before_pausing_marketplace(self):
        preview, _ = self.preview_switch()
        self.document["data"]["100"]["version_installed"] = "changed"
        self.path.write_text(json.dumps(self.document), encoding="utf-8")
        self.assertIn("changed after the preview", self.apply_switch(preview))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.backups(), [])

    def test_switch_leaves_core_untouched_if_unavailable_before_apply(self):
        preview, _ = self.preview_switch()
        with patch.object(app, "marketplace_catalog", side_effect=ValueError("Core is offline.")):
            self.assertIn("Core is offline", self.apply_switch(preview))
        self.assertEqual(self.calls, [])
        self.assertFalse(self.recovery.exists())
        self.assertEqual(self.backups(), [])

    def test_switch_rejects_a_catalog_change_after_the_preview(self):
        preview, _ = self.preview_switch()
        self.custom_catalog_ids.add("100")
        self.assertIn("changed after the preview", self.apply_switch(preview))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.common.read_bytes(), self.common_original)

    def test_switch_resumes_marketplace_when_related_data_changes_while_stopping(self):
        preview, _ = self.preview_switch()

        def pause_and_change(entry_id, *, enabled):
            self.set_marketplace_enabled(entry_id, enabled=enabled)
            if not enabled:
                self.common.write_bytes(self.common_original.replace(b'"999"', b'"999","100"'))

        with patch.object(app, "set_marketplace_enabled", side_effect=pause_and_change):
            self.assertIn("changed while Marketplace was stopping", self.apply_switch(preview))
        self.assertEqual(self.calls, ["pause-marketplace", "resume-marketplace"])
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(self.backups(), [])

    def test_switch_preserves_unrelated_changes_while_marketplace_stops(self):
        self.custom_catalog_ids.add("100")
        preview, _ = self.preview_switch()

        def pause_and_change(entry_id, *, enabled):
            self.set_marketplace_enabled(entry_id, enabled=enabled)
            if not enabled:
                self.common.write_bytes(self.common_original.replace(b'"999"', b'"999","888"'))
                self.document["data"]["100"]["last_fetched"] = 123456.0
                self.document["data"]["200"]["downloads"] = 42
                self.document["data"]["300"] = {
                    "full_name": "unrelated/repo", "category": "integration", "domain": "another",
                }
                self.path.write_text(json.dumps(self.document), encoding="utf-8")

        with patch.object(app, "set_marketplace_enabled", side_effect=pause_and_change):
            self.assertIn("Switch preparation complete", self.apply_switch(preview))
        self.assertCountEqual(json.loads(self.common.read_bytes())["data"]["custom_repositories"], ["999", "888", "100"])
        actual = json.loads(self.path.read_bytes())["data"]
        self.assertEqual(actual["300"], self.document["data"]["300"])
        self.assertEqual(actual["100"]["last_fetched"], 123456.0)
        self.assertEqual(actual["200"]["downloads"], 42)
        self.assertEqual(self.calls, ["pause-marketplace", "resume-marketplace"])

    def test_batch_rolls_back_custom_registrations_if_repository_write_fails(self):
        self.add_integration("second", conflict=True)
        self.custom_catalog_ids.update(("100", "300"))
        self.common.chmod(0o640)
        original = self.path.read_bytes()
        preview, _ = self.preview_batch({"alarmdotcom": app.ALARM_DOT_COM_REPOS[1], "second": "new/second"})
        real_replace = os.replace

        def fail_repository_write(source, destination):
            if destination == self.path:
                raise OSError("Simulated repository write failure")
            real_replace(source, destination)

        with patch("repair.os.replace", side_effect=fail_repository_write):
            body = self.apply_switch(preview)
        self.assertIn("Simulated repository write failure", body)
        self.assertIn("original custom repository registrations were restored", body)
        self.assertEqual(self.calls, ["pause-marketplace", "resume-marketplace"])
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.common.read_bytes(), self.common_original)
        self.assertEqual([path.read_bytes() for path in self.backups()], [original])
        self.assertEqual([path.read_bytes() for path in self.common_backups()], [self.common_original])
        self.assertEqual(stat.S_IMODE(self.common.stat().st_mode), 0o640)
        self.assertEqual(list(self.common.parent.glob(".marketplace-rollback-*")), [])

    def test_switch_rejects_a_concurrent_storage_writer(self):
        preview, _ = self.preview_switch()
        with app.switch_lock(self.path.parent.parent):
            self.assertIn("Another Marketplace repair is in progress", self.apply_switch(preview))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.backups(), [])

    def test_switch_handles_marketplace_pause_and_resume_errors(self):
        for failing_enable in (False, True):
            with self.subTest(failing_enable=failing_enable):
                self.calls.clear()
                preview, _ = self.preview_switch()

                def fail_marketplace(entry_id, *, enabled):
                    self.set_marketplace_enabled(entry_id, enabled=enabled)
                    if enabled == failing_enable:
                        raise ValueError("Simulated Marketplace failure")

                with patch.object(app, "set_marketplace_enabled", side_effect=fail_marketplace):
                    body = self.apply_switch(preview)
                self.assertEqual(self.calls, ["pause-marketplace", "resume-marketplace"])
                self.assertIn("Simulated Marketplace failure", body)
                self.assertFalse(self.recovery.exists())
                if not failing_enable:
                    self.assertEqual(self.path.read_bytes(), self.original)
                    self.assertFalse(self.marketplace_recovery.exists())
                    self.assertEqual(self.backups(), [])
                else:
                    self.assertNotIn("installed", json.loads(self.path.read_bytes())["data"]["100"])
                    self.assertTrue(self.marketplace_recovery.exists())
                    self.assertIn("Marketplace could not be started again", body)
                    status, blocked = self.request_batch({"alarmdotcom": app.ALARM_DOT_COM_REPOS[1]})
                    self.assertEqual(status, 400)
                    self.assertIn("Marketplace recovery is pending", blocked)

    def test_switch_leaves_marketplace_untouched_if_it_was_already_disabled(self):
        preview, _ = self.preview_switch()
        with patch.object(app, "active_marketplace_entry", side_effect=ValueError("Enable Marketplace before applying.")):
            self.assertIn("Enable Marketplace before applying", self.apply_switch(preview))
        self.assertEqual(self.calls, [])
        self.assertFalse(self.marketplace_recovery.exists())
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_batch_saves_two_domains_once_and_preserves_an_unselected_domain(self):
        manifest = self.add_integration("second", conflict=True)
        self.add_integration("unselected", "500", "600")
        self.custom_catalog_ids.update(("100", "300"))
        original = self.path.read_bytes()
        manifest_original = manifest.read_bytes()
        with urlopen(self.url, timeout=2) as response:
            landing = response.read().decode()
            policy = response.headers["Content-Security-Policy"]
        self.assertIn(f"script-src 'sha256-{app.SCRIPT_HASH}'", policy)
        self.assertIn(f"<script>{app.SELECTION_SCRIPT}</script>", landing)
        self.assertIn("0 integrations selected", landing)
        self.assertIn('name="target.second" value="new/second"', landing)
        self.assertIn('name="target.unselected" value="" checked', landing)

        choices = {"second": "new/second", "alarmdotcom": app.ALARM_DOT_COM_REPOS[1], "unselected": ""}
        with patch.object(app, "marketplace_catalog", wraps=self.catalog) as catalog:
            preview, body = self.preview_batch(choices)
            self.assertIn("2 integrations selected", body)
            self.assertIn("Open it in Marketplace and choose <strong>Update</strong>", body)
            self.assertIn('href="/marketplace/repository/400"', body)
            self.assertIn("<strong>Install</strong>", body)
            self.assertIn("ID <code>100</code>", body)
            self.assertIn("ID <code>300</code>", body)
            self.assertNotIn("old/unselected", body)
            self.assertEqual(self.path.read_bytes(), original)
            self.assertEqual(self.common.read_bytes(), self.common_original)
            self.assertEqual(self.calls, [])
            self.assertEqual(self.backups(), [])
            body = self.apply_switch(preview)
        self.assertEqual(catalog.call_count, 2)
        self.assertEqual(self.calls, ["pause-marketplace", "resume-marketplace"])
        self.assertIn("Switch preparation complete for 2 integrations", body)
        self.assertIn("choose Update for new/second", body)
        self.assertIn("For alarmdotcom, open one of the repositories in the list below and choose Install", body)
        self.assertEqual([path.read_bytes() for path in self.backups()], [original])
        self.assertEqual([path.read_bytes() for path in self.common_backups()], [self.common_original])
        actual = json.loads(self.path.read_bytes())["data"]
        for identity in ("100", "300"):
            self.assertNotIn("installed", actual[identity])
        for identity in ("200", "400", "500", "600"):
            self.assertEqual(actual[identity], self.document["data"][identity])
        self.assertCountEqual(json.loads(self.common.read_bytes())["data"]["custom_repositories"], ["999", "100", "300"])
        self.assertEqual(manifest.read_bytes(), manifest_original)
        self.assertEqual(self.registry.read_bytes(), b"unchanged registry")
        self.assertFalse(self.recovery.exists())

    def test_batch_refuses_all_changes_when_one_selection_is_invalid(self):
        self.add_integration("second")
        original = self.path.read_bytes()
        status, body = self.request_batch({
            "alarmdotcom": app.ALARM_DOT_COM_REPOS[1], "second": app.ALARM_DOT_COM_REPOS[1],
        })
        self.assertEqual(status, 400)
        self.assertIn("must belong to the selected integration domain (second)", body)
        self.assertIsNone(self.state.pending)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.common.read_bytes(), self.common_original)
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.common_backups(), [])

    def test_batch_aborts_if_one_manifest_changes_while_marketplace_stops(self):
        manifest = self.add_integration("second")
        self.custom_catalog_ids.add("100")
        original = self.path.read_bytes()
        preview, _ = self.preview_batch({"alarmdotcom": app.ALARM_DOT_COM_REPOS[1], "second": "new/second"})

        def pause_and_change(entry_id, *, enabled):
            self.set_marketplace_enabled(entry_id, enabled=enabled)
            if not enabled:
                manifest.write_text('{"domain":"second","version":"2.0"}', encoding="utf-8")

        with patch.object(app, "set_marketplace_enabled", side_effect=pause_and_change):
            self.assertIn("changed while Marketplace was stopping", self.apply_switch(preview))
        self.assertEqual(self.calls, ["pause-marketplace", "resume-marketplace"])
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.common.read_bytes(), self.common_original)
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.common_backups(), [])

    def test_batch_refuses_no_changes_oversized_requests_and_too_many_targets(self):
        cases = (
            {"alarmdotcom": ""},
            {f"integration{i}": "owner/repo" for i in range(app.MAX_SWITCH_DOMAINS + 1)},
            {f"integration{i}": "" for i in range(app.SWITCH_FIELD_LIMIT)},
            {"alarmdotcom": "owner/" + "x" * app.SWITCH_BODY_LIMIT},
            {"../alarmdotcom": "owner/repo"},
        )
        for choices in cases:
            with self.subTest(count=len(choices)):
                self.assertEqual(self.request_batch(choices)[0], 400)
        self.assertIsNone(self.state.pending)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.backups(), [])

    def test_batch_rejects_a_second_web_repair_while_running(self):
        self.add_integration("second")
        preview, _ = self.preview_batch({"alarmdotcom": app.ALARM_DOT_COM_REPOS[1], "second": "new/second"})
        stopped = Event()
        release = Event()

        def slow_pause(entry_id, *, enabled):
            self.set_marketplace_enabled(entry_id, enabled=enabled)
            if not enabled:
                stopped.set()
                if not release.wait(2):
                    raise ValueError("Test could not resume the stop request")

        with patch.object(app, "set_marketplace_enabled", side_effect=slow_pause):
            try:
                self.assertEqual(
                    self.request(action="apply", csrf=self.state.csrf, preview=preview, backup="yes")[0], 202,
                )
                self.assertTrue(stopped.wait(1))
                self.assertEqual(self.request(action="alarm", csrf=self.state.csrf)[0], 409)
                with urlopen(self.url + "status", timeout=2) as response:
                    self.assertEqual(response.headers.get_content_type(), "application/json")
                    self.assertEqual(response.headers["Cache-Control"], "no-store")
                    self.assertEqual(json.load(response), {
                        "busy": True, "notice": "Pausing Marketplace to update its metadata.",
                    })
                _, busy_page = self.request()
                self.assertIn('id="repair-progress"', busy_page)
                self.assertIn('href="./">Check result', busy_page)
            finally:
                release.set()
                self.wait_for_repair()
        self.assertEqual(self.calls, ["pause-marketplace", "resume-marketplace"])
        self.assertEqual(len(self.backups()), 1)
        with urlopen(self.url + "status", timeout=2) as response:
            status = json.load(response)
        self.assertFalse(status["busy"])
        self.assertIn("Switch preparation complete for 2 integrations", status["notice"])

    def test_in_progress_status_obeys_ingress_and_only_accepts_get(self):
        self.assertEqual(self.raw_request("/status", fields={"csrf": self.state.csrf})[0], 404)
        with patch.object(app, "INGRESS_PEER", "172.30.32.2"):
            self.assertEqual(self.raw_request("/status")[0], 403)

    def test_automatic_batch_installs_after_marketplace_resumes_and_restarts_core_once(self):
        self.add_integration("second")
        preview, page = self.preview_batch({"alarmdotcom": app.ALARM_DOT_COM_REPOS[1], "second": "new/second"})
        self.assertIn('name="automatic" value="yes" aria-describedby="install-mode-help"', page)
        self.assertIn("Automatically install the selected repositories after switching", page)
        self.assertIn("If unchecked, use the Marketplace links in the results", page)
        self.assertIn("If checked, sign in to Home Assistant in a new tab", page)
        self.assertIn("no repository will be registered as installed", page)
        self.assertIn("Core restarts only if Marketplace reports", page)
        origin = "https://home.example:8443"
        headers = {"Origin": "null", "X-Ingress-Path": "/api/hassio_ingress/test_token",
                   "X-Forwarded-Host": "internal.home:8123", "X-Remote-User-Id": "admin"}
        status, redirect, body = self.oauth_start(
            preview, browser_location=origin + "/api/hassio_ingress/test_token/", **headers,
        )
        self.assertEqual(status, 200)
        self.assertIsNone(redirect)
        self.assertIn('target="_blank"', body)
        self.assertIn('rel="noopener noreferrer"', body)
        self.assertIn("Continue to Home Assistant", body)
        url = urlsplit(self.state.authorization.url)
        query = parse_qs(url.query)
        self.assertEqual((url.netloc, url.path), ("", "/auth/authorize"))
        self.assertEqual(query["client_id"], [origin + "/"])
        self.assertEqual(query["redirect_uri"], [origin + "/api/hassio_ingress/test_token/oauth-callback"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.backups(), [])

        def supervisor(action, *, method="POST"):
            self.calls.append(action)
            if action == "info":
                self.assertEqual(method, "GET")
                return {"ip_address": "172.30.32.1", "port": 8123, "ssl": False}

        def auth_post(endpoint, path, **fields):
            self.calls.append(path)
            self.assertEqual(endpoint.address, ("172.30.32.1", 8123))
            if path == "/auth/token":
                self.assertEqual(fields["code"], "fixture-code")
                self.assertEqual(fields["grant_type"], "authorization_code")
                self.assertTrue(fields["code_verifier"])
                return b'{"access_token":"fixture-access","refresh_token":"fixture-refresh"}'
            self.assertEqual(fields, {"token": "fixture-refresh"})
            return b""

        def check_admission(endpoint, token, user_id):
            self.assertEqual((token, user_id), ("fixture-access", "admin"))
            self.calls.append("admission")
            return nullcontext()

        def install(endpoint, token, user_id, changes):
            self.assertEqual((token, user_id), ("fixture-access", "admin"))
            for change in changes:
                self.calls.append(f"install {change.target_id}")
            actual = json.loads(self.path.read_bytes())["data"]
            self.assertNotIn("installed", actual["100"])
            self.assertNotIn("installed", actual["300"])
            return ("First target installed.", "Second target installed."), True

        callback = "/oauth-callback?" + urlencode({
            "code": "fixture-code", "state": query["state"][0], "storeToken": "true",
        })
        with (
            patch.object(app, "supervisor", side_effect=supervisor),
            patch.object(app, "install_socket", side_effect=check_admission),
            patch.object(app, "install_targets", side_effect=install),
            patch("marketplace_repair.installation.auth_post", side_effect=auth_post),
        ):
            self.assertEqual(self.raw_request(callback, **{"X-Remote-User-Id": "different"})[0], 400)
            accepted, location, _ = self.raw_request(callback, **headers)
            self.assertEqual((accepted, location), (303, "./"))
            self.wait_for_repair()
            self.assertEqual(self.raw_request(callback, **headers)[0], 400)

        self.assertEqual(self.calls, [
            "info", "/auth/token", "admission", "pause-marketplace", "resume-marketplace",
            "install 200", "install 400", "/auth/revoke", "restart",
        ])
        body = self.request()[1]
        self.assertIn("First target installed.", body)
        self.assertIn("Second target installed.", body)
        self.assertIn("Core restarted once to load the installed files", body)
        self.assertNotIn("fixture-access", body)
        self.assertNotIn('id="repair-progress"', body)
        self.assertFalse(self.recovery.exists())

    def test_automatic_install_does_not_restart_core_without_a_pending_restart(self):
        preview, _ = self.preview_switch()
        headers = {"Origin": "https://home.example", "X-Ingress-Path": "/api/hassio_ingress/test"}
        self.assertEqual(self.oauth_start(preview, **headers)[0], 200)
        state = self.state.authorization.state

        def supervisor(action, *, method):
            self.assertEqual((action, method), ("info", "GET"))
            return {"ip_address": "172.30.32.1", "port": 8123, "ssl": False}

        with (
            patch.object(app, "supervisor", side_effect=supervisor) as api,
            patch.object(app, "install_socket", return_value=nullcontext()),
            patch.object(app, "install_targets", return_value=(("Target installed.",), False)) as install,
            patch("marketplace_repair.installation.auth_post", side_effect=(
                b'{"access_token":"temporary","refresh_token":"refresh"}', b"",
            )),
        ):
            self.assertEqual(self.raw_request(f"/oauth-callback?code=example&state={state}")[0], 303)
            self.wait_for_repair()
        api.assert_called_once_with("info", method="GET")
        install.assert_called_once()
        self.assertEqual(self.calls, ["pause-marketplace", "resume-marketplace"])
        self.assertFalse(self.recovery.exists())
        self.assertFalse(self.marketplace_recovery.exists())
        self.assertIn("Target installed.", self.request()[1])

    def test_automatic_requires_real_ingress_and_valid_callback(self):
        preview, _ = self.preview_switch()
        self.assertEqual(self.oauth_start(preview)[0], 400)
        headers = {"Origin": "https://home.example", "X-Ingress-Path": "/api/hassio_ingress/test",
                   "X-Forwarded-Host": "home.example"}
        status, _, body = self.oauth_start(
            preview, browser_location="https://unrelated.example/api/hassio_ingress/test/", **headers,
        )
        self.assertEqual(status, 400)
        self.assertIn("origins did not match", body)
        self.assertEqual(self.oauth_start(preview, **headers)[0], 200)
        self.assertEqual(self.raw_request("/oauth-callback?code=example&state=wrong")[0], 400)
        state = self.state.authorization.state
        for suffix in ("&storeToken=false", "&storeToken=true&storeToken=true", "&unexpected=true"):
            with self.subTest(suffix=suffix):
                status, _, _ = self.raw_request(f"/oauth-callback?code=example&state={state}{suffix}")
                self.assertEqual(status, 400)
                self.assertFalse(self.state.busy)
        with patch.object(app, "monotonic", return_value=self.state.authorization.deadline):
            callback = f"/oauth-callback?code=example&state={state}"
            self.assertEqual(self.raw_request(callback)[0], 400)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_automatic_without_marketplace_warning_leaves_core_and_storage_alone(self):
        preview, _ = self.preview_switch()
        headers = {"Origin": "https://home.example", "X-Ingress-Path": "/api/hassio_ingress/test"}
        self.assertEqual(self.oauth_start(preview, **headers)[0], 200)
        state = self.state.authorization.state
        calls = []

        def auth_post(endpoint, path, **fields):
            calls.append(path)
            return b'{"access_token":"temporary","refresh_token":"refresh"}' if path == "/auth/token" else b""

        with (
            patch.object(app, "supervisor", return_value={"ip_address": "172.30.32.1", "port": 8123, "ssl": False}) as supervisor,
            patch("marketplace_repair.installation.auth_post", side_effect=auth_post),
            patch("marketplace_repair.installation.core_socket", return_value=nullcontext()),
            patch("marketplace_repair.installation.marketplace_info", return_value={"stage": "running", "warning_accepted": False}),
        ):
            self.assertEqual(self.raw_request(f"/oauth-callback?code=example&state={state}")[0], 303)
            self.wait_for_repair()
        self.assertEqual([call.args for call in supervisor.call_args_list], [("info",)])
        self.assertEqual(calls, ["/auth/token", "/auth/revoke"])
        self.assertIn("accept the Marketplace warning", self.request()[1])
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(self.backups(), [])

    def test_alarm_preset_preview_confirmation_pauses_and_resumes_marketplace(self):
        preview = self.preview()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.path.read_bytes(), self.original)
        status, body = self.request(action="apply", csrf=self.state.csrf, preview=preview, backup="yes")
        self.assertEqual(status, 202)
        self.assertIn("Repair started", body)
        self.wait_for_repair()
        self.assertEqual(self.calls, ["pause-marketplace", "resume-marketplace"])
        self.assertEqual([path.read_bytes() for path in self.backups()], [self.original])
        self.assertEqual(self.registry.read_bytes(), b"unchanged registry")
        self.assertFalse(self.recovery.exists())
        self.assertNotIn("installed", json.loads(self.path.read_bytes())["data"]["100"])
        self.assertIn("Repair complete", self.request()[1])

    def test_switches_back_with_an_existing_backup_and_keeps_both_snapshots(self):
        self.backup.write_bytes(b"legacy backup")
        preview = self.preview()
        self.assertEqual(self.request(action="apply", csrf=self.state.csrf, preview=preview, backup="yes")[0], 202)
        self.wait_for_repair()

        # Simulate Marketplace installing the maintained version after repair.
        current = json.loads(self.path.read_bytes())
        current["data"]["200"]["installed"] = True
        installed = json.dumps(current).encode()
        self.path.write_bytes(installed)

        preview = self.preview("alarm_upstream")
        self.assertEqual(self.state.pending.new_repo, "pyalarmdotcom/alarmdotcom")
        self.assertEqual(self.request(action="apply", csrf=self.state.csrf, preview=preview, backup="yes")[0], 202)
        self.wait_for_repair()

        self.assertEqual(self.calls, ["pause-marketplace", "resume-marketplace"] * 2)
        self.assertEqual(self.backup.read_bytes(), b"legacy backup")
        self.assertCountEqual([path.read_bytes() for path in self.backups()], [self.original, installed])
        self.assertNotIn("installed", json.loads(self.path.read_bytes())["data"]["200"])
        self.assertIn("choose Install for pyalarmdotcom/alarmdotcom", self.request()[1])

    def test_refuses_untrusted_peer_and_requests_without_confirmation(self):
        with patch.object(app, "INGRESS_PEER", "172.30.32.2"):
            self.assertEqual(self.request()[0], 403)
        preview = self.preview()
        self.assertEqual(self.request(action="apply", preview=preview, backup="yes")[0], 403)
        self.assertEqual(self.request(action="apply", csrf=self.state.csrf, preview=preview)[0], 400)
        self.assertEqual(self.request(action="apply", csrf=self.state.csrf, preview="old", backup="yes")[0], 400)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.backups(), [])

    def test_manual_repair_resumes_marketplace_if_storage_changes_while_stopping(self):
        def pause_and_change(entry_id, *, enabled):
            self.set_marketplace_enabled(entry_id, enabled=enabled)
            if not enabled:
                self.document["data"]["200"]["installed"] = True
                self.path.write_text(json.dumps(self.document), encoding="utf-8")

        with patch.object(app, "set_marketplace_enabled", side_effect=pause_and_change):
            preview = self.preview()
            self.request(action="apply", csrf=self.state.csrf, preview=preview, backup="yes")
            self.wait_for_repair()
        self.assertEqual(self.calls, ["pause-marketplace", "resume-marketplace"])
        self.assertIn("conflict changed while Marketplace was stopping", self.request()[1])
        self.assertEqual(self.backups(), [])
        self.assertEqual(json.loads(self.path.read_bytes()), self.document)

    def test_app_restart_recovers_core_when_start_was_interrupted(self):
        self.recovery.touch()
        self.state.resume_core()
        self.assertEqual(self.calls, ["start"])
        self.assertFalse(self.recovery.exists())
        self.assertIn("interrupted repair", self.request()[1])

    def test_app_restart_recovers_the_paused_marketplace_entry(self):
        self.marketplace_recovery.write_text("marketplace-entry", encoding="utf-8")
        self.state.resume_marketplace()
        self.assertEqual(self.calls, ["resume-marketplace"])
        self.assertFalse(self.marketplace_recovery.exists())
        self.assertFalse(self.recovery.exists())
        self.assertIn("Marketplace was started after an interrupted repair", self.request()[1])
        self.assertEqual(self.path.read_bytes(), self.original)
