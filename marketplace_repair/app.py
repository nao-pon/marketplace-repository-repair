"""Ingress UI for repairing Marketplace repository ownership on Home Assistant OS."""

from base64 import b64encode
from contextlib import suppress
from dataclasses import dataclass
from functools import partial
from hashlib import sha256
from html import escape
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
from tempfile import NamedTemporaryFile
from threading import Lock, Thread
from time import monotonic
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import parse_qs
from urllib.request import ProxyHandler, Request, build_opener

from marketplace_repair.catalog import active_marketplace_entry, marketplace_catalog, set_marketplace_enabled
from marketplace_repair.discovery import Status, discover_integrations, read_store
from marketplace_repair.i18n import (
    LANGUAGE_COOKIE, LANGUAGES, UserError, html_text, localize, message, preferred_language,
)
from marketplace_repair.installation import (
    INGRESS_PATH, authorized_install, begin_authorization, core_endpoint, install_socket, install_targets,
)
from marketplace_repair.switch import (
    MAX_SWITCH_DOMAINS, REPOSITORY_ID, SwitchPlan, prepare_switch, save_switch, switch_lock,
)
from repair import ALARM_DOT_COM_REPOS, INTEGRATION_DOMAIN, REPOSITORY_NAME, STORE_KEY, read_repair, write_repair

INGRESS_PEER = "172.30.32.2"
CONFIG = Path("/homeassistant")
RECOVERY_FILE = Path("/data/core-restart-pending")
MARKETPLACE_RECOVERY_FILE = Path("/data/marketplace-resume-pending")
STATE_LOCK = Lock()
SWITCH_BODY_LIMIT = 64 * 1024
SWITCH_FIELD_LIMIT = 128

STYLE = """
:root { color-scheme: light dark; font: 16px/1.55 system-ui, sans-serif; }
body { margin: 0; }
main { max-width: 42rem; margin: 2rem auto; padding: 0 1.25rem 2rem; }
h1 { font-size: 1.8rem; line-height: 1.2; }
h2 { font-size: 1.25rem; }
fieldset, .panel { border: 1px solid #808080; border-radius: .75rem; padding: 1rem; }
form, .panel { margin-block: 1rem; }
label { display: block; margin-block: .8rem; }
input[type=text] { display: block; box-sizing: border-box; width: 100%; padding: .5rem; font: inherit; }
button, .button { font: inherit; padding: .5rem .85rem; border-radius: .45rem; cursor: pointer; }
.button { display: inline-block; border: 1px solid #808080; color: inherit; text-decoration: none; }
.button:hover { text-decoration: underline; }
.primary { background: #006b98; color: white; border: 1px solid #006b98; }
code { overflow-wrap: anywhere; }
.section-heading { display: flex; align-items: center; justify-content: space-between; gap: .75rem; }
.section-heading h2 { margin-block: 0; }
.integration-group { border-top: 1px solid #808080; margin-top: 1rem; padding-top: 1rem; }
.integration-group h3 { margin: 0; }
.integration-group ul { padding-inline-start: 1.25rem; }
.integration-group li + li { margin-top: .6rem; }
.repository-details { display: block; }
.repository-choice { margin-block: 0; }
.repository-choice .repository-details { margin-inline-start: 1.5rem; }
.notice { white-space: pre-line; }
.switch-actions { position: sticky; bottom: 0; background: Canvas; }
.languages { display: flex; gap: .75rem; justify-content: flex-end; flex-wrap: wrap; }
.languages [aria-current=true] { font-weight: 700; }
"""

SELECTION_SCRIPT = """
const form = document.getElementById("switch-form");
if (form) {
  const count = document.getElementById("switch-count");
  const preview = document.getElementById("switch-preview");
  const limit = Number(form.dataset.maxDomains);
  const update = () => {
    const selected = [...form.querySelectorAll('input[type="radio"]:checked')]
      .filter(input => input.value !== "").length;
    const template = selected === 1 ? count.dataset.singular : count.dataset.plural;
    count.textContent = template.replace("{count}", selected);
    if (selected > limit) count.textContent += count.dataset.limit.replace("{limit}", limit);
    preview.disabled = selected === 0 || selected > limit;
  };
  form.addEventListener("change", update);
  form.addEventListener("reset", () => requestAnimationFrame(update));
  form.addEventListener("formdata", event => {
    for (const [name, value] of [...event.formData]) {
      if (name.startsWith("target.") && value === "") event.formData.delete(name);
    }
  });
  update();
}
const browserLocation = document.getElementById("browser-location");
if (browserLocation) browserLocation.value = window.location.origin + window.location.pathname;
const progress = document.getElementById("repair-progress");
if (progress) {
  const checkStatus = async () => {
    try {
      const response = await fetch("./status", {
        cache: "no-store", redirect: "error", signal: AbortSignal.timeout(5000),
      });
      if (response.ok) {
        const status = await response.json();
        if (status.busy === false) {
          window.location.replace("./");
          return;
        }
        if (status.busy === true && typeof status.notice === "string") {
          progress.textContent = status.notice;
        }
      }
    } catch {
      // Ingress may be temporarily unavailable while Core restarts.
    }
    setTimeout(checkStatus, 3000);
  };
  setTimeout(checkStatus, 1000);
}
"""
SCRIPT_HASH = b64encode(sha256(SELECTION_SCRIPT.encode()).digest()).decode()


