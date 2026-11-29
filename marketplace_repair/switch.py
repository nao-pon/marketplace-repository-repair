"""Validate and save Marketplace switch batches with Core stopped for writes."""

from contextlib import contextmanager, suppress
from dataclasses import dataclass
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile

from marketplace_repair.discovery import group_integrations, read_store, repository_records
from marketplace_repair.i18n import UserError
from repair import INSTALL_FIELDS, INTEGRATION_DOMAIN, REPOSITORY_NAME, STORE_KEY, write_repair

COMMON_KEY = "marketplace.common"
REPOSITORY_ID = re.compile(r"[1-9][0-9]*")
MAX_SWITCH_DOMAINS = 50
SWITCH_RECORD_FIELDS = (
    "full_name", "category", "domain", *INSTALL_FIELDS, "selected_tag", "show_beta", "archived",
)


@dataclass(frozen=True)
class IntegrationSwitch:
    domain: str
    target: str
    target_id: str
    target_installed: bool
    owners: tuple[str, ...]
    releases: tuple[str, ...]
    keep_custom: tuple[tuple[str, str], ...]
    snapshot: bytes

    @property
    def next_step(self):
        return "Update" if self.target_installed else "Install"


@dataclass(frozen=True)
class SwitchPlan:
    changes: tuple[IntegrationSwitch, ...]

    @property
    def selections(self):
        return {change.domain: change.target for change in self.changes}


@dataclass(frozen=True)
class FileEdit:
    path: Path
    original: bytes
    updated: bytes


def encode_store(store, *, sort_keys=False):
    return (json.dumps(store, indent=2, ensure_ascii=True, allow_nan=False, sort_keys=sort_keys) + "\n").encode()


def plan_integration(domain, target, group, records, common_data, custom, catalog):
    if group is None or not group.can_switch:
        raise UserError("{domain} is unavailable for switching. Refresh the repository list.", domain=domain)

    target_id = next((repo_id for repo_id, record in records.items() if record["full_name"].casefold() == target.casefold()), None)
    if target_id is None:
        raise UserError("The target repository must belong to the selected integration domain ({domain}).", domain=domain)
    owners = {repo_id: record["full_name"] for repo_id, record in records.items() if record.get("installed") is True}
    release_ids = tuple(repo_id for repo_id in owners if repo_id != target_id)
    if not release_ids:
        raise UserError("{target} already owns {domain}. Choose another repository to switch.", target=target, domain=domain)
    if any(not REPOSITORY_ID.fullmatch(repo_id) for repo_id in records):
        raise UserError("{domain} has an invalid Marketplace repository ID.", domain=domain)

    target_installed = target_id in owners
    keep_custom = []
    for repo_id, record in records.items():
        if repo_id in custom or (repo_id == target_id and target_installed):
            continue
        row = catalog.get(repo_id, {})
        if (
            row.get("category") != "integration"
            or row.get("domain") != domain
            or not isinstance(row.get("full_name"), str)
            or row["full_name"].casefold() != record["full_name"].casefold()
            or row.get("installed") is not record.get("installed", False)
            or type(row.get("custom")) is not bool
        ):
            raise UserError(
                "Core and storage could not confirm the catalog status of {name}. "
                "Refresh its listing in Marketplace and preview again.", name=record["full_name"],
            )
        if row["custom"]:
            keep_custom.append((repo_id, record["full_name"]))

    names = {record["full_name"].casefold() for record in records.values()}
    related_common = {
        key: sorted(name for name in common_data.get(key, []) if name.casefold() in names)
        for key in ("archived_repositories", "ignored_repositories")
    }
    related_common["renamed_repositories"] = {
        old: new for old, new in common_data.get("renamed_repositories", {}).items()
        if old.casefold() in names or new.casefold() in names
    }
    snapshot = sha256(encode_store({
        "repositories": {
            repo_id: {key: record[key] for key in SWITCH_RECORD_FIELDS if key in record}
            for repo_id, record in records.items()
        },
        "custom": sorted(records.keys() & custom),
        "common": related_common,
        "manifest": group.files.manifest_digest.hex(),
    }, sort_keys=True)).digest()
    change = IntegrationSwitch(
        domain, records[target_id]["full_name"], target_id, target_installed, tuple(sorted(owners.values())),
        tuple(sorted(owners[repo_id] for repo_id in release_ids)),
        tuple(sorted(keep_custom, key=lambda entry: entry[1])), snapshot,
    )
    return change, release_ids


