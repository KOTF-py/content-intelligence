# Connect marketing accounts in Content Intelligence

Open **Search queries** and choose a project. A signed-in project admin can connect one account or property per source. Members can read the project's reports. There are no files to prepare or upload.

Start with **Google Search Console**. **Google Analytics 4** and **WordPress** are experimental. Verify their results against the source before acting on them.

Use your own accounts and credentials. The [personal use license](../LICENSE) does not cover work for a business, client or organization, even for testing. Email [reda@scabera.com](mailto:reda@scabera.com) for separate licensing. You can also arrange help connecting accounts or deploying in your environment. Do not send credentials.

## Self-hosted installation

The installer creates the encryption key and exact callback address in `.csip/server.env`. Keep that key. Set `CSIP_GOOGLE_CLIENT_ID` and `CSIP_GOOGLE_CLIENT_SECRET` or approved WordPress origins in that file. Restart using the original installation command. Skip the manual deployment section below.

For the default Docker installation, register `http://127.0.0.1:3000/search` as the Google web client redirect URI. Use the exact `CSIP_GOOGLE_REDIRECT_URI` in your installation if you chose a different port or origin. Enable the Search Console API in your Google Cloud project. If you also use Analytics, enable Google Analytics Admin API and Google Analytics Data API in the same project. Add the account you will use as a test user if the consent screen is in external testing. Google [limits refresh tokens for these scopes to seven days in external testing](https://developers.google.com/identity/protocols/oauth2#expiration). Plan to reconnect during a longer trial.

For WordPress use a canonical HTTPS origin such as `https://blog.example.com` in `CSIP_WORDPRESS_ORIGINS`. Use a site with published posts or pages and a working REST API. Enter the dedicated reader's username and application password in Content Intelligence only. Keep real credentials out of support messages, logs and source archives.

## Other deployments with a manually configured API

1. Use a private HTTPS frontend, a persistent PostgreSQL database and authenticated Content Intelligence sessions. Keep anonymous access and debug mode disabled. Back up the database before applying Alembic migrations through the current head. Keep the API running so the scheduler can poll for due work.
2. Generate a unique Fernet key in a private environment with the backend dependencies installed. Save it as `CSIP_CONNECTOR_KEY` in the server secret manager. Give all API replicas the same key. Keep it separate from the database backup. Losing or replacing it requires reconnecting accounts.

   ```sh
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

3. For Google, enable Search Console, Google Analytics Admin and Google Analytics Data in a private Google Cloud project. Configure the consent audience and authorized users. Register a web OAuth client. Set the exact redirect URI to the frontend origin followed by `/search`, without a trailing slash. The browser must start and finish on that same origin. Only loopback development may use HTTP, for example `http://localhost:3000/search`. Set `CSIP_GOOGLE_CLIENT_ID`, `CSIP_GOOGLE_CLIENT_SECRET` and `CSIP_GOOGLE_REDIRECT_URI` on the API. Allow read-only Search Console and Analytics scopes. Review the consent configuration and token lifetime before relying on unattended refresh.
4. For self-hosted WordPress, set `CSIP_WORDPRESS_ORIGINS` to a comma-separated list of trusted HTTPS site origins, such as `https://blog.example.com`. Use canonical domains with no path, port or redirect. Allow outbound HTTPS only to trusted destinations. The WordPress REST API must accept application passwords and pass the Authorization header through to WordPress.
5. Set `CSIP_CONNECTOR_SCHEDULER=true` and restart the API. Keep secrets out of frontend variables, Git and logs. Disable request body logging and query-string capture for OAuth callbacks in any upstream proxy, tracing or analytics tools. Restrict database and backup access. Credentials are encrypted by Content Intelligence. Reports and property names are readable in the database.

## Connect inside Search queries

- **Search Console**. Click Connect, approve the read-only Google prompt, choose an accessible property and confirm. Use the site you plan to review.
- **Google Analytics 4 (experimental)**. Connect Google separately. Select the property and one of its verified web streams. The picker selects a unique exact match to the project and Search Console hosts when available. If no stream matches, check the Google account and property first. A saved address alone does not establish that Google has a stream for it. If a previously saved stream is missing, sync stops before fetching traffic. Reconnect with the property that owns the site. The www and bare hosts remain distinct. Change property keeps the previous link until the new report passes validation. This restricts landing pages to the relevant host. Check the hostname if the organic results are empty.
- **WordPress (experimental)**. Choose an approved site. Enter a dedicated low-privilege subscriber username and an application password generated just for Content Intelligence. Never use your main login password. The connector reads published posts and pages.

Content Intelligence queues the first sync on connection. Leave the browser closed if you like. Successful jobs run again 24 hours later. **Sync now** queues an early run. **Pause** retains the snapshot. **Resume** queues a refresh. **Disconnect** removes the saved account and report from this project. To revoke access at the provider, remove the WordPress application password or review the Google account grant separately. Revoking a shared grant can affect other projects.

## Use the results

Start with Search Console to find queries where a page attracts impressions but few clicks. Use GA4 organic landing-page sessions and session key event rate to see how organic visitors interact with that page. Check WordPress publication and edit dates before suggesting a refresh. Page-level measures do not prove which search query converted. Compare sync times before combining reports.

Google reports request 28 days ending three days before the current UTC date. Provider reporting time zones can differ. Search Console requests up to 1,000 query and page rows. GA4 and WordPress use bounded extracts. Partial results are not site totals. WordPress reflects the latest inventory, outside the Google date window.

A verified GA4 report with no eligible landing pages shows the host and reporting period. Check data collection, the exact hostname and whether organic traffic has reached the reporting window. On a temporary failure Content Intelligence retains the last successful report and retries with backoff. Check the last sync time. If access expires or permission is denied, check permissions and reconnect. If a Google sign-in expires before property selection, start again in the same tab. If every source stays queued, check the API process, scheduler setting, migrations and encryption key.

## Provider references

[Google web OAuth](https://developers.google.com/identity/protocols/oauth2/web-server) · [Search Console sites](https://developers.google.com/webmaster-tools/v1/sites/list) · [Analytics account summaries](https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1beta/accountSummaries/list) · [GA4 reports](https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/runReport) · [WordPress authentication](https://developer.wordpress.org/rest-api/using-the-rest-api/authentication/)
