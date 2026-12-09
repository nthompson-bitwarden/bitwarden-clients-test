"""Generate local-only installation settings; never overwrite an existing installation."""

import json
import os
from pathlib import Path
import secrets
import sys
import urllib.request
import uuid

DEFAULT_LITE_IMAGE = (
    "ghcr.io/bitwarden/lite@"
    "sha256:89c1844364fa6fe09e145e73b035c0e01d6194d317fb10853e30bc672a4648fb"
)


def write_env(path, values):
    # Compose's env-file parser supports single-quoted literal values.
    path.write_text("".join(f"{key}='{str(value).replace(chr(39), chr(92) + chr(39))}'\n"
                            for key, value in values.items()))
    path.chmod(0o600)


def read_web_client_version():
    package_json = Path(__file__).resolve().parents[2] / "apps" / "web" / "package.json"
    if not package_json.is_file():
        return None
    try:
        version = json.loads(package_json.read_text()).get("version")
        return version if isinstance(version, str) and version.strip() else None
    except (OSError, ValueError):
        return None


def fetch_remote_feature_flags(url):
    headers = {
        "bitwarden-client-name": "web",
        "device-type": "9",
    }
    version = read_web_client_version()
    if version:
        headers["bitwarden-client-version"] = version
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.loads(response.read())
    feature_states = payload.get("featureStates")
    if not isinstance(feature_states, dict):
        raise ValueError(f"Remote config at {url} did not return a featureStates object")
    return feature_states


def write_flags_env(path, raw_json, remote_url=""):
    if raw_json and raw_json.strip():
        parsed = json.loads(raw_json)
        if not isinstance(parsed, dict):
            raise ValueError("E2E_FEATURE_FLAGS must be a JSON object")
    elif remote_url and remote_url.strip():
        parsed = fetch_remote_feature_flags(remote_url.strip())
        print(f"Loaded {len(parsed)} feature flag(s) from {remote_url.strip()}.", flush=True)
    else:
        path.write_text("")
        path.chmod(0o600)
        return
    lines = []
    for key, value in parsed.items():
        if not isinstance(key, str) or not key.strip() or any(c in key for c in "=\r\n"):
            raise ValueError(f"Invalid feature flag key: {key!r}")
        if isinstance(value, bool):
            formatted = "true" if value else "false"
        elif isinstance(value, (int, float, str)):
            formatted = str(value)
        else:
            raise ValueError(f"Invalid feature flag value for {key!r}")
        if any(c in formatted for c in "\r\n"):
            raise ValueError(f"Invalid feature flag value for {key!r}")
        lines.append(f"Features__FlagValues__{key}={formatted}\n")
    path.write_text("".join(lines))
    path.chmod(0o600)


