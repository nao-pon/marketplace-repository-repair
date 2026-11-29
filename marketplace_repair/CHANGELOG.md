# Changelog

## 0.1.15

- Link detected repositories to their Marketplace pages and clarify what to do after an automatic or manual switch.

## 0.1.14

- Let automatic installs wait for the Marketplace response using the installation deadline after connecting to Core.

## 0.1.13

- Pause and resume the Marketplace integration for Web UI repairs while Home Assistant Core keeps running.
- Restore an interrupted Marketplace pause when the repair app starts again. Restart Core after automatic installation only when required.

## 0.1.12

- Accept hyphens in integration domains, matching Home Assistant Marketplace.

## 0.1.11

- Show the detected group that includes `ibasebcast/ha-alarmdotcom` first as **Alarm.com** and use the same switching controls as other integrations.

## 0.1.10

- Follow the signed-in Home Assistant user's saved language. Use English when the app has no translation for that language.

## 0.1.9

- Add Japanese to the web interface, including previews, progress, results, and app diagnostics.
- Select the display language using the browser preference or the language links in the app.

## 0.1.5–0.1.8

- Add optional automatic installation through Marketplace and one final Core restart when needed.
- Sign in through Home Assistant in a separate tab and support the browser's sign-in preference in the callback.
- Show progress and reopen the result automatically after Core reconnects.

## 0.1.4

- Preview and apply multiple integration switches in one batch.
- Check the entire batch before writing, with one Core stop and start for the ownership changes.

## 0.1.3

- Discover repositories by integration domain and preview single-integration switches.
- Keep non-catalog repositories available after Core restarts when the preview calls for it.

## 0.1.2

- Add bidirectional Alarm.com switching and a separate backup for each repair.
