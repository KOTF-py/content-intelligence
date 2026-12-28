![Content Intelligence by Scabera](docs/media/scabera-banner.png)

# Find content gaps with Google Search Console

**Which page should I update first, and what is it missing?** I’m [Reda Maouhoub](https://maouhoub.com/), a B2B growth marketer. I built Content Intelligence at Scabera to answer that question during SEO audits.

This self-hosted tool puts each search query beside the page that ranks for it and any matching content gaps. Download an editing brief with the URL, search metrics and topics to review.

[Watch the walkthrough](docs/media/walkthrough.mp4) · [Read the sample brief](docs/media/content-review.txt) · [Install locally](#run-it-locally)

![Demo using fictional data. A search for cold brew reveals a guide with an open content gap about batch sizes. The editor downloads the review brief.](docs/media/query-review.gif)

## Why use it alongside Search Console?

In this fictional example, [Search Console](https://support.google.com/webmasters/answer/7576553?hl=en) shows **12,480 impressions and 156 clicks** for “cold brew coffee ratio”. The guide already ranks. A 1.25% click-through rate alone doesn’t tell the editor what to change.

In **With gaps**, the editor sees the same query next to **Cold brew ratios by batch size**. If the guide explains the method but leaves readers to calculate the quantities, a small table of coffee and water amounts could answer the question on the existing page.

The downloaded brief preserves the original URL, dates, metrics and matching titles. Add an owner and review date, then compare clicks across equivalent periods before and after the edit.

## Try it on your site

1. [Connect a site](docs/MARKETING_CONNECTORS.md) in **Search queries**. The first Search Console sync starts immediately. Reports refresh daily.
2. Crawl your site. In **Coverage**, select **Generate topics** to build a topic list, then **Analyze** to check those topics against your pages. Topic generation requires a configured model, which can run locally.
3. In **Search queries**, choose **With gaps**. Sort by impressions, clicks, click-through rate or position. Open a row to inspect the match and select **Download review brief**.

Coverage can find related wording across your site. **With gaps** checks up to 100 open gaps for an exact match to the topic or a sample question, ignoring case and extra spaces. An unmatched query can still have a good answer on one of your pages.

[Workspace](docs/media/overview.png) · [Search results](docs/media/queries.png) · [Filtered queries](docs/media/filtered-search.png) · [Full review screen](docs/media/search-review.png)

Two **experimental** connectors add page context. Google Analytics 4 shows organic landing page activity. WordPress supplies publication and edit dates. Page activity cannot tell you which search query led to a conversion.

## Run it locally

The [personal use license](LICENSE) covers private, noncommercial use by one individual. For work, client projects or organizational evaluation, obtain a separate written license first.

Start Docker with Linux containers and Compose v2. With Python 3.11 or later installed, run this from the extracted source folder.

```sh
python start.py
```

Open the URL printed by the installer, usually [http://127.0.0.1:3000](http://127.0.0.1:3000). Use the code in `.csip/setup-code` to create the owner account. Name your workspace and add your site. Reports stay empty until you connect a source.

The [self-hosted installer](docs/SELF_HOST.md) includes sign-in, PostgreSQL, Redis and a background worker. You don’t need a Clerk account or an AI key to get started. To use a local model, follow [Ollama setup](docs/SELF_HOST.md#local-ai-generation).

Use your own OAuth client and account permissions. Store credentials in `.csip/server.env` and keep the entire `.csip` directory private. See [connector setup](docs/MARKETING_CONNECTORS.md) and [backups, upgrades and recovery](docs/SELF_HOST.md#operations).

For a personal installation, use `python start.py` and its built-in accounts. The separate development stack allows anonymous API access. Keep it isolated from your data. The managed Compose configuration uses Clerk and has not been verified for production sign-in.

## About Reda Maouhoub

I work on B2B lead generation and content strategy. I build marketing tools for prospect research and SEO. I write about [how I prioritise target accounts](https://maouhoub.com/insights/how-to-build-b2b-account-prioritisation/) and [how I measure regional events](https://maouhoub.com/insights/how-to-measure-b2b-events-with-imperfect-crm-data/).

[Portfolio](https://maouhoub.com/) · [LinkedIn](https://www.linkedin.com/in/maouhoubreda/) · [GitHub](https://github.com/KOTF-py)

## Business licensing and setup

Email [reda@scabera.com](mailto:reda@scabera.com) for business licensing, including tests and pilots. Scabera can separately arrange connector setup and deployment in your environment. Describe your hosting environment and the services you want to connect. Never send passwords, keys or tokens.
