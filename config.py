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

# Short names Teto may open in your browser ("open soundcloud"). Add your own.
SITES = {
    "youtube": "https://www.youtube.com",
    "soundcloud": "https://soundcloud.com",
    "github": "https://github.com",
    "twitch": "https://www.twitch.tv",
    "claude": "https://claude.ai",
}

# A window whose title ends with one of these is treated as a browser ("go to youtube").
BROWSER_HINTS = ("Opera", "Google Chrome", "Microsoft Edge", "Mozilla Firefox", "Brave")

# Control's second tier: when no element name matches, this model picks one from a list.
# "teto" is already loaded for chat, so it avoids a 16-24 s model swap.
PICKER_MODEL = "teto"
# Ask before clicking something the model picked (it is right ~93% of the time, not 100%).
CONFIRM_AI_PICKS = True

# Model manager: how long a model swap takes on 8 GB VRAM. These are first guesses used
# until a real swap has been measured (the manager learns from your actual calls).
SWAP_SECONDS_DEFAULT = 20
SWAP_SECONDS_BY_ALIAS = {"neru": 90}  # 38 GB model: a guess, the real number replaces it
