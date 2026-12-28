# Run your own Content Intelligence workspace

This installer creates one isolated workspace with one owner. Use a fresh copy from a trusted source. Keep a separate database for each installation. The [license](../LICENSE) covers private, personal, noncommercial use only. Business and organizational use, including internal testing, requires a separate written license from Scabera. Contact [reda@scabera.com](mailto:reda@scabera.com) to discuss licensing, connector setup or deployment.

Keep the existing `.csip` directory and `CSIP_*` environment variable names. They let Content Intelligence reuse your configuration across upgrades.

## One-command Docker installation

Install Python 3.11 or later and Docker with Linux containers. Docker Compose v2 must support `--wait`. The app uses built-in sign-in. You don’t need to install Node.js or sign up for Clerk or an AI service. The first build needs internet access to download images and packages. The self-hosted image uses CPU PyTorch on x86-64 and ARM64. No GPU is required.

On GitHub, choose **Code** then **Download ZIP**. Extract the archive before opening a terminal. Keep the installation folder, including its hidden `.csip` directory. Each new installation receives its own Docker project name and volumes. Upgrades must retain the existing `.csip` directory to reconnect to the original volumes. Earlier installations without a project name retain `csip-private`.

Open a terminal in the extracted folder containing `start.py` and run

```sh
python start.py
```

On Windows you can use `py -3.11 start.py` instead. Use `python3` if that is your Python command. If port 3000 is taken, use `python start.py --port 3030` on first run. A busy port stops a fresh install before it saves any settings. The first successful configuration, including `--check`, fixes the port and callback address. Use the same folder for subsequent starts. The web service binds to loopback. No database or Redis port is published. Do not start the separate development Compose file.

1. Wait for the ready message. Open the exact printed URL. The default is http://127.0.0.1:3000.
2. Enter the private setup code from `.csip/setup-code`. Keep it out of screenshots and logs. Use an email address and a unique passphrase of at least 15 characters. The first account becomes the owner. The code stops working after that account exists.
3. Enter a workspace name. Optionally add a website such as example.org. Content Intelligence creates the first project without crawling the site.
4. Open **Search queries** and connect a property to see its reports. Data stays empty until the first sync.

**For separately licensed teams only.** Under **Settings → Team**, invite teammates as viewers, editors or admins. Send the one-use code through a private channel. The recipient chooses **Have an invitation code?** and enters the same email. Codes expire in 24 hours. Email is a sign-in identifier. Content Intelligence does not send or verify email. Disable a member to end their sessions and cancel invitations.

After successful owner creation, discard the spent setup code file. Keep the rest of `.csip` private. Install inside a folder accessible only to the service owner. On Windows check the folder's Security tab and inherited permissions before installation. On Unix restrict the directory to mode 0700 and secret files to 0600. Existing permissions are not reset by the installer. Never share the installed folder or output from Docker inspection commands.

## Connect real data when ready

Edit `.csip/server.env` privately on the host. Keep one unquoted KEY=value per line. Keep the existing connector key. Never put credentials in the frontend or Git. Restart after editing. [Marketing account setup](MARKETING_CONNECTORS.md) covers the provider-side steps. No CSV imports are required.

- Search Console and Google Analytics 4 (experimental) use your own Google OAuth client with separate grants. Register the exact CSIP_GOOGLE_REDIRECT_URI, then set CSIP_GOOGLE_CLIENT_ID and CSIP_GOOGLE_CLIENT_SECRET. Connect each property inside Search queries.
- For WordPress (experimental), set `CSIP_WORDPRESS_ORIGINS`. Connect with a dedicated low-privilege username and application password.
- Cloud generation can use `CSIP_OPENAI_API_KEY`. Local generation requires no API key. Paid keyword enrichment needs DataForSEO credentials. The local embedding model may download weights when first used. Review provider data handling and costs before using these features. Do not enable external services for a restricted workspace without approval.

## Local indexing

Crawls use a separate embedding model to index pages. The default `BAAI/bge-m3` runs locally and produces 1,024 values per chunk. Ollama is optional and does not provide these embeddings. The first run downloads about 2.3 GB of model files. The self-hosted Compose file shares a persistent model cache between the API and worker.

To prepare before going offline, run the following in a connected environment as the same user that runs Content Intelligence. For native installations use the Python interpreter in `.csip/venv`. For Docker, start the stack and run the Docker command instead. Neither check requires a website crawl.

~~~sh
python -c "from sentence_transformers import SentenceTransformer as ST; print(ST('BAAI/bge-m3').get_sentence_embedding_dimension())"
~~~

~~~sh
docker compose --env-file .csip/compose.env -f compose.selfhost.yml exec worker python -c "from sentence_transformers import SentenceTransformer as ST; print(ST('BAAI/bge-m3').get_sentence_embedding_dimension())"
~~~

Expect `1024`. For an isolated host, transfer the prepared model cache privately to the same cache location and repeat the check offline. With `HF_HUB_OFFLINE=1` the local loader requires cached weights. If indexing failed, open the project and choose **Retry Crawl**. The previous run stays in the history. Check the latest page and chunk counts.

## Topic coverage

The coverage worker counts a passage if it contains the topic phrase or if its cosine similarity meets `CSIP_COVERAGE_MIN_VECTOR_SCORE`. The default of `0.52` is a starting point for BGE-M3. It permits paraphrases. Scores vary by embedding model and subject. Check a known example, a paraphrase and an unrelated topic on your own content before using coverage to prioritize edits. Raise the threshold if unrelated passages count. Lower it if genuine paraphrases disappear.

After an upgrade or threshold change, run **Analyze** again. Old scores remain until the next run. Coverage is a heuristic about indexed passages. It cannot establish that a page answers a question correctly.

## Local AI generation

