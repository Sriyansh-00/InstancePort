# InstancePort 0.11.0 | Windows pilot

Extract the entire ZIP to a short local path. Keep the executable and the _internal directory together. Start InstancePort.exe. No Python installation is needed to run the packaged app. The build is unsigned. This is a test release. Start with read-only connection tests.

The Windows executable, connection manager and studio share one icon. Find the installed release number in Settings. The vector original and Windows icon live in Source/src/snmigrate/ui/instanceport. Run python -m tools.build_icon from Source to regenerate the icon before packaging.

## Where the code lives

Open InstancePort.code-workspace in VS Code. The Python source is under Source. START-HERE.txt is this guide. Test connections.cmd opens the Windows connection manager.

    Source/launcher.py                        Python entry point
    Source/src/snmigrate/ui/checks.py         Account, email and permission checks
    Source/src/snmigrate/ui/studio.py         Desktop bridge and migration sessions
    Source/src/snmigrate/ui/desktop.py        Native Windows connection manager
    Source/src/snmigrate/engine/transfer.py   ServiceNow Table API reads, writes and verification
    Source/src/snmigrate/schema/              Field compatibility checks
    Source/src/snmigrate/store/               Protected local migration history
    Source/src/snmigrate/ui/instanceport/     HTML, JavaScript and CSS
    Source/tests/                            Automated tests with simulated requests

Python runs on your PC and calls both instances directly over HTTPS. There is no separate intermediary server. Editing Python source affects runs from source. Rebuild the executable to incorporate future edits.

## Testing two real connections

Open InstancePort.exe and choose New Migration. Enter an instance name such as dev123456, or paste the signed-in ServiceNow tab address into Instance URL. A missing dot before service-now.com triggers a suggested correction. Confirm the hostname against Manage my Instance before selecting Use. Correcting the address clears that side's password and makes no requests. Enter its password and test that connection when ready. The studio extracts the hostname from a pasted HTTPS service-now.com address. Compare it with the Instance URL in Manage my Instance before entering a password. If it points to an instance you do not control, stop. If you already submitted credentials to an unintended instance, change that password on the correct instance before testing again.

Enter the email or username and password for one side and select Test target or Test source. Enter the second account and test it. Alternatively, enter both and select Test both. Password fields clear after testing, including any typed password on the untested side. Testing is read-only and stops on the first HTTP 401 for each host. The studio retains successful checks in memory for this session. Editing a connection invalidates its check. If one side fails, correct that side and test it alone. The other verified account stays connected. Both distinct hosts must pass account verification before table selection is enabled. Closing the app clears the session. The save option stores both connections only when the pair passes.

A sign-in rejection shows the hostname, time in UTC and a transaction ID if supplied in a recognized format. An instance administrator can use these details to look up authentication events. Never send passwords, cookies or Authorization headers with a support request.

For a personal developer instance, check the exact host and current instance credentials in Manage my Instance on the ServiceNow Developer Site. The instance has its own password. An automatic browser session does not verify API access.

The studio can accept an email directly if the instance recognizes it. If a username is required, first enter the instance User ID and select the option to save passwords and verified email links. After both tests pass, the studio saves passwords in Windows Credential Manager and remembers a host-specific hash of the email returned for each verified username, if visible. Next time, enter that email and the password. The studio sends the saved username to that same host and rechecks that the email matches a single visible account. Use the username if the address changed, is hidden or is shared. Test connections.cmd checks the entered identifier directly.

A blank password requests an existing saved password for the same instance and username. After a 401, the studio requires a newly entered password for that account in this session. It also requires a typed password when using a remembered email link.

## If the instance returns HTTP 401

1. Check the specific message under each account. Avoid repeated attempts. A generic HTTP 401 does not reveal the cause.
2. On each affected instance, have the security administrator check All > Basic Auth Restriction > Properties. When enforcement is enabled, a browser login can succeed while password-based API calls are refused.
3. For an approved account that needs both UI and API access, the security administrator can review the Identified Users table and select Maintain current login for that account. This grants snc_basic_auth_api_access. Keep the instance-wide protections enabled. If the account is absent, have the administrator review its roles and the authentication events at the time of the failed test.
4. Once access is confirmed, enter the current instance credentials and select Test both. Table permissions are checked separately. The studio requires a unique readable sys_user match before proceeding.

ServiceNow references
https://www.servicenow.com/docs/r/platform-security/authentication/basic-auth-restriction.html
https://developer.servicenow.com/print_page.do?category=developer-program&identifier=personal-developer-instance-guide-introduction&module=guide&release=zurich

## Starting the migration studio

InstancePort.exe opens the full dashboard. Select New Migration for connections, table selection, validation, configuration and review. Migration History, Logs and Settings are available in the sidebar. If Windows restricts Qt WebEngine, Test connections.cmd opens the smaller native manager separately.

Use Test both first. After confirming read access, select a single test record, review compatibility and export the report. Do not confirm a migration unless you intend to write to the target. The app does not automatically roll back earlier writes.

## When an incident caller is unresolved

