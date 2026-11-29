# Marketplace Repository Repair

Use this app on Home Assistant OS when Marketplace says the integration folder belongs to a different GitHub repository. Choose **Cancel** if Marketplace offers to delete and uninstall your existing integration.

1. Create a full Home Assistant backup.
2. [Open the maintained Alarm.com listing in Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=ibasebcast&repository=ha-alarmdotcom&category=integration) and add it if prompted. For other integrations, use **Settings → Marketplace → Add from link**. Open the listing so Marketplace records its integration domain.
3. Start this app and choose **Open Web UI**. Under **Switch integration repositories**, select a target for each integration you want to switch and choose **Preview changes**. When the detected group includes `ibasebcast/ha-alarmdotcom`, it appears first as **Alarm.com**. The **Manual repository repair** form is below the list.
4. Review the batch, the ownership fields, and any custom registrations the app will save. To install the selected repositories automatically, select **Automatically install the selected repositories after switching**. Check the backup box and choose **Apply changes**. If prompted, sign in in the new tab as the Home Assistant administrator who opened the app and accepted Marketplace's warning.
5. Marketplace pauses and resumes for the switch while Core keeps running. If automatic installation is selected, Marketplace downloads and installs the target versions it normally offers. The app restarts Core once if Marketplace confirms a restart is required. The progress page checks for results automatically. You can also reopen the app to see each result.
6. To finish manually, leave automatic installation unchecked and use **Open in Marketplace** in the results. If the group has no registered owner, choose one repository and select **Install**. If the selected repository is still registered as installed, choose **Update** for that repository. If a custom repository is missing, use **Add from link**.

The app waits for Home Assistant to finish unloading the Marketplace config entry before it revalidates and saves the metadata. If the preview lists custom registrations, the app also records those repository IDs in Marketplace's custom list. Marketplace reads the changes when its config entry loads again and handles installation and updates once ready.

## 日本語で使う

Home Assistant のプロフィールに保存された言語に合わせて表示します。日本語と英語に対応しており、ほかの言語が設定されている場合は英語で表示します。プロフィールの言語を取得できない場合はブラウザの言語設定を使い、アプリ上部の **日本語** または **English** で表示言語を変更できます。

1. 完全バックアップを作成し、切り替え元と切り替え先の両方を Marketplace に登録します。
2. **統合リポジトリの切り替え** で切り替え先を選び、**変更をプレビュー** を押します。検出されたグループに `ibasebcast/ha-alarmdotcom` が含まれていれば、一覧の先頭に **Alarm.com** と表示されます。
3. 自動で進める場合は **切り替え後、選択したリポジトリを自動でインストールする** にチェックを入れます。バックアップを確認して **変更を適用** を押し、求められたら別タブで Home Assistant の管理者としてログインします。アプリが選択したリポジトリを取得し、Marketplace が必要と判定した場合は Core を1回再起動します。
4. 手動で進める場合は自動インストールのチェックを外したまま適用し、結果画面の **Marketplace で開く** を使います。所有者の登録がなければ、使いたいリポジトリを1つ選んで **インストール** します。選択したリポジトリのインストール済み登録が残っている場合は、そのリポジトリの **更新** を選びます。

## Recovery

Each repair saves a timestamped snapshot for each Marketplace metadata file it changes. The repair result shows the filenames. To undo the repair, restore the full backup from **Settings → System → Backups**. It also restores integration files and any configuration changes made by the replacement after installation.

If the repair was interrupted while Marketplace was paused, restart the repair app to retry enabling it. You can also check or re-enable the [Marketplace integration](https://my.home-assistant.io/redirect/integration/?domain=marketplace) in Home Assistant. Review the app result and preview again before applying another repair.

If Core is still offline after several minutes, see the [app repository](https://github.com/ibasebcast/marketplace-repository-repair) for the manual recovery commands.

## Live validation

Version **0.1.2** was verified on the maintainer’s live Home Assistant OS system. The maintainer switched from the maintained Alarm.com integration to the original and back again, and the existing integration entry loaded successfully.

The app checks the Marketplace storage format before applying a repair.
