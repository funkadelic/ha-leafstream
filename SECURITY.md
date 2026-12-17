# Security policy

## Supported versions

Only the latest release gets security fixes. To stay current, update Leafstream in the Marketplace, or in HACS before Home Assistant 2026.11.

## Reporting a vulnerability

Report it privately through GitHub: <https://github.com/funkadelic/ha-leafstream/security/advisories/new>. Please don't open a public issue for a suspected vulnerability.

Include your Leafstream and Home Assistant versions, the steps to reproduce it, and what happened. Remove your Nanoleaf token from any logs or captures first.

One person maintains Leafstream in their spare time, so there is no guaranteed response or fix time.

## Known limits

These come from the protocols Leafstream uses, so they don't need a report:

- **DDP has no authentication.** Any device that can reach UDP port 4048 on the Home Assistant host can send frames to the lights, and a source IP address can be forged.
- **The Nanoleaf local API uses plain HTTP.** Anyone who can watch traffic between Home Assistant and the Nanoleaf controller can read the token.

[Network security](README.md#network-security) in the README covers how to limit both.

Do report a Nanoleaf token that shows up in logs, error messages or a diagnostics download, or a network packet that crashes Leafstream or affects anything beyond the lights.
