# 0048 – Optional TLS certificate check for picture addresses

- Status: accepted
- Date: 2026-12-18

## Context

Webcams and single pictures on an HTTPS address often use a self-signed certificate,
especially in a home network. Python's urllib refuses such a certificate, so the frame
cannot load the picture.

## Decision

- `Source.verify_tls` (default true) applies to `image_url` sources. Settings for an
  image address shows “Verify the HTTPS certificate”; switching it off loads the address
  with an SSL context without hostname or certificate validation.
- `sources/download.py` uses the context for `fetch_image` and `test_image`; the cache and
  connection test pass the source setting. TLS verification stays on everywhere else.
- Help and README warn to disable it only for trusted addresses in the own network.

## Consequences

Self-signed cameras work without installing a certificate on the frame. A wrong or
attacked server for that one address cannot be detected while the option is off; other
sources and all HTTPS pages keep the normal check.

## Alternatives considered

- **One global switch** – would weaken every source instead of the chosen camera.
- **Install a custom CA bundle on the Pi** – too much work for a private camera address.