@dataclass(frozen=True)
class Plan:
    old_repo: str
    new_repo: str
    domain: str
    installed: bool

    @property
    def next_step(self):
        return "Update" if self.installed else "Install"


def supervisor(action, *, method="POST"):
    """Call a Core endpoint on Supervisor, independently of the Core UI."""
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        raise ValueError("The Supervisor token is unavailable. Restart the repair app.")
    request = Request(
        f"http://supervisor/core/{action}", method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        data=b"{}" if method == "POST" else None,
    )
    try:
        with build_opener(ProxyHandler({})).open(request, timeout=300) as response:
            result = json.load(response)
    except HTTPError as error:
        raise UserError("Supervisor could not {action} Core (HTTP {code}).", action=message(action), code=error.code) from error
    if not isinstance(result, dict) or result.get("result") != "ok":
        raise UserError("Supervisor could not {action} Core.", action=message(action))
    return result.get("data", {})


def inspect_repair(old_repo, new_repo):
    """Check the repository names and shared domain using the CLI repair engine."""
    for name in (old_repo, new_repo):
        if not REPOSITORY_NAME.fullmatch(name):
            raise ValueError("Enter each GitHub repository as owner/name.")
    if old_repo.casefold() == new_repo.casefold():
        raise ValueError("Choose two different repositories.")
    storage = CONFIG / ".storage" / STORE_KEY
    args = SimpleNamespace(config=CONFIG, old_repo=old_repo, new_repo=new_repo)
    original, (domain, updated, installed) = read_repair(storage, args)
    return Plan(old_repo, new_repo, domain, installed), storage, original, updated


def require_no_pending_recovery():
    if RECOVERY_FILE.exists():
        raise ValueError("A Core restart is pending. Restart the repair app before continuing.")
    if MARKETPLACE_RECOVERY_FILE.exists():
        raise ValueError("Marketplace recovery is pending. Restart the repair app before continuing.")


def restore_marketplace():
    entry_id = MARKETPLACE_RECOVERY_FILE.read_text(encoding="utf-8")
    set_marketplace_enabled(entry_id, enabled=True)
    MARKETPLACE_RECOVERY_FILE.unlink()


def edit_marketplace_storage(edit, report_progress, failure_notice):
    """Write Marketplace metadata with its config entry unloaded and Core running."""
    entry_id = active_marketplace_entry()
    # Persist the original entry ID before requesting any change to its state.
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=MARKETPLACE_RECOVERY_FILE.parent) as marker:
        marker.write(entry_id)
        marker.flush()
        os.fsync(marker.fileno())
        os.link(marker.name, MARKETPLACE_RECOVERY_FILE)
    notices = []
    saved = False
    try:
        report_progress("Pausing Marketplace to update its metadata.")
        set_marketplace_enabled(entry_id, enabled=False)
        notices.extend(edit())
        saved = True
    except (OSError, ValueError) as error:
        notices.extend((failure_notice, error))
    finally:
        try:
            report_progress("Starting Marketplace again.")
            restore_marketplace()
        except (OSError, ValueError) as error:
            saved = False
            notices.extend(("Marketplace could not be started again. Restart the repair app to retry.", error))
    return notices, saved


def save_switch_plan(plan, catalog):
    current, edits, _ = prepare_switch(CONFIG, plan.selections, lambda: catalog)
    if current != plan:
        raise ValueError("Selected integrations changed while Marketplace was stopping. Preview the switch again.")
    backups = save_switch(edits)
    notices = [
        message("Switch preparation complete for {count}.", count=integration_count(len(plan.changes))),
        message("Backups saved as {names}.", names=", ".join(backup.name for backup in backups)),
    ]
    if any(change.keep_custom for change in plan.changes):
        notices.append("The app saved the previewed custom repository registrations.")
    return notices


def save_manual_repair(plan):
    current, storage, original, updated = inspect_repair(plan.old_repo, plan.new_repo)
    if current != plan or updated is None:
        raise ValueError("The conflict changed while Marketplace was stopping. Preview it again.")
    backup = write_repair(storage, original, updated)
    return ["Repair complete.", message("Backup saved as {name}.", name=backup.name)]


