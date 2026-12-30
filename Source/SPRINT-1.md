# InstancePort Sprint 1

## Strict verification

Compare the full mapped record, including the five creation and update fields. Blank system values block preview. Updates are allowed only for business fields when the original system fields already agree. Even an approved PATCH can change metadata. A mismatch stops the job after the write. Inspect the target before retrying. There is no automatic rollback. A newer source timestamp cannot override this rule.

Attachments are comparison-only. An exact match requires the same ID, parent, name, size and bytes. No new files are uploaded. Partial history flags blocked rows, retained target differences and exclusions. Completed describes this selection and mapped fields only. Export session reports before closing.

## Native XML pilot T1b

This test covers one synthetic inactive, locked caller and a linked incident. It checks a manual native import. Attachments, journals, batch migration and automated XML transport remain separate tests.

Use two authorized, isolated developer instances with synthetic data only. Disable outbound effects in the test environments. Confirm the source account can create and read these test records and both accounts can see the identity fields and query users and tasks. The target API account needs read access only. Use an authorized operator for the native import. Keep exports private, especially user XML. Inspect the export for unrelated data and sensitive fields before import. Stop if anything unexpected is present.

From the extracted folder in PowerShell, using Python 3.12 on Windows, replace the two example hosts and user IDs.

```powershell
py -3.12 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -e ".[dev]"
& $python -m pytest -q
$pilot = @(
  "--run", "pilot01",
  "--source-url", "https://dev123456.service-now.com",
  "--source-user", "source_operator",
  "--target-url", "https://dev654321.service-now.com",
  "--target-user", "target_reader"
)
& $python -m tools.feasibility.t1b prepare --create-synthetic @pilot
```

1. Enter passwords at the hidden prompts. Preparation writes only to the source instance. It refuses a reused run directory and checks for target collisions. On failure stop and inspect both instances for partial records using the marker in the fixture. Never blindly repeat a write.
2. Inspect `evidence/phase-1/T1b-native-xml/pilot01/fixture.json`. Record the instance builds and account roles separately. The fixture lists both IDs, the unique marker and baseline values. Continue only with verdict `awaiting_native_import`.
3. Using the source native XML export action, export only the specified sys_user and incident records separately. Check the IDs and marker. Confirm that the target still has no matching IDs, username or incident number. Import the user XML first through the target native XML import action. Confirm the account is inactive and locked. Then import the incident. Do not edit either record. Wait for background processing to settle.
4. In the same shell run the read-only comparison.

```powershell
& $python -m tools.feasibility.t1b verify @pilot
$LASTEXITCODE
Get-Content .\evidence\phase-1\T1b-native-xml\pilot01\result.json
```

Require both exit code 0 and a fresh `verified_manual_only` result. Code 3 means blocked. Code 2 indicates argument errors. Never rely on an old result if a command failed. Verification compares the baseline with both current records, checks target uniqueness, and includes IDs, creator, updater, timestamps, modification counts, caller link, number, account flags and test markers. Missing or unreadable records block verification. Preserve a private copy of each result before repeating verification.

5. After evidence review, have the test administrator remove only the identified synthetic records, incident first and caller second, on each instance after checking IDs, marker and dependencies. The tool performs no deletes. Dispose of XML exports under the test environment retention policy.
