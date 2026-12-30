"""Read-only checks for the desktop client. Never persist response bodies."""

import hashlib
import re
from collections.abc import Callable
from datetime import UTC, datetime

import httpx

TABLES = ("sys_user", "problem", "incident", "change_request")


_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_SUFFIX = ".service-now.com"


def hostname(value: str) -> str:
    raw = value.strip().lower()
    name = raw.removeprefix("https://").removesuffix("/")
    if raw.startswith("https://"):
        authority = re.split(r"[/?#]", raw[8:], maxsplit=1)[0]
        if authority.endswith(_SUFFIX):
            name = authority
    if name.endswith(_SUFFIX):
        name = name.removesuffix(_SUFFIX)
    elif name.endswith("service-now.com"):
        prefix = name.removesuffix("service-now.com")
        if re.fullmatch(_LABEL, prefix):
            raise ValueError(
                f"Missing dot after {prefix}. Check that {prefix}{_SUFFIX} is your instance."
            )
    if not re.fullmatch(_LABEL, name):
        raise ValueError("Enter an instance name or an HTTPS service-now.com URL.")
    return name + _SUFFIX


def reference(host: str, user: str) -> str:
    # Bind saved credentials to the exact account and host, even after editing a form.
    digest = hashlib.sha256(f"{host}/{user}".encode()).hexdigest()
    return digest


def rejection(response: httpx.Response) -> str:
    # Translate known response signals without displaying arbitrary server text.
    text = response.text[:4096].lower()
    challenge = response.headers.get("WWW-Authenticate", "").lower()
    if "locked out" in text or "account locked" in text:
        return "401 - Account lock reported. Stop attempts and contact the instance owner."
    if "multi-factor" in text or "mfa" in text or "multifactor" in text:
        return "401 - Server mentions MFA. Check API sign-in requirements for this account."
    if "bearer" in challenge and "basic" not in challenge:
        return "401 - Server did not offer password sign-in. Check API access."
    if "basic" in text and any(k in text for k in ("disabled", "blocked", "not allowed")):
        return "401 - Server reports a Basic sign-in restriction. Review account access."
    if "text/html" in response.headers.get("content-type", "").lower():
        return "401 - HTML response. Check instance availability, SSO and gateway policy."
    if "password expired" in text or "password has expired" in text:
        return "401 - Server reports an expired instance password."
    return "401 - API sign-in failed. The server did not specify a User ID or password issue."


def probe(
    host: str,
    user: str,
    password: str,
    report: Callable[[int, str], None],
    *,
    linked_email: str = "",
    verified: dict[str, str] | None = None,
) -> str:
    try:
        return _probe(host, user, password, report, linked_email=linked_email, verified=verified)
    except FileNotFoundError:
        report(0, "Missing HTTPS certificate file. Check the app installation and SSL_CERT_FILE.")
        return "HTTPS setup failed"
    except PermissionError:
        report(0, "Windows denied file access during connection setup.")
        return "Access denied during setup"


def _probe(
    host: str,
    user: str,
    password: str,
    report: Callable[[int, str], None],
    *,
    linked_email: str = "",
    verified: dict[str, str] | None = None,
) -> str:
    origin = "https://" + hostname(host)
    user = user.strip()
    if not re.fullmatch(r"[A-Za-z0-9@_.+-]+", user):
        return "Check username"
    if not password:
        return "Password required"
    if linked_email and not re.fullmatch(r"[A-Za-z0-9_.+-]+@[A-Za-z0-9.-]+", linked_email):
        return "Check linked email"
    matched = False
    limited = False
    with httpx.Client(
        base_url=origin,
        auth=httpx.BasicAuth(user, password),
        timeout=12,
        headers={"Accept": "application/json"},
        follow_redirects=False,
    ) as client:
        for i, table in enumerate(TABLES):
            fields = ["sys_id"]
            params = {"sysparm_limit": "1", "sysparm_exclude_reference_link": "true"}
            if table == "sys_user":
                params["sysparm_query"] = "user_name=" + user
                fields.append("user_name")
                params["sysparm_limit"] = "2"
                if linked_email:
                    params["sysparm_query"] = (
                        "user_name=" + linked_email + "^ORemail=" + linked_email
                    )
                elif "@" in user:
                    params["sysparm_query"] += "^ORemail=" + user
                if linked_email or "@" in user or verified is not None:
                    fields.append("email")
                params["sysparm_display_value"] = "false"
            params["sysparm_fields"] = ",".join(fields)
            try:
                r = client.get("/api/now/table/" + table, params=params)
            except httpx.TimeoutException:
                report(i, "Timed out")
                return "Timed out"
            except httpx.HTTPError:
                report(i, "Network or TLS error")
                return "Connection failed"
            if r.status_code == 401:
                if matched:
                    report(i, "401 - Account verified earlier. Check API access to this table.")
                    return "Table access rejected"
                stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
                transaction = r.headers.get("X-Transaction-ID", "")
                ref = (
                    f" / transaction {transaction}"
                    if re.fullmatch(r"[a-fA-F0-9]{8,32}", transaction)
                    else ""
                )
                report(i, f"{rejection(r)} [{stamp}{ref}]")
                return "Sign-in rejected"
            if r.status_code == 403:
                limited = True
                report(i, "403   Access denied")
                continue
            if r.is_redirect:
                report(i, "Redirected. Check instance URL and SSO settings.")
                return "Login redirect"
            if r.status_code != 200:
                report(i, f"HTTP {r.status_code}   Check instance")
                return "Check instance"
            try:
                rows = r.json()["result"]
                if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                report(i, "Unexpected response")
                return "Check instance"
            if i == 0 and rows:
                if len(rows) != 1 or r.headers.get("X-Total-Count", "1").strip() != "1":
                    report(i, "Multiple matches. Use a unique ServiceNow User ID.")
                    return "Ambiguous account"
                record = rows[0]
                exact = str(record.get("user_name") or "").casefold() == user.casefold()
                address = str(record.get("email") or "").strip().casefold()
                if linked_email and (not exact or address != linked_email.casefold()):
                    report(
                        i, "The saved email link changed. Sign in with the User ID and save again."
                    )
                    return "Check account"
                email = "@" in user and address == user.casefold()
                if (
                    verified is not None
                    and exact
                    and "@" not in user
                    and re.fullmatch(r"[a-z0-9_.+-]+@[a-z0-9.-]+", address)
                    and record.get("sys_id")
                ):
                    verified["email_key"] = reference(hostname(host), address)
                if not record.get("sys_id") or not (exact or email):
                    report(i, "Account mismatch or required identity fields hidden")
                    return "Check account"
                matched = True
                report(i, "200   Account found" if exact else "200   Email matched")
            elif not rows:
                limited = True
                report(i, "200   No visible rows")
            elif not all(row.get(f) for row in rows for f in fields):
                limited = True
                report(i, "200   Missing fields")
            else:
                report(i, "200   Readable")
    if not matched:
        return "Cannot verify sys_user access"
    return "Limited access" if limited else "Checks passed"