def restart_after_install():
    try:
        RECOVERY_FILE.touch(exist_ok=False)
        supervisor("restart")
        RECOVERY_FILE.unlink()
    except (OSError, ValueError) as error:
        return (
            "Core restart after installation could not be confirmed. Check Home Assistant and restart Core if needed.",
            error,
        )
    return "Core restarted once to load the installed files."


def apply_integration_switch(plan, authorization, code, report_progress):
    with switch_lock(CONFIG):
        require_no_pending_recovery()
        report_progress("Checking the preview against Marketplace.")
        current, _, catalog = prepare_switch(CONFIG, plan.selections, marketplace_catalog)
        if current != plan:
            raise ValueError("Selected integrations changed after the preview. Preview the switch again.")
        edit = partial(save_switch_plan, plan, catalog)
        if authorization is None:
            notices, ready = edit_marketplace_storage(edit, report_progress, "Switch stopped.")
            if not ready:
                return notices
            notices.extend(manual_switch_next_step(change) for change in plan.changes)
            notices.append("If a custom repository is missing, use Add from link in Marketplace.")
            return notices

        report_progress("Checking Home Assistant authorization.")
        endpoint = core_endpoint(supervisor("info", method="GET"), authorization.origin)
        needs_restart = False
        with authorized_install(endpoint, authorization, code) as session:
            # Verify admission while Marketplace is still running.
            with install_socket(endpoint, session.token, authorization.user_id):
                pass
            notices, ready = edit_marketplace_storage(edit, report_progress, "Switch stopped.")
            if ready:
                report_progress("Waiting for Marketplace to install the selected versions.")
                notes, needs_restart = install_targets(endpoint, session.token, authorization.user_id, plan.changes)
                notices.extend(notes)
        if not session.revoked:
            notices.append("The temporary Home Assistant authorization could not be revoked. Check your profile's refresh tokens.")
        if needs_restart:
            report_progress("Restarting Core to load the installed files.")
            notices.append(restart_after_install())
        return notices


def marketplace_next_step(action, target):
    return message(
        "In Marketplace, choose {action} for {target} to download and install its files.",
        action=message(action), target=target,
    )


def manual_switch_next_step(change):
    if change.target_installed:
        return marketplace_next_step(change.next_step, change.target)
    return message(
        "For {domain}, open one of the repositories in the list below and choose Install in Marketplace.",
        domain=change.domain,
    )


class AppState:
    def __init__(self):
        self.csrf = secrets.token_urlsafe()
        self.pending = None
        self.preview_id = None
        self.authorization = None
        self.busy = False
        self.notice = ""

    def resume_core(self):
        """Retry a pending Core start after the app itself is restarted."""
        if not RECOVERY_FILE.exists():
            return
        try:
            with switch_lock(CONFIG):
                if not RECOVERY_FILE.exists():
                    return
                supervisor("start")
                RECOVERY_FILE.unlink()
        except (OSError, ValueError) as error:
            self.notice = ("Core restart failed. Restart this app to retry.", error)
        else:
            self.notice = "Core was started after an interrupted repair. Preview the repair again to check its status."

    def resume_marketplace(self):
        """Re-enable the Marketplace entry if the last repair was interrupted."""
        if not MARKETPLACE_RECOVERY_FILE.exists():
            return
        try:
            with switch_lock(CONFIG):
                if not MARKETPLACE_RECOVERY_FILE.exists():
                    return
                restore_marketplace()
        except (OSError, ValueError) as error:
            self.notice = ("Marketplace could not be started again. Restart the repair app to retry.", error)
        else:
            self.notice = "Marketplace was started after an interrupted repair. Preview the repair again to check its status."

    def clear_preview(self):
        self.pending = self.preview_id = self.authorization = None

    def report_progress(self, notice):
        with STATE_LOCK:
            self.notice = notice

    def run(self, plan, authorization=None, code=None):
        """Keep serving the repair after the browser loses its Core connection."""
        notices = []
        try:
            if isinstance(plan, SwitchPlan):
                notices = apply_integration_switch(plan, authorization, code, self.report_progress)
                return
            with switch_lock(CONFIG):
                require_no_pending_recovery()
                current, _, _, updated = inspect_repair(plan.old_repo, plan.new_repo)
                if current != plan or updated is None:
                    raise ValueError("The conflict changed after the preview. Preview it again.")
                notices, ready = edit_marketplace_storage(partial(save_manual_repair, plan), self.report_progress, "Repair stopped.")
                if ready:
                    notices.extend((
                        marketplace_next_step(plan.next_step, plan.new_repo),
                        "If a custom repository is missing, use Add from link in Marketplace.",
                    ))
        except (OSError, ValueError) as error:
            stopped = "Switch stopped." if isinstance(plan, SwitchPlan) else "Repair stopped."
            if not notices:
                notices.append(stopped)
            notices.append(error)
            if RECOVERY_FILE.exists():
                notices.append("Core restart is pending. Restart the repair app to retry.")
        finally:
            with STATE_LOCK:
                self.notice = notices or "The repair ended unexpectedly. Check the app log."
                self.busy = False
            print(localize(self.notice))


