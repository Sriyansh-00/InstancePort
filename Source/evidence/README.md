# Evidence folder

Layout: `evidence/<phase>/<test-id>/<run>/`

Each test folder holds sanitized request/response pairs (`NNN-METHOD-path.json`),
a `result.json` with the verdict, and any comparison output. Authorization headers,
passwords, tokens and registered secrets are redacted before anything is written.
Only synthetic data from the test PDIs may ever land here.

Verdicts: `verified`, `blocked`, `dependent` (needs a prerequisite).