The owner chooses **Off**, **Local with Ollama**, or **Cloud API** under **Settings → AI generation**. Without a configured provider, a new workspace starts with generation off. Existing server credentials remain usable until the owner overrides them. The choice applies to everyone in the workspace. Personal password changes stay in **Account**. Usage, billing and system health are tabs in Settings.

1. Run [Ollama](https://docs.ollama.com/faq) on the Content Intelligence host. Use a trusted local chat model with JSON support, for example `ollama pull qwen3.5:4b`. This downloads the weights. Set `OLLAMA_NO_CLOUD=1` before starting Ollama to disable its cloud features.
2. Check the connection from both the API and worker. Native installations use `127.0.0.1:11434`. New Docker Desktop installs use `host.docker.internal:11434`. On an older Docker install, set `CSIP_OLLAMA_HOST=host.docker.internal` in `.csip/server.env` and restart. If host routing is unavailable, use a trusted Ollama service on the private Compose network named `ollama` and set `CSIP_OLLAMA_HOST=ollama`. Do not publish port 11434. In a container, loopback points to the container itself.
3. Choose **Local with Ollama**, refresh the installed list, select a model, then choose **Test and save**. The test asks for a small JSON object with no workspace content. A failed test leaves the previous selection active. A successful choice persists in PostgreSQL and applies to subsequent calls without a restart.
4. Keep Ollama running while generating topics or strategy. Content Intelligence uses the [chat API](https://docs.ollama.com/api/chat) with local model checks. If generation fails, Content Intelligence can use its existing rule-based analysis. It never retries a local prompt with OpenAI or Anthropic. Check the provider recorded on the strategy run.

Keep the default local embeddings for this mode. OpenAI embeddings prevent local mode selection. The local embedding model may need a separate download. AI provider selection does not disconnect marketing accounts or stop scheduled sync. A cloud key belongs only in the private server configuration. Cloud generation can send prompts to the configured provider and incur charges.

## Forgot your password?

Select **Forgot password?** on the sign-in screen for these instructions. This self-hosted installation uses an email address to identify the account. It does not send reset emails.

**Workspace owner**

1. Leave Content Intelligence running. On the host computer, open the installation folder that contains `start.py` and your existing `.csip` directory.
2. On Windows, double-click `scripts/reset-password.cmd`. On any system, you can instead open a terminal in the installation folder and run `python start.py --recover-owner`. The command detects Docker or native mode automatically.
3. Enter the owner email. Type a new password of 15 to 256 characters twice. The terminal hides each keystroke. Keep passwords out of command arguments, screenshots and support requests.
4. After the confirmation, return to the sign-in screen and use the new password. The reset ends all owner sessions. Projects, stored connections and team accounts stay in place.

**Team member**

Ask the owner to disable your account in **Settings → Team**, then invite the same email again with the appropriate role. Use **Have an invitation code?** and the new code to set a password. The owner should send the code privately.

## Operations

- Run `python start.py` again after changing settings. Use `python start.py --stop` to stop without deleting data. Use `python start.py --check` to create the local configuration and validate Compose without launching. Checks alone do not prove that the images run.
- For a private network domain, install with `python start.py --origin https://content.example.org` on first run. Terminate TLS at your own reverse proxy on the same host, forward to the printed installation's loopback port and preserve Host and Origin. Protect the proxy with private network access. Strip query strings from access logs. Do not expose the API or database. HTTPS mode requires HTTPS even for sign-in. Do not use shared browser profiles on an HTTP loopback host.
- Signed-in sessions last 12 hours. Change your password from **Account** to end all your sessions. If you cannot sign in, follow [password recovery](#forgot-your-password).
- Back up PostgreSQL and .csip separately with encryption and restricted access. Preserve the connector key across updates. A database-only restore will not recover encrypted account credentials. Drain queued work before a planned backup. Keep the previous source and settings. Test restores in isolated services with outbound connections blocked and automatic sync disabled.
- Use `docker compose --env-file .csip/compose.env -f compose.selfhost.yml ps` to inspect service health. Use that same prefix with `exec postgres pg_dump -U csip -d csip -Fc -f /tmp/csip.dump` and then `cp postgres:/tmp/csip.dump ./csip.dump` to create a database backup. Move that sensitive file to protected storage outside the source folder. For a test restore copy the dump to a separate blank instance and use pg_restore against an empty database. Never overwrite your working database to test a restore.
- To upgrade, stop services and back up first. Replace application sources while preserving the original .csip folder and Compose volumes. Run the same command. Migrations run at startup. Roll back using the matching database backup and previous source together.
- Setup blocked after a restart usually means the printed URL differs from the browser origin, the database is unavailable, or a worker cannot reach Redis. Use the same Compose prefix with logs and a service name. Avoid sharing raw logs or full Compose config output.

## Native mode for an existing database and broker

Use Node 24, npm, uv and Python 3.11. Provision a dedicated empty PostgreSQL database with pgvector available and extension creation permitted, and a private Redis instance with scripting and pub/sub enabled. Set CSIP_DATABASE_URL to a postgresql+asyncpg URL and CSIP_REDIS_URL to a redis or rediss URL in the first process environment. Use URL-encoded credentials. Run

```sh
python start.py --native
```

Content Intelligence saves the connection settings in `.csip/server.env`, creates a virtual environment, installs dependencies, builds the frontend and starts the API, worker and website on loopback. Leave the terminal open. Stop with Ctrl+C or `python start.py --native --stop` from the same directory. To change the native API port, use `--api-port` on first launch. Rebuild after upgrades with `python start.py --native --rebuild`.

Run only one native process tree per installation. This mode is intended for a private single host. For continuous service use a process supervisor or Compose. Neither option sets up external DNS, a certificate or off-host backups for you.