def configure(state):
    state.mkdir(parents=True, exist_ok=True)
    state.chmod(0o700)
    settings_path = state / "settings.json"
    if settings_path.exists():
        settings = json.loads(settings_path.read_text())
    else:
        settings = {
            "E2E_SERVER_PORT": os.environ.get("E2E_SERVER_PORT", "18090"),
            "E2E_MAIL_PORT": os.environ.get("E2E_MAIL_PORT", "18091"),
            "E2E_SEEDER_PORT": os.environ.get("E2E_SEEDER_PORT", "18092"),
            "E2E_LITE_IMAGE": os.environ.get("E2E_LITE_IMAGE", DEFAULT_LITE_IMAGE),
            "E2E_DB_DATABASE": os.environ.get("E2E_DB_DATABASE", "bitwarden_vault"),
            "E2E_DB_USERNAME": os.environ.get("E2E_DB_USERNAME", "bitwarden"),
            "E2E_DB_PASSWORD": "E2e!" + secrets.token_hex(24),
            "E2E_SEEDER_API_PASSWORD": secrets.token_hex(32),
            "installation_id": os.environ.get("BW_INSTALLATION_ID", str(uuid.uuid4())),
            "installation_key": os.environ.get("BW_INSTALLATION_KEY", secrets.token_hex(32)),
            "internal_key": secrets.token_hex(32),
        }
    settings.setdefault("E2E_WEB_PORT", os.environ.get("E2E_WEB_PORT", "18080"))
    settings.setdefault("E2E_LITE_IMAGE", os.environ.get("E2E_LITE_IMAGE", DEFAULT_LITE_IMAGE))
    settings.setdefault("E2E_DB_DATABASE", os.environ.get("E2E_DB_DATABASE", "bitwarden_vault"))
    settings.setdefault("E2E_DB_USERNAME", os.environ.get("E2E_DB_USERNAME", "bitwarden"))
    ports = ("E2E_SERVER_PORT", "E2E_MAIL_PORT", "E2E_SEEDER_PORT", "E2E_WEB_PORT")
    for key in ports:
        if not 1 <= int(settings[key]) <= 65535:
            raise ValueError(f"Invalid {key}")
    if len({int(settings[key]) for key in ports}) != len(ports):
        raise ValueError("Server, mail, Seeder API, and development Web ports must differ")
    uuid.UUID(settings["installation_id"])
    for key in ("E2E_DB_PASSWORD", "E2E_DB_USERNAME", "E2E_DB_DATABASE",
                "E2E_SEEDER_API_PASSWORD", "installation_key", "internal_key", "E2E_LITE_IMAGE"):
        if not isinstance(settings[key], str) or not settings[key].strip() or any(c in settings[key] for c in "\r\n"):
            raise ValueError(f"Invalid {key}")
    settings_path.write_text(json.dumps(settings, indent=2) + "\n")
    settings_path.chmod(0o600)

    url = f"http://localhost:{settings['E2E_SERVER_PORT']}"
    web_url = f"https://localhost:{settings['E2E_WEB_PORT']}"
    shared = {
        "globalSettings__internalIdentityKey": settings["internal_key"],
        "globalSettings__oidcIdentityClientKey": settings["internal_key"],
        "globalSettings__duo__aKey": settings["internal_key"],
        "globalSettings__testPlayIdTrackingEnabled": "true",
        "globalSettings__enableCloudCommunication": "false",
    }
    lite = {
        **shared,
        "BW_DOMAIN": f"localhost:{settings['E2E_SERVER_PORT']}",
        "BW_ENABLE_SSL": "false",
        "BACKUP_DB": "0",
        "BW_DB_PROVIDER": "postgresql",
        "BW_DB_SERVER": "db",
        "BW_DB_PORT": "5432",
        "BW_DB_DATABASE": settings["E2E_DB_DATABASE"],
        "BW_DB_USERNAME": settings["E2E_DB_USERNAME"],
        "BW_DB_PASSWORD": settings["E2E_DB_PASSWORD"],
        "BW_INSTALLATION_ID": settings["installation_id"],
        "BW_INSTALLATION_KEY": settings["installation_key"],
        "BW_ENABLE_EVENTS": "true",
        "globalSettings__mail__replyToEmail": "e2e@example.com",
        "globalSettings__mail__smtp__host": "mail",
        "globalSettings__mail__smtp__port": "1025",
        "globalSettings__mail__smtp__ssl": "false",
        "globalSettings__disableUserRegistration": "false",
        "globalSettings__pushRelayBaseUri": "",
        "globalSettings__baseServiceUri__vault": web_url,
        # The development vault and bitwarden/lite use the same localhost relying party.
        "globalSettings__fido2__origins__0": url,
        "globalSettings__fido2__origins__1": web_url,
        # Preserve the extension origins included by the upstream default FIDO configuration.
        "globalSettings__fido2__origins__2": "chrome-extension://nngceckbapebfimnlniiiahkandclblb/",
        "globalSettings__fido2__origins__3": "chrome-extension://hccnnhgbibccigepcmlgppchkpfdophk/",
        "globalSettings__fido2__origins__4": "chrome-extension://jbkfoedolllekgbhcbcoahefnbanhhlh/",
        "globalSettings__fido2__origins__5": "chrome-extension://ccnckbpmaceehanjmeomladnmlffdjgn/",
        # Deterministic test-only extension ID derived from e2e/Browser/BrowserExtension.cs.
        "globalSettings__fido2__origins__6": "chrome-extension://ndcjdkoblkmjmnapkmbolgcmphehfkao/",
    }
    seeder = {
        **shared,
        "globalSettings__selfHosted": "true",
        "globalSettings__databaseProvider": "postgresql",
        "globalSettings__postgreSql__connectionString": (
            f"Host=db;Port=5432;Database={settings['E2E_DB_DATABASE']};"
            f"Username={settings['E2E_DB_USERNAME']};Password={settings['E2E_DB_PASSWORD']}"
        ),
        "globalSettings__dataProtection__directory": "/etc/bitwarden/data-protection",
        "globalSettings__installation__id": settings["installation_id"],
        "globalSettings__installation__key": settings["installation_key"],
    }
    # Development appsettings otherwise select Azurite for CLI/API attachments.
    for service in ("attachment", "send", "organizationReport", "storage", "events", "notifications"):
        seeder[f"globalSettings__{service}__connectionString"] = ""

    write_env(state / "lite.env", lite)
    write_env(state / "server.env", seeder)
    write_flags_env(
        state / "flags.env",
        os.environ.get("E2E_FEATURE_FLAGS", ""),
        os.environ.get("E2E_FEATURE_FLAGS_URL", ""),
    )
    write_env(state / "compose.env", {key: value for key, value in settings.items() if key.startswith("E2E_")})
    manifest = {
        "serverUrl": url,
        "mailUrl": f"http://localhost:{settings['E2E_MAIL_PORT']}",
        "seederApiUrl": f"http://localhost:{settings['E2E_SEEDER_PORT']}",
        "seederApiUsername": "e2e",
        "seederApiPassword": settings["E2E_SEEDER_API_PASSWORD"],
    }
    (state / "test-environment.pending.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (state / "test-environment.pending.json").chmod(0o600)


if __name__ == "__main__":
    configure(Path(sys.argv[1]).resolve())
