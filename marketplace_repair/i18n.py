"""English and Japanese text for the Ingress interface."""

from dataclasses import dataclass
from html import escape


LANGUAGES = {"en": "English", "ja": "日本語"}
LANGUAGE_COOKIE = "marketplace_repair_language"


JA = {
    "Language": "表示言語",
    "Switch integration repositories": "統合リポジトリの切り替え",
    "Refresh": "再読み込み",
    "Select target repositories to preview the batch.": "切り替え先を選択して、一括変更の内容を確認します。",
    "Installation status reflects Marketplace registration. The source of the files on disk is unknown.":
        "インストール状態は Marketplace の管理情報です。配置済みファイルの配布元は確認できません。",
    "Could not check Marketplace repositories. {error}": "Marketplace のリポジトリを確認できませんでした。{error}",
    "No matching integration groups were found.": "条件に一致する統合は見つかりませんでした。",
    "Integration records without a valid domain: {count}. If a candidate is missing, open or refresh its listing in Marketplace.":
        "有効な domain がない統合レコードは {count} 件です。候補が見つからない場合は、Marketplace で詳細を開くか再読み込みしてください。",
    "Registered as installed in Marketplace": "Marketplace にインストール済みとして登録",
    "Not registered as installed in Marketplace": "Marketplace にインストール済みとして未登録",
    "Marketplace installation status: Unknown": "Marketplace のインストール状態は不明",
    "Present": "あり",
    "Missing": "なし",
    "Unknown": "不明",
    "Yes": "あり",
    "No": "なし",
    "Unavailable": "切り替え不可",
    "Requires an explicit choice": "切り替え先の選択が必要",
    "Eligible": "切り替え可能",
    "Ready to switch": "切り替え可能",
    "Ownership conflict": "所有権の競合",
    "Ownership missing": "所有者の登録なし",
    "Choose one of the repositories below and select Install in Marketplace.":
        "以下から使いたいリポジトリを1つ開き、Marketplace で「インストール」を選んでください。",
    "Open in Marketplace": "Marketplace で開く",
    "Open {repository} in Marketplace": "Marketplace で {repository} を開く",
    "Missing integration files": "統合ファイルが見つかりません",
    "Insufficient metadata": "判断に必要な情報が不足",
    "Integration directory: {value}": "統合ディレクトリ：{value}",
    "Manifest domain: {value}": "manifest の domain：{value}",
    "Manifest version: {value}": "manifest のバージョン：{value}",
    "Ownership conflict: {value}": "所有権の競合：{value}",
    "Switch eligibility: {value}": "切り替え可否：{value}",
    "Installed version: {value}": "インストール済みバージョン：{value}",
    "Installed commit: {value}": "インストール済みコミット：{value}",
    "Not available": "情報なし",
    "Leave this integration unchanged": "この統合はスキップする",
    "1 integration": "1 件の統合",
    "{count} integrations": "{count} 件の統合",
    "{count} integration selected": "{count} 件の統合を選択中",
    "{count} integrations selected": "{count} 件の統合を選択中",
    " (up to {limit} per batch)": "（一括処理の上限は {limit} 件）",
    "Preview changes": "変更をプレビュー",
    "Reset selection": "選択をリセット",
    "Review the repository switch": "リポジトリの切り替えを確認",
    "Current Marketplace ownership: {owners}.": "現在の Marketplace 上の所有者：{owners}",
    "Target repository: {target}.": "切り替え先：{target}",
    "Clear {fields} for {repositories}.":
        "{repositories} の {fields} を解除します。",
    "Add {names} to {file}'s {key} list so Marketplace keeps them available.":
        "Marketplace で引き続き使えるように、{names} を {file} の {key} に追加します。",
    "{name} (ID {id})": "{name}（ID {id}）",
    "{first} and {second}": "{first} と {second}",
    "For manual installation, {target} stays registered as installed. Open it in Marketplace and choose {action}.":
        "手動で進める場合、{target} はインストール済みの登録が残ります。Marketplace で開いて {action} を選んでください。",
    "For manual installation, no repository will be registered as installed. Choose one in Marketplace and select {action}.":
        "手動で進める場合は、すべての候補が Marketplace で未インストール扱いになります。使いたいリポジトリを1つ選び、{action} を押してください。",
    "The app pauses and resumes Marketplace once for the batch. Integration files and settings stay in place.":
        "一括処理で Marketplace を1回停止・再開します。対象の統合ファイルと設定は保持されます。",
    "The app will save timestamped backups of {files}.": "{files} の日時付きバックアップを保存します。",
    "If a custom repository is missing, use {action} in Marketplace.":
        "カスタムリポジトリが見つからない場合は、Marketplace の {action} を使ってください。",
    "If a custom repository is missing, use Add from link in Marketplace.":
        "カスタムリポジトリが見つからない場合は、Marketplace の「リンクから追加」を使ってください。",
    "Install": "インストール",
    "Update": "更新",
    "Add from link": "リンクから追加",
    "Installation after switching": "切り替え後のインストール",
    "Automatically install the selected repositories after switching":
        "切り替え後、選択したリポジトリを自動でインストールする",
    "If unchecked, use the Marketplace links in the results to finish manually.":
        "チェックを外したまま適用すると、結果画面のリンクから Marketplace を開き、手動でインストールまたは更新できます。",
    "If checked, sign in to Home Assistant in a new tab. Core restarts only if Marketplace reports that the installed integrations require it.":
        "チェックを入れると、別タブで Home Assistant にログインした後、自動で取得します。Marketplace が必要と判定した場合に限り、Core を再起動します。",
    "I made a full Home Assistant backup.": "Home Assistant の完全バックアップを作成しました。",
    "Apply changes": "変更を適用",
    "Cancel": "キャンセル",
    "Repair in progress.": "処理中です。",
    "This page checks for the result automatically.": "処理が完了すると、この画面に結果が表示されます。",
    "Check result": "結果を確認",
    "Sign in to Home Assistant": "Home Assistant にログイン",
    "Use the Home Assistant administrator account that opened this app. The switch starts after authorization.":
        "このアプリを開いた Home Assistant 管理者アカウントでログインしてください。認可後に切り替えを開始します。",
    "Continue to Home Assistant": "Home Assistant のログイン画面へ",
    "Review the repair": "修復内容を確認",
    "Integration {domain}": "統合：{domain}",
    "Clear the ownership claim from {old}.":
        "{old} の所有権を解除します。",
    "When Marketplace is ready, choose {action} for {target} to download and install its files.":
        "Marketplace が利用できるようになってから、{target} の {action} を選択してファイルを取得・配置します。",
    "The app pauses Marketplace and backs up its metadata before making changes.":
        "Marketplace を一時停止し、変更前に管理情報をバックアップします。",
    "Apply repair": "修復を適用",
    "Use this when Marketplace says the integration folder belongs to another repository. Add the replacement to Marketplace first.":
        "Marketplace に統合フォルダの所有権エラーが表示されたときに使います。先に切り替え先を Marketplace に追加してください。",
    "If Marketplace offers {delete}, choose Cancel.": "Marketplace に {delete} が表示されたら、キャンセルを選んでください。",
    "Delete and uninstall": "削除してアンインストール",
    "Manual repository repair": "リポジトリを手動で修復",
    "Repository named in the error": "エラーに表示されたリポジトリ",
    "Replacement repository": "切り替え先のリポジトリ",
    "Preview repair": "修復をプレビュー",
    "Repair started.": "処理を開始しました。",
    "Checking the preview against Marketplace.": "プレビューの内容を Marketplace と照合しています。",
    "Pausing Marketplace to update its metadata.": "管理情報を更新するため、Marketplace を停止しています。",
    "Starting Marketplace again.": "Marketplace を再開しています。",
    "Checking Home Assistant authorization.": "Home Assistant の認可を確認しています。",
    "Waiting for Marketplace to install the selected versions.": "Marketplace で選択したバージョンのインストールを待っています。",
    "Restarting Core to load the installed files.": "インストールしたファイルを読み込むため、Core を再起動しています。",
    "Switch preparation complete for {count}.": "{count}の切り替え準備が完了しました。",
    "Backups saved as {names}.": "バックアップを保存しました：{names}",
    "The app saved the previewed custom repository registrations.": "プレビューに表示したカスタムリポジトリの登録を保存しました。",
    "Switch stopped.": "切り替えを中止しました。",
    "Repair stopped.": "修復を中止しました。",
    "Core restart is pending. Restart the repair app to retry.": "Core の起動が保留されています。アプリを再起動すると再試行します。",
    "Core restart after installation could not be confirmed. Check Home Assistant and restart Core if needed.":
        "インストール後の Core の再起動を確認できませんでした。Home Assistant の状態を確認し、必要に応じて Core を再起動してください。",
    "Core restarted once to load the installed files.": "インストールしたファイルを読み込むため、Core を1回再起動しました。",
    "In Marketplace, choose {action} for {target} to download and install its files.":
        "Marketplace で {target} の「{action}」を選んでファイルを取得・配置してください。",
    "For {domain}, open one of the repositories in the list below and choose Install in Marketplace.":
        "{domain} は、下の一覧から使いたいリポジトリを1つ開き、Marketplace で「インストール」を選んでください。",
    "The temporary Home Assistant authorization could not be revoked. Check your profile's refresh tokens.":
        "Home Assistant の一時認可を取り消せませんでした。プロフィールのリフレッシュトークンを確認してください。",
    "Core restart failed. Restart this app to retry.": "Core の起動に失敗しました。このアプリを再起動すると再試行します。",
    "Core was started after an interrupted repair. Preview the repair again to check its status.":
        "中断された修復から Core を復旧しました。プレビューを開き直して状態を確認してください。",
    "Marketplace was started after an interrupted repair. Preview the repair again to check its status.":
        "中断された修復後に Marketplace を再開しました。プレビューを開き直して状態を確認してください。",
    "Marketplace could not be started again. Restart the repair app to retry.":
        "Marketplace を再開できませんでした。このアプリを再起動すると再試行します。",
    "Repair complete.": "修復が完了しました。",
    "Backup saved as {name}.": "バックアップを保存しました：{name}",
    "The repair ended unexpectedly. Check the app log.": "処理が予期せず終了しました。アプリのログを確認してください。",
    "Invalid Home Assistant authorization callback": "Home Assistant からの認可応答が無効です。",
    "Home Assistant authorization expired or did not match the preview":
        "Home Assistant の認可が期限切れか、プレビューと一致しません。プレビューからやり直してください。",
    "Automatic installation authorization was cancelled. No changes were applied.":
        "自動インストールの認可をキャンセルしました。変更は適用されていません。",
    "The preview is no longer available.": "このプレビューは無効になりました。",
    "Preview cancelled.": "プレビューをキャンセルしました。",
    "Preview the repair again and confirm you have a backup.": "プレビューをやり直し、バックアップの確認欄にチェックを入れてください。",
    "A Core restart is pending. Restart the repair app before continuing.":
        "Core の起動が保留されています。続行する前に、このアプリを再起動してください。",
    "Marketplace recovery is pending. Restart the repair app before continuing.":
        "Marketplace の復旧が保留されています。続行する前に、このアプリを再起動してください。",
    "No ownership change is needed. In Marketplace, choose {action} for {target} if available.":
        "所有権を変更する必要はありません。Marketplace で {target} の「{action}」が表示されていれば選択できます。",
    "Open this app through Home Assistant Ingress.": "Home Assistant の Ingress からこのアプリを開いてください。",
    "The request was invalid.": "リクエストが無効です。",
    "The requested page was not found.": "指定されたページが見つかりません。",
    "Selected integrations changed while Marketplace was stopping. Preview the switch again.":
        "Marketplace の停止中に対象の統合の情報が変わりました。切り替えをプレビューし直してください。",
    "Selected integrations changed after the preview. Preview the switch again.":
        "プレビュー後に対象の統合の情報が変わりました。切り替えをプレビューし直してください。",
    "The conflict changed after the preview. Preview it again.": "プレビュー後に競合状態が変わりました。プレビューし直してください。",
    "The conflict changed while Marketplace was stopping. Preview it again.":
        "Marketplace の停止中に競合状態が変わりました。プレビューし直してください。",
    "Enter each GitHub repository as owner/name.": "GitHub リポジトリを owner/name 形式で入力してください。",
    "Choose two different repositories.": "異なる2つのリポジトリを選んでください。",
    "The Supervisor token is unavailable. Restart the repair app.": "Supervisor トークンを取得できません。このアプリを再起動してください。",
    "Supervisor could not {action} Core.": "Supervisor で Core の{action}処理に失敗しました。",
    "Supervisor could not {action} Core (HTTP {code}).": "Supervisor で Core の{action}処理に失敗しました（HTTP {code}）。",
    "start": "起動",
    "restart": "再起動",
    "info": "情報取得",
    "enable": "有効化",
    "disable": "無効化",
    "Choose a valid integration and repository.": "有効な統合とリポジトリを選んでください。",
    "Select between 1 and {limit} integrations to switch.": "切り替える統合を1件以上、{limit}件以下で選んでください。",
    "{domain} is unavailable for switching. Refresh the repository list.":
        "{domain} は切り替えできません。リポジトリ一覧を再読み込みしてください。",
    "The target repository must belong to the selected integration domain ({domain}).":
        "切り替え先は、選択した統合と同じ domain（{domain}）のリポジトリを指定してください。",
    "{target} already owns {domain}. Choose another repository to switch.":
        "{target} はすでに {domain} の所有者です。切り替える場合は別のリポジトリを選んでください。",
    "{domain} has an invalid Marketplace repository ID.": "{domain} に無効な Marketplace リポジトリ ID があります。",
    "Core and storage could not confirm the catalog status of {name}. Refresh its listing in Marketplace and preview again.":
        "Core とストレージの情報から {name} のカタログ登録状態を確認できません。Marketplace で詳細を再読み込みし、プレビューし直してください。",
    "Unexpected Marketplace value for {key}.": "Marketplace の {key} の値が想定外です。",
    "The Marketplace custom repository list contains duplicate IDs.": "Marketplace のカスタムリポジトリ一覧に ID の重複があります。",
    "Another Marketplace repair is in progress.": "別の Marketplace 修復が実行中です。",
    "{file} changed during inspection. Preview the switch again.": "検証中に {file} が変わりました。切り替えをプレビューし直してください。",
    "The custom repository registrations changed during the switch.": "切り替え中にカスタムリポジトリの登録情報が変わりました。",
    "{error} The original custom repository registrations were restored.": "{error} カスタムリポジトリの登録情報を元に戻しました。",
    "{failure} Automatic rollback of {file} failed: {error} The original registration backup is {backup}.":
        "{failure} {file} の自動復元に失敗しました：{error} 元の登録情報のバックアップは {backup} です。",
    "{path} is not a directory or is a symbolic link.": "{path} は通常のディレクトリではないか、シンボリックリンクです。",
    "Could not find a regular Marketplace storage file at {path}.": "{path} に通常の Marketplace ストレージファイルが見つかりません。",
    "The Marketplace storage file is nested too deeply.": "Marketplace ストレージのデータが深くネストされています。",
    "Unsupported Marketplace storage format for {key}. Expected version 1.1.": "{key} の Marketplace ストレージ形式は未対応です。バージョン 1.1 が必要です。",
    "Unexpected Marketplace repository record.": "Marketplace のリポジトリレコードが想定外の形式です。",
    "manifest.json is missing.": "manifest.json が見つかりません。",
    "manifest.json could not be inspected.": "manifest.json を確認できませんでした。",
    "manifest.json is not a regular file.": "manifest.json が通常のファイルではありません。",
    "manifest.json could not be read or parsed.": "manifest.json を読み込めないか、形式が無効です。",
    "manifest.json does not confirm the {domain} domain.": "manifest.json で domain {domain} を確認できません。",
    "A repository name is not in owner/repository form.": "owner/repository 形式に合わないリポジトリ名があります。",
    "More than one Marketplace record has the same repository name.": "同じリポジトリ名が複数の Marketplace レコードに登録されています。",
    "A repository has an invalid Marketplace installed flag.": "Marketplace の installed フラグが無効なリポジトリがあります。",
    "Marketplace rejected the request.": "Marketplace がリクエストを拒否しました。",
    "Core returned an unexpected Marketplace response.": "Core から想定外の Marketplace 応答が返りました。",
    "Core returned an unexpected Marketplace result.": "Core から想定外の Marketplace 処理結果が返りました。",
    "Core returned an unreadable Marketplace response.": "Core の Marketplace 応答を読み取れませんでした。",
    "The Marketplace WebSocket client is unavailable. Rebuild the repair app.": "Marketplace の WebSocket クライアントを利用できません。このアプリを再ビルドしてください。",
    "Core did not accept the Marketplace connection.": "Core が Marketplace への接続を受け付けませんでした。",
    "Core did not authorize the Marketplace connection. Sign in again.": "Core が Marketplace への接続を認可しませんでした。ログインし直してください。",
    "Could not connect to Marketplace on Core.": "Core の Marketplace に接続できませんでした。",
    "Marketplace is still starting. Wait for it to open and try again.": "Marketplace は起動中です。開けるようになってから再試行してください。",
    "Core returned an unexpected Marketplace repository list.": "Core から想定外の Marketplace リポジトリ一覧が返りました。",
    "Core returned an invalid or duplicate Marketplace repository ID.": "Core から無効な ID または重複した Marketplace リポジトリ ID が返りました。",
    "Home Assistant did not return a single Marketplace configuration entry.":
        "Home Assistant から Marketplace の設定エントリを1件に特定できませんでした。",
    "Home Assistant returned an invalid Marketplace configuration entry.":
        "Home Assistant から無効な Marketplace の設定エントリが返りました。",
    "Enable Marketplace and wait for it to finish loading before applying changes.":
        "Marketplace を有効にし、読み込みが終わってから変更を適用してください。",
    "The Marketplace configuration entry changed. Check it in Home Assistant.":
        "Marketplace の設定エントリが変わりました。Home Assistant で確認してください。",
    "Marketplace changed state. Check it in Home Assistant.": "Marketplace の状態が変わりました。Home Assistant で確認してください。",
    "Home Assistant rejected the request to {action} Marketplace.": "Home Assistant が Marketplace の{action}を拒否しました。",
    "Home Assistant returned an invalid Marketplace lifecycle response.": "Marketplace の状態変更に対して無効な応答が返りました。",
    "Home Assistant could not {action} Marketplace without restarting Core.":
        "Home Assistant が Marketplace を{action}するには Core の再起動が必要です。",
    "Home Assistant did not confirm that Marketplace finished loading.": "Marketplace の読み込み完了を確認できませんでした。",
    "Home Assistant did not confirm that Marketplace finished unloading.": "Marketplace の停止完了を確認できませんでした。",
    "Marketplace has no loaded integration catalog. Open Marketplace and preview again.":
        "Marketplace の統合カタログが読み込まれていません。Marketplace を開いてからプレビューし直してください。",
    "Could not identify the Home Assistant address from the browser.": "ブラウザから Home Assistant のアドレスを確認できませんでした。",
    "The browser did not provide a valid Home Assistant address.": "ブラウザから有効な Home Assistant のアドレスを取得できませんでした。",
    "Could not identify this app's Ingress path. Open the app from Home Assistant and try again.":
        "このアプリの Ingress パスを確認できませんでした。Home Assistant からアプリを開いて再試行してください。",
    "The browser did not provide a valid Home Assistant origin.": "ブラウザから有効な Home Assistant のオリジンを取得できませんでした。",
    "The browser address does not match this app's Ingress path. Reopen the app and preview again.":
        "ブラウザのアドレスがこのアプリの Ingress パスと一致しません。アプリを開き直してプレビューしてください。",
    "The browser and request origins did not match. Reopen the app and preview again.":
        "ブラウザとリクエストのオリジンが一致しません。アプリを開き直してプレビューしてください。",
    "Could not identify the Home Assistant address. Reopen the app from Home Assistant and try again.":
        "Home Assistant のアドレスを確認できません。Home Assistant からアプリを開き直して再試行してください。",
    "Supervisor could not provide a usable Core connection for automatic installation.":
        "Supervisor から自動インストールに使える Core の接続情報を取得できませんでした。",
    "Home Assistant did not accept the authorization. Sign in again.": "Home Assistant が認可を受け付けませんでした。ログインし直してください。",
    "Could not reach Home Assistant's authorization API.": "Home Assistant の認可 API に接続できませんでした。",
    "Home Assistant returned an invalid authorization response.": "Home Assistant から無効な認可応答が返りました。",
    "Use a Home Assistant administrator account for automatic installation.": "自動インストールには Home Assistant の管理者アカウントを使用してください。",
    "This user must accept the Marketplace warning in Home Assistant first.":
        "このアカウントで、先に Home Assistant の Marketplace の警告を承認してください。",
    "Sign in with the same Home Assistant user that opened this app.": "このアプリを開いた Home Assistant アカウントでログインしてください。",
    "Target unavailable after Marketplace resumed. Check its listing in Marketplace.":
        "Marketplace の再開後に切り替え先を確認できませんでした。Marketplace で詳細を確認してください。",
    "Another repository owns this domain. Review the switch in Marketplace.": "同じ domain を別のリポジトリが所有しています。Marketplace で切り替え内容を確認してください。",
    "Marketplace requires confirmation to replace a built-in integration. Check its listing in Marketplace.":
        "組み込み統合を置き換えるには確認が必要です。Marketplace で詳細を確認してください。",
    "Marketplace requires its warning to be accepted. Check its listing in Marketplace.": "Marketplace の警告を承認する必要があります。Marketplace を確認してください。",
    "GitHub rate limit reached. Check its listing in Marketplace.": "GitHub のリクエスト上限に達しました。Marketplace で詳細を確認してください。",
    "Marketplace is already working on this repository. Check its listing in Marketplace.":
        "Marketplace はすでにこのリポジトリを処理しています。Marketplace で進捗を確認してください。",
    "Marketplace could not complete the installation. Check its listing in Marketplace.":
        "Marketplace でインストールを完了できませんでした。Marketplace で詳細を確認してください。",
    "Installation acknowledged. Verify the installed files and restart status in Marketplace.":
        "インストール要求は受理されました。配置されたファイルと再起動の要否を Marketplace で確認してください。",
    "Installation acknowledged. Check its status in Marketplace.": "インストール要求は受理されました。Marketplace で状態を確認してください。",
    "Installed {version}.": "{version} をインストールしました。",
    "Installed.": "インストールしました。",
    "Installation outcome unknown. Check its status in Marketplace before restarting.":
        "インストールの結果を確認できませんでした。再起動前に Marketplace で状態を確認してください。",
    "Automatic installation stopped. Open its listing in Marketplace.":
        "自動インストールを中断しました。Marketplace でこのリポジトリの詳細を開いてください。",
    "Marketplace is still working on a repository. Restart Core after it finishes.":
        "Marketplace で処理中のリポジトリがあります。処理が終わってから Core を再起動してください。",
    "{name}: {note}": "{name}：{note}",
}


