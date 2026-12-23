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

EMAIL_SENDER = os.environ.get("EMAIL_SENDER", "")
EMAIL_RECEIVER = os.environ.get("EMAIL_RECEIVER", "")
EMAIL_PASSWORD = os.environ.get("EMAIL_PASSWORD", "")
EMAIL_ENABLED = all((EMAIL_SENDER, EMAIL_RECEIVER, EMAIL_PASSWORD))
