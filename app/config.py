import json
import os
import pathlib

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///ndr.db").replace("postgres://", "postgresql://", 1).replace("postgresql://", "postgresql+psycopg://", 1)
TMS_BASE_URL = os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net")
TMS_API_KEY = os.getenv("TMS_API_KEY", "")          # pilot tenant; empty = no polling
TMS_BACKOFF = float(os.getenv("TMS_BACKOFF", "0.4"))
EVAL_HOOKS = os.getenv("EVAL_HOOKS", "0") == "1"
OPS_PASSWORD = os.getenv("OPS_PASSWORD", "")        # empty = console locked, unless it is open
OPEN_CONSOLE = os.getenv("OPEN_CONSOLE", "0") == "1"    # no sign-in at all: only for a demo on sandbox data
CRON_SECRET = os.getenv("CRON_SECRET", "")          # Vercel sends it with scheduled calls; empty = off
SERVERLESS = bool(os.getenv("VERCEL"))              # no background loops there; /api/cron/tick runs the jobs
WEBHOOK_TOKEN = os.getenv("WEBHOOK_TOKEN", "")      # empty = webhook off
POLL_SECONDS = int(os.getenv("POLL_SECONDS", "300"))
REMINDER_MINUTES = int(os.getenv("REMINDER_MINUTES", "45"))
MAX_CONTACTS = int(os.getenv("MAX_CONTACTS", "2000"))  # pilot size cap
# Cost inputs. USD per million tokens for LLM_MODEL; USD_INR is an assumption to update.
USD_IN, USD_OUT = float(os.getenv("LLM_USD_IN", "4")), float(os.getenv("LLM_USD_OUT", "20"))
USD_INR = float(os.getenv("USD_INR", "90"))
MESSAGE_INR = float(os.getenv("MESSAGE_INR", "0.115"))  # assumed: WhatsApp's fee in India for a service message, before GST
RTO_INR = (150, 200)                                 # what one return costs the brand, from the brief
BRANDS = json.loads((pathlib.Path(__file__).parent / "brands.json").read_text())