@dataclass(frozen=True)
class Message:
    template: str
    values: dict

    def __str__(self):
        return localize(self)


def message(template, **values):
    return Message(template, values)


class UserError(ValueError):
    def __init__(self, template, **values):
        self.message = message(template, **values)
        super().__init__(str(self.message))


def pattern(language, template):
    return JA.get(template, template) if language == "ja" else template


def localize(value, language="en"):
    if isinstance(value, UserError):
        return localize(value.message, language)
    if isinstance(value, Message):
        return pattern(language, value.template).format(
            **{
                key: localize(item, language) if isinstance(item, (Message, Exception)) else str(item)
                for key, item in value.values.items()
            }
        )
    if isinstance(value, (tuple, list)):
        return "\n".join(localize(item, language) for item in value)
    return pattern(language, str(value))


def html_text(language, template, **markup):
    """Translate and escape text before interpolating already-safe HTML."""
    result = escape(pattern(language, template))
    return result.format(**markup) if markup else result


def preferred_language(header):
    candidates = []
    for item in header.split(","):
        tag, separator, quality = item.strip().partition(";")
        code = tag.strip().lower().split("-", 1)[0]
        if code not in LANGUAGES:
            continue
        quality = quality.strip()
        if separator and not quality.startswith("q="):
            continue
        try:
            weight = float(quality[2:]) if separator else 1
        except ValueError:
            continue
        if 0 < weight <= 1:
            candidates.append((weight, code))
    return max(candidates, key=lambda item: item[0])[1] if candidates else "en"
