# PWABuilder → Android TWA

This folder documents packaging the Bark PWA for the Google Play Store via [PWABuilder](https://www.pwabuilder.com/) Trusted Web Activity (TWA).

## Prerequisites

1. Deploy the PWA at a **stable HTTPS origin** (Tailscale funnel, Cloudflare Tunnel, or reverse proxy with TLS).
2. Run the Lighthouse PWA audit gate:

   ```bash
   cd web
   npm run lighthouse:pwa
   ```

   Target: PWA score ≥ 90 before packaging.

3. Replace placeholder icons in `static/icons/` with production assets (192px, 512px, maskable 512px).

## Generate TWA package

1. Open [PWABuilder](https://www.pwabuilder.com/) and enter your deployed PWA URL.
2. Run the report; fix any manifest or service worker gaps.
3. Choose **Android** → **Generate** → download the TWA project.
4. Extract to `web/pwabuilder/` (gitignored) for local signing builds.

Alternatively use the CLI:

```bash
npx @pwabuilder/cli https://your-bark-host.example.com
```

## Digital Asset Links (required)

Google verifies that your Android app owns the web origin. The backend must serve:

`/.well-known/assetlinks.json`

Example (replace package name and SHA-256 fingerprint from your signing key):

```json
[
  {
    "relation": ["delegate_permission/common.handle_all_urls"],
    "target": {
      "namespace": "android_app",
      "package_name": "com.example.bark",
      "sha256_cert_fingerprints": [
        "AB:CD:EF:..."
      ]
    }
  }
]
```

Verify with [Google's Statement List Generator and Tester](https://developers.google.com/digital-asset-links/tools/generator).

FastAPI should serve this file from `src/bark/web/` (see backend plan). Vite dev proxies `/.well-known` to `localhost:8080`.

## Signing and sideload

1. Open the generated Android Studio project under `web/pwabuilder/`.
2. Build a signed APK/AAB with your keystore.
3. For personal use, sideload the APK; for Play Store, upload the AAB.

## Post-install checks

- Push notifications with **Approve / Deny** actions work inside the TWA shell.
- `display: standalone` — no browser URL bar.
- Deep links from manifest shortcuts (`/?action=new-thread`, `/?action=approvals`) open correctly.

## Notes

- TWA is a Chrome Custom Tab wrapper — same codebase as the installed PWA.
- Keep `theme_color` and `background_color` aligned with `--bark-bg-base` (`#0a0a0b`).
- Do not commit signing keys or generated `pwabuilder/` output; add to `.gitignore` if needed.
