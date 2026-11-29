# Marketplace Repository Repair

Use this app on Home Assistant OS when Marketplace says the integration folder belongs to a different GitHub repository. Choose **Cancel** if Marketplace offers to delete and uninstall your existing integration.

1. Create a full Home Assistant backup.
2. [Open the maintained Alarm.com listing in Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=ibasebcast&repository=ha-alarmdotcom&category=integration) and add it if prompted. For other integrations, use **Settings → Marketplace → Add from link**. Open the listing so Marketplace records its integration domain.
3. Start this app and choose **Open Web UI**. Under **Switch integration repositories**, select a target for each integration you want to switch and choose **Preview changes**. When the detected group includes `ibasebcast/ha-alarmdotcom`, it appears first as **Alarm.com**. The **Manual repository repair** form is below the list.
4. Review the batch, the ownership fields, and any custom registrations the app will save. Check the backup box and choose **Apply changes**. To install the targets automatically, enable the download and install checkbox before applying. Select **Continue to Home Assistant** and sign in in the new tab with the Home Assistant administrator who opened the app. That account needs to have accepted Marketplace's warning.
5. Core stops and starts for the switch. If automatic installation is selected, Marketplace downloads and installs the target versions it normally offers. Core restarts once more if the installed integrations require it. The progress page checks for results when Home Assistant reconnects. You can also reopen the app to see each result.
6. To finish an installation manually, use **Install** or **Update** in Marketplace. If a custom repository is missing, add it back through **Settings → Marketplace → Add from link**.

The app changes Marketplace metadata while Core is stopped. If the preview lists custom registrations, the app also records those repository IDs in Marketplace's custom list so they remain available after Core starts. Marketplace handles installation and updates after Core is running.

## 日本語で使う

Home Assistant のプロフィールに保存された言語に合わせて表示します。日本語と英語に対応しており、ほかの言語が設定されている場合は英語で表示します。プロフィールの言語を取得できない場合はブラウザの言語設定を使い、アプリ上部の **日本語** または **English** で表示言語を変更できます。

1. 完全バックアップを作成し、切り替え元と切り替え先の両方を Marketplace に登録します。
2. **統合リポジトリの切り替え** で切り替え先を選び、**変更をプレビュー** を押します。検出されたグループに `ibasebcast/ha-alarmdotcom` が含まれていれば、一覧の先頭に **Alarm.com** と表示されます。
3. 内容を確認し、バックアップの確認欄にチェックを入れて **変更を適用** を押します。自動インストールを選んだ場合は、別タブで Home Assistant の管理者として通常ログインします。手動で完了する場合は、Core の再起動後に Marketplace で切り替え先をインストールまたは更新してください。
4. アプリの結果画面で処理結果とバックアップ名を確認します。

## Recovery

Each repair saves a timestamped snapshot for each Marketplace metadata file it changes. The repair result shows the filenames. To undo the repair, restore the full backup from **Settings → System → Backups**. It also restores integration files and any configuration changes made by the replacement after installation.

If Core is still offline after several minutes, see the [app repository](https://github.com/ibasebcast/marketplace-repository-repair) for the manual recovery commands.

## Live validation

Version **0.1.2** was verified on the maintainer’s live Home Assistant OS system. The maintainer switched from the maintained Alarm.com integration to the original and back again, and the existing integration entry loaded successfully.

The app checks the Marketplace storage format before applying a repair.