STATE = AppState()


def metadata(value, t):
    return f"<code>{escape(value)}</code>" if value is not None else t("Not available")


def marketplace_link(repo_id, label, *, accessible_label=None):
    if not REPOSITORY_ID.fullmatch(repo_id):
        return ""
    aria = f' aria-label="{accessible_label}"' if accessible_label else ""
    return f'<a href="/marketplace/repository/{repo_id}" target="_blank" rel="noopener noreferrer"{aria}>{label}</a>'


def integration_count(count):
    return message("1 integration") if count == 1 else message("{count} integrations", count=count)


def is_alarm_dot_com(group):
    return any(repository.name.casefold() == ALARM_DOT_COM_REPOS[1] for repository in group.repositories)


def discovery_panel(config, token, language, t):
    content = f"""
    <section class="panel" aria-labelledby="switch-heading">
      <div class="section-heading">
        <h2 id="switch-heading">{t("Switch integration repositories")}</h2>
        <a class="button" href="./">{t("Refresh")}</a>
      </div>
      <p>{t("Select target repositories to preview the batch.")}
      {t("Installation status reflects Marketplace registration. The source of the files on disk is unknown.")}</p>"""
    try:
        discovery = discover_integrations(config)
    except (OSError, ValueError) as error:
        return content + f'<p>{t("Could not check Marketplace repositories. {error}", error=escape(localize(error, language)))}</p></section>'

    if not discovery.groups:
        content += f'<p>{t("No matching integration groups were found.")}</p>'
    if discovery.invalid_domain_count:
        note = t(
            "Integration records without a valid domain: {count}. If a candidate is missing, open or refresh its listing in Marketplace.",
            count=discovery.invalid_domain_count,
        )
        content += f"<p>{note}</p>"

    installed_labels = {
        True: "Registered as installed in Marketplace",
        False: "Not registered as installed in Marketplace",
        None: "Marketplace installation status: Unknown",
    }
    directory_labels = {True: "Present", False: "Missing", None: "Unknown"}
    conflict_labels = {True: "Yes", False: "No", None: "Unknown"}
    has_targets = any(group.can_switch for group in discovery.groups)
    if has_targets:
        content += f"""
        <form method="post" id="switch-form" data-max-domains="{MAX_SWITCH_DOMAINS}">
          {token}<input type="hidden" name="action" value="switch">"""
    for group in sorted(discovery.groups, key=lambda group: not is_alarm_dot_com(group)):
        title = "Alarm.com" if is_alarm_dot_com(group) else f"<code>{escape(group.domain)}</code>"
        eligibility = "Unavailable"
        if group.status is Status.OWNERSHIP_CONFLICT:
            eligibility = "Requires an explicit choice"
        elif group.can_switch:
            eligibility = "Eligible"
        next_step = ""
        if group.status is Status.OWNERSHIP_MISSING:
            next_step = f'<p>{t("Choose one of the repositories below and select Install in Marketplace.")}</p>'
        content += f"""
        <section class="integration-group">
          <h3>{title}</h3>
          <p><strong>{t(group.status.value)}</strong></p>
          <p>{t("Integration directory: {value}", value=t(directory_labels[group.files.directory_exists]))}<br>
          {t("Manifest domain: {value}", value=metadata(group.files.manifest_domain, t))}<br>
          {t("Manifest version: {value}", value=metadata(group.files.manifest_version, t))}<br>
          {t("Ownership conflict: {value}", value=t(conflict_labels[group.ownership_conflict]))}<br>
          {t("Switch eligibility: {value}", value=t(eligibility))}</p>
          {next_step}
          <ul>"""
        field = f"target.{escape(group.domain)}"
        for repository in group.repositories:
            details = f"""<code>{escape(repository.name)}</code>
              <span class="repository-details">{t(installed_labels[repository.installed])}</span>
              <span class="repository-details">{t("Installed version: {value}", value=metadata(repository.version, t))}</span>
              <span class="repository-details">{t("Installed commit: {value}", value=metadata(repository.commit, t))}</span>"""
            if group.can_switch:
                unchanged = group.status is Status.READY and repository.installed
                value = "" if unchanged else escape(repository.name)
                checked = " checked" if unchanged else ""
                details = (
                    f'<label class="repository-choice"><input type="radio" name="{field}" '
                    f'value="{value}"{checked}> {details}</label>'
                )
            link = marketplace_link(
                repository.repo_id, t("Open in Marketplace"),
                accessible_label=t("Open {repository} in Marketplace", repository=escape(repository.name)),
            )
            if link:
                details += f'<span class="repository-details">{link}</span>'
            content += f"<li>{details}</li>"
        if group.status is Status.OWNERSHIP_CONFLICT:
            content += f"""
            <li><label class="repository-choice"><input type="radio" name="{field}" value="">
              {t("Leave this integration unchanged")}</label></li>"""
        content += "</ul>"
        if group.problems:
            content += "<p>" + " ".join(escape(localize(problem, language)) for problem in group.problems) + "</p>"
        content += "</section>"
    if has_targets:
        content += f"""
          <div class="panel switch-actions">
            <output id="switch-count" aria-live="polite"
              data-singular="{t("{count} integration selected")}"
              data-plural="{t("{count} integrations selected")}"
              data-limit="{t(" (up to {limit} per batch)")}">{t("{count} integrations selected", count=0)}</output><br>
            <button class="primary" id="switch-preview">{t("Preview changes")}</button>
            <button type="reset">{t("Reset selection")}</button>
          </div>
        </form>"""
    return content + "</section>"


