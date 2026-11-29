"""Exercise read-only discovery with local Marketplace storage fixtures."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from marketplace_repair.discovery import Status, discover_integrations
from repair import STORE_KEY


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Path(temp.name)
        self.storage = self.config / ".storage" / STORE_KEY
        self.storage.parent.mkdir()
        self.records = {}
        self.document = {"key": STORE_KEY, "version": 1, "minor_version": 1, "data": self.records}

    def add_repo(self, name, domain="alexa_media", **fields):
        record = {"full_name": name, "category": "integration", "domain": domain, **fields}
        self.records[str(len(self.records))] = record
        return record

    def write_manifest(self, domain="alexa_media", raw=None):
        manifest = self.config / "custom_components" / domain / "manifest.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        if raw is None:
            raw = json.dumps({"domain": domain, "version": "5.2"})
        manifest.write_text(raw, encoding="utf-8")
        return manifest

    def discover(self):
        self.storage.write_text(json.dumps(self.document), encoding="utf-8")
        return discover_integrations(self.config)

    def test_two_repositories_with_one_marketplace_owner(self):
        self.add_repo("nao-pon/alexa_media_player")
        self.add_repo("alandtse/alexa_media_player", installed=True,
                      version_installed="4.1", installed_commit="stored-commit")
        self.write_manifest()
        group, = self.discover().groups

        self.assertEqual(group.domain, "alexa_media")
        self.assertIs(group.status, Status.READY)
        self.assertTrue(group.can_switch)
        self.assertFalse(group.ownership_conflict)
        owner, alternative = group.repositories
        self.assertEqual(owner.name, "alandtse/alexa_media_player")
        self.assertIs(owner.installed, True)
        self.assertEqual(owner.version, "4.1")
        self.assertEqual(owner.commit, "stored-commit")
        self.assertEqual(alternative.name, "nao-pon/alexa_media_player")
        self.assertIs(alternative.installed, False)
        self.assertIsNone(alternative.version)
        self.assertIsNone(alternative.commit)
        self.assertTrue(group.files.directory_exists)
        self.assertEqual(group.files.manifest_domain, "alexa_media")
        self.assertEqual(group.files.manifest_version, "5.2")

    def test_three_repositories_and_separate_domains(self):
        for name in ("c/repo", "b/repo", "a/repo"):
            self.add_repo(name, installed=True)
        self.add_repo("maintainer/another", "another", installed=True)
        self.add_repo("original/another", "another")
        self.add_repo("catalog/theme", category="theme", installed=True)
        self.add_repo("catalog/single", "single", installed=True)
        self.write_manifest()
        self.write_manifest("another")

        conflict, other = self.discover().groups
        self.assertEqual([repo.name for repo in conflict.repositories], ["a/repo", "b/repo", "c/repo"])
        self.assertEqual(conflict.domain, "alexa_media")
        self.assertIs(conflict.status, Status.OWNERSHIP_CONFLICT)
        self.assertTrue(conflict.ownership_conflict)
        self.assertTrue(conflict.can_switch)
        self.assertEqual(other.domain, "another")
        self.assertIs(other.status, Status.READY)

    def test_files_without_ownership_and_filters_out_empty_groups(self):
        self.add_repo("old/repo", installed=False)
        self.add_repo("new/repo")
        manifest = self.write_manifest()
        for domain in ("no_directory", "empty_directory"):
            self.add_repo(f"old/{domain}", domain)
            self.add_repo(f"new/{domain}", domain)
        (manifest.parent.parent / "empty_directory").mkdir()

        group, = self.discover().groups
        self.assertIs(group.status, Status.OWNERSHIP_MISSING)
        self.assertFalse(group.can_switch)
        self.assertFalse(group.ownership_conflict)

        manifest.unlink()
        (manifest.parent / "__init__.py").touch()
        group, = self.discover().groups
        self.assertIs(group.status, Status.INSUFFICIENT_METADATA)
        self.assertFalse(group.can_switch)

    def test_installed_record_without_integration_directory(self):
        self.add_repo("old/repo", installed=True)
        self.add_repo("new/repo")
        group, = self.discover().groups
        self.assertIs(group.status, Status.FILES_MISSING)
        self.assertFalse(group.files.directory_exists)
        self.assertIsNone(group.files.manifest_domain)
        self.assertFalse(group.can_switch)

    def test_ignores_missing_and_invalid_domains(self):
        del self.add_repo("old/repo", installed=True)["domain"]
        self.add_repo("new/repo", "../alexa_media", installed=True)
        self.add_repo("other/repo", None)
        self.add_repo("catalog/theme", None, category="theme")
        self.add_repo("catalog/single", installed=True)
        self.add_repo("Johnwulp/rad-afval", "rad-afval")
        self.add_repo("gilsonmandalogo/hacs-minerstat", "hacs-minerstat")
        self.write_manifest()
        discovery = self.discover()
        self.assertEqual(discovery.invalid_domain_count, 3)
        self.assertEqual(discovery.groups, ())

    def test_invalid_manifests_are_diagnostic_only(self):
        self.add_repo("old/repo", installed=True)
        self.add_repo("new/repo", installed=True)
        for raw in ('{', '[]', '{"domain":"another"}', '{}',
                    '{"domain":"alexa_media","domain":"alexa_media"}'):
            with self.subTest(raw=raw):
                self.write_manifest(raw=raw)
                group, = self.discover().groups
                self.assertIs(group.status, Status.INSUFFICIENT_METADATA)
                self.assertFalse(group.can_switch)
                self.assertTrue(group.ownership_conflict)
                self.assertTrue(group.files.directory_exists)
                self.assertIn("manifest.json", str(group.problems[0]))

    def test_optional_versions_and_commit_are_not_inferred(self):
        self.add_repo("old/repo", installed=True, installed_commit=123, version_installed="")
        self.add_repo("new/repo")
        self.write_manifest(raw='{"domain":"alexa_media"}')
        group, = self.discover().groups
        owner = next(repo for repo in group.repositories if repo.installed)
        self.assertIs(group.status, Status.READY)
        self.assertIsNone(group.files.manifest_version)
        self.assertIsNone(owner.commit)
        self.assertIsNone(owner.version)

    def test_invalid_installed_flag_does_not_count_as_installed(self):
        self.add_repo("old/repo", installed=True)
        alternative = self.add_repo("new/repo")
        self.write_manifest()
        for flag in (None, 1, "true"):
            with self.subTest(flag=flag):
                alternative["installed"] = flag
                group, = self.discover().groups
                self.assertIs(group.status, Status.INSUFFICIENT_METADATA)
                self.assertIsNone(group.ownership_conflict)
                self.assertIsNone(group.repositories[0].installed)
                self.assertFalse(group.can_switch)

    def test_ambiguous_repository_identity_is_diagnostic_only(self):
        self.add_repo("old/repo", installed=True)
        self.add_repo("new/repo")
        duplicate = self.add_repo("New/Repo", category="theme")
        self.write_manifest()
        group, = self.discover().groups
        self.assertIs(group.status, Status.INSUFFICIENT_METADATA)
        self.assertIn("same repository name", group.problems[0])
        self.assertFalse(group.can_switch)

        duplicate["full_name"] = "other/name"
        self.records["1"]["full_name"] = "invalid"
        group, = self.discover().groups
        self.assertIs(group.status, Status.INSUFFICIENT_METADATA)
        self.assertIn("owner/repository", group.problems[0])

    def test_rejects_unsupported_storage_and_duplicate_keys(self):
        for version, minor in ((2, 1), (1, 2), (True, 1), (1, True)):
            with self.subTest(version=version, minor=minor):
                self.document.update(version=version, minor_version=minor)
                with self.assertRaisesRegex(ValueError, "Unsupported Marketplace storage format"):
                    self.discover()
        self.storage.write_text('{"key":"marketplace.repositories","key":"again"}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate JSON key"):
            discover_integrations(self.config)

    def test_does_not_follow_integration_or_storage_symlinks(self):
        self.add_repo("old/repo", installed=True)
        self.add_repo("new/repo")
        manifest = self.write_manifest()
        target = self.config / "outside"
        target.mkdir()
        manifest.rename(target / manifest.name)
        manifest.symlink_to(target / manifest.name)
        group, = self.discover().groups
        self.assertIs(group.status, Status.INSUFFICIENT_METADATA)
        self.assertIsNone(group.files.manifest_domain)
        self.assertIn("not a regular file", group.problems[0])

        manifest.unlink()
        manifest.parent.rmdir()
        manifest.parent.symlink_to(target, target_is_directory=True)
        group, = self.discover().groups
        self.assertIs(group.status, Status.INSUFFICIENT_METADATA)
        self.assertIsNone(group.files.directory_exists)

        self.storage.rename(target / STORE_KEY)
        self.storage.symlink_to(target / STORE_KEY)
        with self.assertRaisesRegex(ValueError, "regular Marketplace storage file"):
            discover_integrations(self.config)
