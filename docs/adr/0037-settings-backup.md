# 0037 – Settings backup as a plain or encrypted file in Settings › System

- Status: accepted
- Date: 2026-12-18

## Context

A frame is set up again or moved to new hardware by copying `/etc/pishow` by hand
(README › Data and backup). That is error-prone for households that do not use the
command line. The configuration belongs in `config.toml`; passwords, the Telegram token,
the admin password hash and the API token belong in `credentials.toml` (mode 0600). A
backup must be able to leave the secrets out, or protect them.

## Decision

- Settings › System has a card "Settings backup" (admin only, ADR 0005).
  - "Download settings" saves a JSON file with a format marker (`pishow-settings`,
    version 1) and the configuration (`config.toml`), without any credentials.
  - "Download with secrets" saves the configuration and the secrets encrypted with a
    password chosen by the user (at least 8 characters, entered twice). Included are the
    admin password hash, the API token, the Telegram bot token and the passwords of the
    picture sources. The session key of the frame is never exported, so restoring keeps
    the sessions of the current frame valid.
  - "Restore settings" accepts either file; a password is needed only for an encrypted
    file. Restoring replaces the configuration, restores the credentials when the file
    has secrets (source passwords only for sources in the restored configuration), and
    syncs remote sources again. Sources that moved drop their old copy or row (as in the
    source settings, ADR 0033); uploaded pictures, cache files and the TLS certificate
    stay.
- Encryption uses only the standard library (ADR 0006): scrypt (`n = 2^14`, `r = 8`,
  `p = 1`) derives an encryption and a MAC key; the ciphertext is XOR with
  HMAC-SHA256(key, nonce || counter); an HMAC-SHA256 tag over the header, salt, nonce and
  ciphertext is checked before decryption. Wrong passwords and damaged files give the
  same error. Bounds on the KDF parameters keep a damaged header from making the Pi
  allocate much memory.
- A restored configuration is validated strictly (invalid fields reject the whole file
  instead of silently keeping parts), and the result is saved through the normal config
  path, so the display reloads and the server picks it up.
- Actions that change the frame use the existing redirect with `?msg=` or
  `?backup_error=`; downloads answer directly with an attachment and `Cache-Control:
  no-store`.

## Consequences

- A frame can be set up again from one file in the web interface; the plain file holds
  paths, addresses and source names, but no passwords or tokens.
- A forgotten backup password cannot be recovered; the encrypted file is unreadable.
- Restoring the admin password and API token changes them on the frame; the current
  browser session stays signed in, other sessions use the same session key.
- A backup of `/etc/pishow` by hand remains possible and remains the full backup
  including `pishow.env` and uploaded pictures.

## Alternatives considered

- **Only `/etc/pishow` as a tar archive** – keeps the files as they are, but needs the
  command line and has no encryption without an extra tool.
- **Encrypt with the `openssl` command** – another external tool and version-dependent
  `enc` options; Python's standard library is already there.
- **A new crypto dependency** – pishow must stay pure Python without a compiler
  (ADR 0006).
- **Always include secrets** – the plain download would leak passwords and tokens.
