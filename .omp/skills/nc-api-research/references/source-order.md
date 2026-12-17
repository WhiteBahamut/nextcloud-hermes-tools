# Source order for Nextcloud / Hermes API research

Use in this order; stop at the first source that answers the question. Web-search
summaries and the wiki are LAST — confirm every claim against a primary source below.
Pin whatever you rely on with `../scripts/pin_upstream.py` before quoting it.

1. **Live server truth** (when a server is configured): `/status.php` via the
   `nc_version` tool, and `nc_ocs GET cloud/capabilities` — server version plus
   installed apps and their API versions (Talk v4, Notes v1, search providers, …).
2. **App-store platform API** (machine-readable app inventory per server version):
   `https://apps.nextcloud.com/api/v1/platform/<ver>/apps.json` — which apps and
   versions exist for a given Nextcloud release.
3. **Pinned upstream bytes at version tags / per-major branches**:
   - OCS OpenAPI spec: `https://raw.githubusercontent.com/nextcloud/server/v<X.Y.Z>/openapi.json`
   - App API specs at app tags (spreed, notes, activity, deck, …):
     `https://raw.githubusercontent.com/nextcloud/<app>/v<ver>/…`
   - Docs per major: `https://raw.githubusercontent.com/nextcloud/documentation/stable<major>/developer_manual/…`
   - Hermes host: pinned commit source
     `https://raw.githubusercontent.com/NousResearch/hermes-agent/<sha>/hermes_cli/plugins*.py`
     and `hermes_cli/data/plugin_api.json` (rendered as `plugins/public-api.md`);
     docs site `https://hermes-agent.nousresearch.com/docs/developer-guide/plugins`.
4. **Release notes / changelog assets**:
   `https://github.com/nextcloud/server/releases` and
   `https://github.com/nextcloud/<app>/releases` — grep `deprecated|removed|breaking`.
5. **Last resort**: the nextcloud/server wiki (Maintenance and Release Schedule) and
   docs.nextcloud.com — re-confirm any version table against a primary source above.
