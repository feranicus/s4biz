# AI models and the inference key: where everything lives (s4biz.io)

Written 20 Dec 2026 from the code in both repos. This file holds **no secret**: only names, paths
and model ids. The key itself is never written in a chat, a file in git, a command line or a log.

## 1. The four models (same set for the whole estate)

| Order | Model id | Role in s4biz.io `quorum.py` |
|---|---|---|
| 1 | `deepseek-v4.1-flash-1214` | soldier |
| 2 | `openai-gpt-oss-120b` | soldier |
| 3 | `mistral-3-14B` | auditor |
| 4 | `kimi-k2.6` | auditor |

- The order is herkos.net's fallback chain, `enrich._FALLBACKS` in
  `C:\Python SW\Linkedin Scraper\hermes-skills\shodan-assessment\scripts\enrich.py`. That is the
  one home; read it there rather than copying the list.
- s4biz.io already uses these four in `quorum.py` (`MODELS`), and `quorum.RETIRED` refuses the
  retired ids: `deepseek-3.2`, `llama-4-maverick`, `gemma-4-31B-it` (DigitalOcean returns 404).
- Model quirks that are already handled in code, so do not "fix" them:
  - `kimi-k2.6` accepts only `temperature=0.6` and no `response_format`.
  - This gateway refuses `max_tokens` together with `response_format: json_object`. Keep the JSON
    contract and drop the token ceiling.
  - Every `anthropic-*` and commercial `openai-gpt-*` model answers 403 on this account. That is an
    entitlement limit, not a bad key.

## 2. The provider

- DigitalOcean Serverless Inference, OpenAI-compatible API.
- Base URL: `https://inference.do-ai.run/v1`
- ONE model-access key serves all four models and all projects.

## 3. Where the key is (two environment variables)

| Variable | Meaning |
|---|---|
| `OPENAI_API_KEY` | the DigitalOcean model-access key |
| `OPENAI_BASE_URL` | `https://inference.do-ai.run/v1` |

herkos.net also accepts the twin name `DO_INFERENCE_KEY` for the same key. s4biz.io reads
`OPENAI_API_KEY` only.

### The master copy (herkos.net owns it)

| Where | Path | Notes |
|---|---|---|
| Production droplet 64.225.108.200 | `/opt/colt-stack/assess-bot/.env` | chmod 600. The source every other copy is made from. |
| Operator PC, herkos.net repo | `C:\Python SW\Linkedin Scraper\assess-bot\.env` and `C:\Python SW\Linkedin Scraper\cassandra-bot\.env` | gitignored. herkos.net's deploy packs these onto the droplet, so they must hold the same key. |

### The s4biz.io copy

| Where | Path | Notes |
|---|---|---|
| Production droplet 64.225.108.200 | `/opt/s4biz-stack/s4biz.env` | chmod 600, never in git, never on the PC. Loaded by the `s4biz-web` container through `env_file: ./s4biz.env` in `docker-compose.web.yml`. |

- It is written by **`import_secrets.py`** in this repo, which `python ship.py` runs before every
  deploy. It reads the master file ON the droplet and copies only its allow-list `WANTED`:
  `GMAIL_SENDER`, `GMAIL_SA_B64`, `BOT_TOKEN`, `ALERT_TG_CHAT`, `OPENAI_API_KEY`,
  `OPENAI_BASE_URL`.
- `FORBIDDEN` in the same file refuses the platform's other secrets by name: `SHODAN_API_KEY`,
  `COLT_BOT_PASSWORD`, `ABUSEIPDB_KEY`, `DO_API_TOKEN`, Spaces keys and so on. Keep that list.
- No value ever crosses the PC: the read, filter and write happen inside one ssh session on the
  droplet, and only key NAMES and lengths come back.

## 4. Changing the key (rotation)

1. The new key is created by the account owner in the DigitalOcean console (Agent Platform /
   Serverless Inference, model access keys). A script cannot do this.
2. In the **herkos.net** repo: `python set_secret.py OPENAI_API_KEY`, value typed on stdin, never as
   an argument. It tests the key against the API first, then writes every home listed above and
   recreates the containers (a container keeps the env it was created with, so a restart is not
   enough).
3. In **this** repo: `python ship.py`. Its `import_secrets.py` step copies the new key into
   `/opt/s4biz-stack/s4biz.env` and the deploy recreates `s4biz-web`.

## 5. How to check without seeing the key

- herkos.net `python ship.py` prints `inference credential: all N home(s) agree (sha256 ...)`
  (a short hash prefix, never the key) and then calls each of the four models.
- s4biz.io: `python import_secrets.py --show` lists what would be copied, names only.
- s4biz.io's release review (`quorum.py`) names any model that fails and the HTTP status it got.
  A 403 on a model the account is entitled to means a stale key in `s4biz.env`: run `python ship.py`
  here to re-copy it.

## 6. Rules for whoever works on this

- Never print, paste, commit or pass the key on a command line. The repos are public.
- Never create a second key "for s4biz". One key, copied by `import_secrets.py`.
- Never hard-code the model list in a new place. Read `quorum.MODELS` here, `enrich._FALLBACKS`
  in herkos.net.