The default check looks for the original caller ID on the target. If it cannot be verified, select Match caller in Validation or Review. In Configuration, compare the source caller with the same person in the target Users list. Enter the target account's exact User ID (user_name), then refresh the preview. Verify both identities and record IDs before approving the write. Never substitute an unrelated account. If the user is missing, have the correct user provisioned separately or leave the row blocked. If the user is hidden, check read permissions.

The studio rechecks the source caller, target match and record just before a write. It leaves user records untouched. History retains the original incident and the mapped caller ID for reconciliation. Re-enter mappings when resuming unsent records. Changes to the incident ID, metadata and other references remain subject to strict verification.

## Studio controls

- The nine presets cover incidents, problems, changes, requests, requested items and associated tasks. Source reads use pages of 200. The desktop holds the loaded selection in memory. Select all includes records hidden by search.
- Updated since uses an inclusive time in the instance account's time context. Reuse an earlier cutoff to overlap runs. Review duplicate and conflict results. This is operator-controlled incremental selection. It does not detect deletions or silent updates.
- Compare fields compares the metadata visible to each account. Only compatible same-name custom string, integer and boolean u_ fields are selectable. Verify choices, references and access with the instance administrator.
- Related checks compare visible journal, approval and selected reference records. Reports omit private note text. Empty results can mean insufficient access. Separate testing must establish activity order, authorship and visibility.
- File checks compare parent, name, size, ID and downloaded bytes up to 32 MiB. A replacement ID is blocked. Attachments, journals and approvals are comparison-only.
- Manual review is the default. Use source proposes changes to business fields only. Keep target leaves differing rows untouched. An identity or system field difference prevents overwriting that record. A write that subsequently changes metadata can stop the job after it has already changed the target.
- Pause and stop take effect at request boundaries. Earlier writes remain. On restart, reconnect the same pair, open History and reconcile first. Resume unsent loads only rows known to be unsent, checks for changes and requires a fresh preview. Inspect unconfirmed rows separately. Never replay an uncertain write based only on a missing result.
- History is held in %LOCALAPPDATA%\InstancePort\runs.sqlite. Payloads and recorded outcomes use Windows user data protection. IDs, timestamps and job states can remain visible locally. Optional saved credentials use Windows Credential Manager. Saved hostnames and usernames are in connections.json. CSV and HTML exports are plain text. Restrict access and delete old reports after the agreed retention period.
- Automated reversal is unavailable. Real recovery requires a tested backup and administrator review. A matching record is only a candidate for recovery. Related edits, notifications and external actions need separate review.

## Live validation still required

No live instance was contacted for release testing. New migration opens the existing live connector. It can write to a real destination after confirmation. Use authorized synthetic test instances only. Check visible records against a known inventory and establish an isolated environment before any write. Keep production writes on hold.

The XML pilot uses the source tools in Source/SPRINT-1.md. Preparation creates a synthetic user and incident on a test source. The native import step is manual. Verification is read-only. No successful live XML or Table API preservation result is claimed.

Unfinished release work includes strict write routes for files and journals, broader data and custom table mappings, configuration deployment and backout, retained transaction log restoration, credential continuity, automatic delta checkpoints, live recovery rehearsal, a signed installer, updates and business acceptance. The app does not clone instances. Companies remain excluded.

## Source and offline checks

From the Source folder on Windows with Python 3.12, use a fresh virtual environment.

    py -3.12 -m venv .venv
    .\.venv\Scripts\python -m pip install -e ".[dev,ui,build]"
    .\.venv\Scripts\python -m pytest -q
    .\.venv\Scripts\python -m tools.volume_check
    .\.venv\Scripts\python launcher.py --connections
    .\.venv\Scripts\python -m PyInstaller InstancePort.spec

The Qt package needs a desktop environment with WebEngine support. The Python module namespace remains snmigrate for compatibility with the existing tools. See TEST-RESULTS.txt for the specific checks performed on this build.


## Packaged HTTPS check

After building, run the following from PowerShell in the folder containing InstancePort.exe.

    (Start-Process -FilePath .\InstancePort.exe -ArgumentList '--check-https' -Wait -PassThru -WindowStyle Hidden).ExitCode

Zero means the HTTPS client initialized locally. Code 3 means initialization failed. This check sends no credentials or requests. It does not test remote authentication. Keep the complete _internal directory with the executable.

## Search the source in step 2

Enter UMS Student and click Search source. Select a result by its internal name. Searches show up to 100 visible sys_db_object matches. With restricted catalog access, type the exact u_ or x_ name and select it directly. Remove selected tables by clicking their chips. Load records and review the validation results before approving writes.

Custom record migration supports standalone tables already defined on both sides. Matching uses sys_id only. Check for business duplicates with different IDs manually. Account-visible scalar fields and single references are checked. Unsupported types, unresolved references, read-only fields, inherited classes and schema drift may block transfer. Compare attachments separately on supported task tables. No definitions are installed.

Scripts and logs offers a separate local JSON export of selected fields for up to 100 newest visible matches. Protect these files as sensitive. Exports are not deployable update sets. Use reviewed ServiceNow update sets for supported configuration and script changes. Catalog-only tables have no direct write path.