def confirmation_form(token, preview_id, label, t, *, automatic=False):
    option = ""
    if automatic:
        option = f"""
            <input type="hidden" name="browser_location" id="browser-location">
            <fieldset>
              <legend>{t("Installation after switching")}</legend>
              <label><input type="checkbox" name="automatic" value="yes" aria-describedby="install-mode-help">
                {t("Automatically install the selected repositories after switching")}</label>
              <div id="install-mode-help">
                <p>{t("If unchecked, use the Marketplace links in the results to finish manually.")}</p>
                <p>{t("If checked, sign in to Home Assistant in a new tab. Core restarts only if Marketplace reports that the installed integrations require it.")}</p>
              </div>
            </fieldset>"""
    return f"""
          <form method="post">
            {token}
            <input type="hidden" name="preview" value="{escape(preview_id)}">
            {option}
            <label><input type="checkbox" name="backup" value="yes" required> {t("I made a full Home Assistant backup.")}</label>
            <button class="primary" name="action" value="apply">{t(label)}</button>
            <button name="action" value="cancel" formnovalidate>{t("Cancel")}</button>
          </form>"""


def switch_preview(plan, preview_id, token, t):
    backups = f"<code>{STORE_KEY}</code>"
    if any(change.keep_custom for change in plan.changes):
        backups = t("{first} and {second}", first=backups, second="<code>marketplace.common</code>")
    details = ""
    for change in plan.changes:
        owners = ", ".join(metadata(owner, t) for owner in change.owners)
        releases = ", ".join(metadata(owner, t) for owner in change.releases)
        registration = ""
        if change.keep_custom:
            repositories = ", ".join(
                t("{name} (ID {id})", name=metadata(name, t), id=metadata(repo_id, t))
                for repo_id, name in change.keep_custom
            )
            registration_note = t(
                "Add {names} to {file}'s {key} list so Marketplace keeps them available.",
                names=repositories, file="<code>marketplace.common</code>", key="<code>custom_repositories</code>",
            )
            registration = f"<p>{registration_note}</p>"
        name = metadata(change.target, t)
        target = marketplace_link(change.target_id, name) or name
        action = f"<strong>{t(change.next_step)}</strong>"
        if change.target_installed:
            manual = t(
                "For manual installation, {target} stays registered as installed. Open it in Marketplace and choose {action}.",
                target=target, action=action,
            )
        else:
            manual = t(
                "For manual installation, no repository will be registered as installed. Choose one in Marketplace and select {action}.",
                action=action,
            )
        fields = t(
            "{first} and {second}", first="<code>installed</code>, <code>installed_commit</code>",
            second="<code>version_installed</code>",
        )
        details += f"""
          <section class="integration-group">
            <h3>{metadata(change.domain, t)}</h3>
            <p>{t("Current Marketplace ownership: {owners}.", owners=owners)}<br>
            {t("Target repository: {target}.", target=target)}</p>
            <p>{t("Clear {fields} for {repositories}.", fields=fields, repositories=releases)}</p>
            {registration}
            <p>{manual}</p>
          </section>"""
    return f"""
        <section class="panel">
          <h2>{t("Review the repository switch")}</h2>
          <p>{t("{count} integration selected" if len(plan.changes) == 1 else "{count} integrations selected", count=len(plan.changes))}</p>
          {details}
          <p>{t("The app pauses and resumes Marketplace once for the batch. Integration files and settings stay in place.")}
          {t("The app will save timestamped backups of {files}.", files=backups)}</p>
          <p>{missing_custom_help(t)}</p>
          {confirmation_form(token, preview_id, "Apply changes", t, automatic=True)}
        </section>"""


