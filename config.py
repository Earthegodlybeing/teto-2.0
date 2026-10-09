"""config.py - settings only. No prompts, no secrets, no hardcoded screen sizes."""
import os

# LM Studio's OpenAI-compatible server (Developer tab -> Start Server).
BASE_URL = os.environ.get("TETO_LLM_URL", "http://localhost:1234/v1")
API_KEY = "lm-studio"  # LM Studio ignores the key; the header just has to exist.

# Persona alias -> substrings to look for in the model ids LM Studio reports.
# Exact ids always win, so llm.chat(model="qwen-miku") works too.
MODEL_ALIASES = {
    "teto": ["gemma-4-e4b-uncensored-hauhaucs-aggressive-q6_k_p@q5_k_m", "teto", "gemma"],
    "miku": ["qwen-miku", "miku"],
    "neru": ["neru"],
}

# Seconds. Neru is a 38 GB model: the first call may include a cold load.
TIMEOUT_DEFAULT = 60
TIMEOUT_BY_ALIAS = {"neru": 300}
