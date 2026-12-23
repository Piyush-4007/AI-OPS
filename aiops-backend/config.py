"""All settings come from environment variables, so the same image runs everywhere."""
import os

ENVIRONMENT = os.environ.get("ENVIRONMENT_NAME", "Local")
PROMETHEUS_URL = os.environ.get("PROMETHEUS_URL", "http://localhost:9090").rstrip("/")
TESTAPP_URL = os.environ.get("TESTAPP_URL", "http://localhost:5001").rstrip("/")
MODEL_PATH = os.environ.get("MODEL_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "anomaly_model.pkl"))
NETWORK_DEVICES = os.environ.get("NETWORK_DEVICES", "eth.*|en.*")

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "").strip()
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
CHAT_DAILY_LIMIT = int(os.environ.get("CHAT_DAILY_LIMIT", "50"))
DIAGNOSIS_DAILY_LIMIT = int(os.environ.get("DIAGNOSIS_DAILY_LIMIT", "20"))
# "live" asks Claude and falls back to saved answers when it cannot. "replay" never calls Claude.
DIAGNOSIS_MODE = os.environ.get("DIAGNOSIS_MODE", "live")

# Actions, approvals and chat stay blocked until both are set.
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
SESSION_SECRET = os.environ.get("SESSION_SECRET", "")
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "false") == "true"

# Too much for one replica but fine for two, which depends on the CPU: about 18 on a laptop, 4 on a t3.
SURGE_PER_SECOND = float(os.environ.get("SURGE_PER_SECOND", "18"))

DATABASE = os.environ.get("DATABASE", "/tmp/aiops.db")
WATCH_INCIDENTS = os.environ.get("WATCH_INCIDENTS", "false") == "true"