def missing_custom_help(t):
    return t("If a custom repository is missing, use {action} in Marketplace.", action=f'<strong>{t("Add from link")}</strong>')


def language_menu(language, t):
    links = []
    for code, label in LANGUAGES.items():
        current = ' aria-current="true"' if code == language else ""
        links.append(f'<a href="./language?lang={code}" lang="{code}"{current}>{label}</a>')
    return f'<nav class="languages" aria-label="{t("Language")}">{" ".join(links)}</nav>'


def profile_language(user_id):
    """Read the signed-in user's Home Assistant localization preference."""
    if not re.fullmatch(r"[0-9a-f]{32}", user_id):
        return None
    try:
        _, profile = read_store(CONFIG, f"frontend.user_data_{user_id}")
    except (OSError, ValueError):
        return None
    locale = profile["data"].get("language")
    saved = locale.get("language") if isinstance(locale, dict) else None
    if not isinstance(saved, str) or not saved.strip():
        return None
    code = saved.strip().lower().split("-", 1)[0]
    return code if code in LANGUAGES else "en"


def page(*, notice="", preview=None, preview_id=None, authorization=None, busy=False, language="en",
         can_choose_language=True):
    t = partial(html_text, language)
    token = f'<input type="hidden" name="csrf" value="{escape(STATE.csrf)}">'
    content = '<h1>Marketplace Repository Repair</h1>'
    if can_choose_language and not busy and preview is None and authorization is None:
        content += language_menu(language, t)
    if notice and not busy:
        content += f'<p class="panel notice" role="status">{escape(localize(notice, language))}</p>'
    if busy:
        content += f"""
        <p id="repair-progress" class="panel notice" role="status">{escape(localize(notice or "Repair in progress.", language))}</p>
        <p>{t("This page checks for the result automatically.")}</p>
        <a class="button" href="./">{t("Check result")}</a>"""
    elif authorization is not None:
        content += f"""
        <section class="panel">
          <h2>{t("Sign in to Home Assistant")}</h2>
          <p>{t("Use the Home Assistant administrator account that opened this app. The switch starts after authorization.")}</p>
          <a class="button primary" href="{escape(authorization.url)}" target="_blank"
            rel="noopener noreferrer">{t("Continue to Home Assistant")}</a>
          <form method="post">
            {token}
            <input type="hidden" name="preview" value="{escape(preview_id)}">
            <button name="action" value="cancel">{t("Cancel")}</button>
          </form>
        </section>"""
    elif isinstance(preview, SwitchPlan):
        content += switch_preview(preview, preview_id, token, t)
    elif preview is not None:
        action = f"<strong>{t(preview.next_step)}</strong>"
        content += f"""
        <section class="panel">
          <h2>{t("Review the repair")}</h2>
          <p>{t("Integration {domain}", domain=metadata(preview.domain, t))}</p>
          <p>{t("Clear the ownership claim from {old}.", old=metadata(preview.old_repo, t))}
          {t("When Marketplace is ready, choose {action} for {target} to download and install its files.", action=action, target=metadata(preview.new_repo, t))}
          {missing_custom_help(t)}</p>
          <p>{t("The app pauses Marketplace and backs up its metadata before making changes.")}</p>
          {confirmation_form(token, preview_id, "Apply repair", t)}
        </section>"""
    else:
        content += discovery_panel(CONFIG, token, language, t)
        delete = f"<strong>{t('Delete and uninstall')}</strong>"
        content += f"""
        <details>
          <summary>{t("Manual repository repair")}</summary>
          <p>{t("Use this when Marketplace says the integration folder belongs to another repository. Add the replacement to Marketplace first.")}
          {t("If Marketplace offers {delete}, choose Cancel.", delete=delete)}</p>
          <form method="post">
            {token}<input type="hidden" name="action" value="preview">
            <label>{t("Repository named in the error")}
              <input type="text" name="old" maxlength="200" placeholder="owner/repository" required>
            </label>
            <label>{t("Replacement repository")}
              <input type="text" name="new" maxlength="200" placeholder="owner/repository" required>
            </label>
            <button>{t("Preview repair")}</button>
          </form>
        </details>"""
    return f"""<!doctype html><html lang="{language}"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Marketplace Repository Repair</title><style>{STYLE}</style>
    </head><body><main>{content}</main><script>{SELECTION_SCRIPT}</script></body></html>""".encode(errors="backslashreplace")


def switch_selections(form):
    selections = {}
    for field, (target,) in form.items():
        if field in ("action", "csrf"):
            continue
        prefix, _, domain = field.partition(".")
        if (
            prefix != "target" or len(domain) > 255 or not INTEGRATION_DOMAIN.fullmatch(domain)
            or (target and (len(target) > 200 or not REPOSITORY_NAME.fullmatch(target)))
        ):
            raise ValueError("Choose a valid integration and repository.")
        if target:
            selections[domain] = target
    return selections