def prepare_switch(config, selections, load_catalog):
    """Validate every selected domain before building the shared file edits."""
    if not 1 <= len(selections) <= MAX_SWITCH_DOMAINS:
        raise UserError("Select between 1 and {limit} integrations to switch.", limit=MAX_SWITCH_DOMAINS)
    if any(
        not INTEGRATION_DOMAIN.fullmatch(domain) or not REPOSITORY_NAME.fullmatch(target)
        for domain, target in selections.items()
    ):
        raise ValueError("Choose a valid integration and repository.")

    original, repository_store = read_store(config, STORE_KEY)
    records = repository_records(repository_store)
    discovery = group_integrations(config, records.values(), selections)
    groups = {group.domain: group for group in discovery.groups}
    selected = {domain: {} for domain in selections}
    for repo_id, record in records.items():
        domain = record.get("domain")
        if record.get("category") == "integration" and isinstance(domain, str) and domain in selected:
            selected[domain][repo_id] = record

    common_original, common_store = read_store(config, COMMON_KEY)
    common_data = common_store["data"]
    for key in ("custom_repositories", "archived_repositories", "ignored_repositories"):
        values = common_data.get(key, [])
        if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
            raise UserError("Unexpected Marketplace value for {key}.", key=key)
    renamed = common_data.get("renamed_repositories", {})
    if not isinstance(renamed, dict) or any(not isinstance(value, str) for value in renamed.values()):
        raise UserError("Unexpected Marketplace value for {key}.", key="renamed_repositories")
    custom = common_data.get("custom_repositories", [])
    registered = set(custom)
    if len(registered) != len(custom):
        raise ValueError("The Marketplace custom repository list contains duplicate IDs.")

    catalog = load_catalog()
    changes = []
    release_ids = []
    for domain, target in sorted(selections.items()):
        change, releases = plan_integration(
            domain, target, groups.get(domain), selected[domain], common_data, registered, catalog,
        )
        changes.append(change)
        release_ids.extend(releases)

    keep_ids = [repo_id for change in changes for repo_id, _ in change.keep_custom]
    edits = []
    storage = config / ".storage"
    if keep_ids:
        common_data["custom_repositories"] = custom + keep_ids
        edits.append(FileEdit(storage / COMMON_KEY, common_original, encode_store(common_store)))
    for repo_id in release_ids:
        for key in INSTALL_FIELDS:
            records[repo_id].pop(key, None)
    edits.append(FileEdit(storage / STORE_KEY, original, encode_store(repository_store)))
    return SwitchPlan(tuple(changes)), tuple(edits), catalog


@contextmanager
def switch_lock(config):
    """Exclude other app instances and coordinate saves with the CLI lock."""
    directory = os.open(config / ".storage", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("Another Marketplace repair is in progress.") from error
        yield
    finally:
        os.close(directory)


@contextmanager
def prepare_rollback(edit):
    """Reserve a replacement for the original before a later write can exhaust disk space."""
    current = edit.path.stat(follow_symlinks=False)
    rollback = None
    try:
        with NamedTemporaryFile(dir=edit.path.parent, prefix=".marketplace-rollback-", delete=False) as handle:
            rollback = Path(handle.name)
            if (current.st_uid, current.st_gid) != (os.geteuid(), os.getegid()):
                os.fchown(handle.fileno(), current.st_uid, current.st_gid)
            os.fchmod(handle.fileno(), stat.S_IMODE(current.st_mode))
            handle.write(edit.original)
            handle.flush()
            os.fsync(handle.fileno())
        yield rollback
    finally:
        if rollback is not None:
            with suppress(OSError):
                rollback.unlink(missing_ok=True)


def save_switch(edits):
    """Save candidate registrations before releasing ownership, under the directory lock."""
    for edit in edits:
        current = edit.path.stat(follow_symlinks=False)
        if not stat.S_ISREG(current.st_mode) or current.st_nlink != 1 or edit.path.read_bytes() != edit.original:
            raise UserError("{file} changed during inspection. Preview the switch again.", file=edit.path.name)

    repositories = edits[-1]
    if len(edits) == 1:
        return (write_repair(repositories.path, repositories.original, repositories.updated),)

    common = edits[0]
    with prepare_rollback(common) as rollback_path:
        common_backup = write_repair(common.path, common.original, common.updated)
        try:
            repo_backup = write_repair(repositories.path, repositories.original, repositories.updated)
        except (OSError, ValueError) as error:
            try:
                if common.path.read_bytes() != common.updated:
                    raise ValueError("The custom repository registrations changed during the switch.")
                os.replace(rollback_path, common.path)
            except (OSError, ValueError) as rollback:
                raise UserError(
                    "{failure} Automatic rollback of {file} failed: {error} The original registration backup is {backup}.",
                    failure=error, file=common.path.name, error=rollback, backup=common_backup.name,
                ) from error
            raise UserError("{error} The original custom repository registrations were restored.", error=error) from error
    return common_backup, repo_backup