class Handler(BaseHTTPRequestHandler):
    def display_language(self):
        # Supervisor supplies the authenticated user ID only on trusted Ingress requests.
        if self.client_address[0] == INGRESS_PEER:
            language = profile_language(self.headers.get("X-Remote-User-Id", ""))
            if language is not None:
                return language, False
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            pass
        else:
            saved = cookies.get(LANGUAGE_COOKIE)
            if saved is not None and saved.value in LANGUAGES:
                return saved.value, True
        return preferred_language(self.headers.get("Accept-Language", "")), True

    def reject(self, status, detail=None):
        language, _ = self.display_language()
        if language == "en":
            self.send_error(status, detail)
            return
        if detail is None:
            detail = {
                400: "The request was invalid.",
                403: "Open this app through Home Assistant Ingress.",
                404: "The requested page was not found.",
            }[status]
        self.send_error(status, explain=localize(detail, language))

    def show(self, status=200, **kwargs):
        language, can_choose_language = self.display_language()
        data = page(language=language, can_choose_language=can_choose_language, **kwargs)
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Language", language)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            f"default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{SCRIPT_HASH}'; connect-src 'self'; "
            "form-action 'self'; frame-ancestors 'self'",
        )
        self.send_header("Referrer-Policy", "same-origin")
        self.end_headers()
        with suppress(BrokenPipeError, ConnectionResetError):
            self.wfile.write(data)

    def allowed(self):
        if self.client_address[0] != INGRESS_PEER:
            self.reject(403)
            return False
        route = self.path.partition("?")[0]
        if self.path != "/" and not (
            self.command == "GET" and (route in ("/oauth-callback", "/language") or self.path == "/status")
        ):
            self.reject(404)
            return False
        return True

    def redirect(self, url, *, cookie=None):
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", url)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()

    def change_language(self):
        query = self.path.partition("?")[2]
        match = query.partition("=")
        if match[:2] != ("lang", "=") or match[2] not in LANGUAGES:
            self.reject(400)
            return
        _, can_choose_language = self.display_language()
        if not can_choose_language:
            self.redirect("./")
            return
        cookies = SimpleCookie({LANGUAGE_COOKIE: match[2]})
        preference = cookies[LANGUAGE_COOKIE]
        ingress = self.headers.get("X-Ingress-Path", "")
        preference["path"] = ingress.rstrip("/") + "/" if INGRESS_PATH.fullmatch(ingress) else "/"
        preference["max-age"] = 365 * 24 * 60 * 60
        preference["httponly"] = True
        preference["samesite"] = "Lax"
        if self.headers.get("X-Forwarded-Proto") == "https":
            preference["secure"] = True
        self.redirect("./", cookie=preference.OutputString())

    def queue_repair(self, authorization=None, code=None):
        """Consume the preview while holding STATE_LOCK and start its worker."""
        plan = STATE.pending
        STATE.clear_preview()
        STATE.busy = True
        STATE.notice = "Repair started."
        Thread(target=STATE.run, args=(plan, authorization, code)).start()

    def oauth_callback(self):
        query = self.path.partition("?")[2]
        try:
            if not 0 < len(query) <= 2048:
                raise ValueError
            fields = parse_qs(query, max_num_fields=3, keep_blank_values=True, strict_parsing=True)
            # HA's login page can append this flag. The server-side tokens are
            # temporary regardless of the browser's sign-in preference.
            store_token = fields.pop("storeToken", None)
            if store_token is not None and store_token != ["true"]:
                raise ValueError
            if set(fields) not in ({"code", "state"}, {"error", "state"}) or any(
                len(values) != 1 or not values[0] for values in fields.values()
            ):
                raise ValueError
        except ValueError:
            self.reject(400, "Invalid Home Assistant authorization callback")
            return

        with STATE_LOCK:
            authorization = STATE.authorization
            user_id = self.headers.get("X-Remote-User-Id")
            if (
                STATE.busy or not isinstance(STATE.pending, SwitchPlan) or authorization is None
                or fields["state"] != [authorization.state] or monotonic() >= authorization.deadline
                or (authorization.user_id and authorization.user_id != user_id)
            ):
                self.reject(400, "Home Assistant authorization expired or did not match the preview")
                return
            if "error" in fields:
                STATE.clear_preview()
                STATE.notice = "Automatic installation authorization was cancelled. No changes were applied."
            else:
                self.queue_repair(authorization, fields["code"][0])
        self.redirect("./")

    def do_GET(self):
        if not self.allowed():
            return
        route = self.path.partition("?")[0]
        if route == "/oauth-callback":
            self.oauth_callback()
            return
        if route == "/language":
            self.change_language()
            return
        with STATE_LOCK:
            notice, busy = STATE.notice, STATE.busy
        if self.path == "/status":
            language, _ = self.display_language()
            data = json.dumps({"busy": busy, "notice": localize(notice, language)}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Language", language)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            with suppress(BrokenPipeError, ConnectionResetError):
                self.wfile.write(data)
        else:
            self.show(notice=notice, busy=busy)

    def do_POST(self):
        if not self.allowed():
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= SWITCH_BODY_LIMIT:
                raise ValueError
            form = parse_qs(
                self.rfile.read(length).decode(), max_num_fields=SWITCH_FIELD_LIMIT, keep_blank_values=True,
            )
        except ValueError:
            self.reject(400)
            return
        if form.get("csrf") != [STATE.csrf]:
            self.reject(403)
            return

        action = form.get("action", [""])[0]
        allowed_fields = {
            "apply": {"preview", "backup", "automatic", "browser_location"},
            "cancel": {"preview", "backup", "automatic", "browser_location"},
            "alarm": set(),
            "alarm_upstream": set(),
            "preview": {"old", "new"},
        }
        if any(len(values) != 1 for values in form.values()):
            self.reject(400)
            return
        if action != "switch" and (
            length > 2048 or len(form) > (6 if action in ("apply", "cancel") else 5) or action not in allowed_fields
            or set(form) - allowed_fields[action] - {"action", "csrf"}
        ):
            self.reject(400)
            return

        with STATE_LOCK:
            if STATE.busy:
                self.show(409, busy=True)
                return
            if action == "cancel":
                if STATE.pending is None or form.get("preview") != [STATE.preview_id]:
                    self.show(400, notice="The preview is no longer available.")
                    return
                STATE.clear_preview()
                self.show(notice="Preview cancelled.")
                return
            if action == "apply":
                if (
                    STATE.pending is None or form.get("preview") != [STATE.preview_id]
                    or form.get("backup") != ["yes"]
                ):
                    self.show(400, notice="Preview the repair again and confirm you have a backup.")
                    return
                if "automatic" in form:
                    if form["automatic"] != ["yes"] or not isinstance(STATE.pending, SwitchPlan):
                        self.reject(400)
                        return
                    try:
                        authorization = begin_authorization(
                            self.headers.get("Origin"), self.headers.get("X-Ingress-Path"),
                            self.headers.get("X-Remote-User-Id"),
                            browser_location=form.get("browser_location", [""])[0],
                            referrer=self.headers.get("Referer"),
                        )
                    except ValueError as error:
                        self.show(400, notice=error, preview=STATE.pending, preview_id=STATE.preview_id)
                        return
                    STATE.authorization = authorization
                    self.show(authorization=authorization, preview_id=STATE.preview_id)
                    return
                # Let the worker finish independently of the browser connection.
                self.queue_repair()
                self.show(202, notice=STATE.notice, busy=True)
                return

            if action == "switch":
                STATE.clear_preview()
                try:
                    require_no_pending_recovery()
                    plan, _, _ = prepare_switch(CONFIG, switch_selections(form), marketplace_catalog)
                except (OSError, ValueError) as error:
                    self.show(400, notice=error)
                    return
                STATE.pending = plan
                STATE.preview_id = secrets.token_urlsafe()
                self.show(preview=plan, preview_id=STATE.preview_id)
                return

            if action == "alarm":
                old_repo, new_repo = ALARM_DOT_COM_REPOS
            elif action == "alarm_upstream":
                new_repo, old_repo = ALARM_DOT_COM_REPOS
            elif action == "preview":
                old_repo = form.get("old", [""])[0].strip()
                new_repo = form.get("new", [""])[0].strip()
            else:
                self.reject(400)
                return
            STATE.clear_preview()
            try:
                require_no_pending_recovery()
                plan, _, _, updated = inspect_repair(old_repo, new_repo)
            except (OSError, ValueError) as error:
                self.show(400, notice=error)
                return
            if updated is None:
                self.show(notice=message(
                    "No ownership change is needed. In Marketplace, choose {action} for {target} if available.",
                    action=message(plan.next_step), target=plan.new_repo,
                ))
                return
            STATE.pending = plan
            STATE.preview_id = secrets.token_urlsafe()
            self.show(preview=plan, preview_id=STATE.preview_id)

    def log_message(self, format, *args):
        """Avoid logging ingress routes or any posted data."""


if __name__ == "__main__":
    STATE.resume_core()
    STATE.resume_marketplace()
    with ThreadingHTTPServer(("0.0.0.0", 8099), Handler) as server:
        print("Marketplace Repository Repair is ready.")
        server.serve_forever()
