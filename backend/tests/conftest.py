"""Test-wide setup: tests never read backend/.env.local.

Whatever is in a developer's env file (a real OPENAI_API_KEY, a stale or unknown key) must not
change what the tests do: a real key would make the app call OpenAI, costing tokens and making
assertions depend on model output. So the env file is switched off before anything builds
Settings, and the key is blanked in case it's set in the shell too. Real-model checks belong in
`evals --model openai`.
"""

import os

from app.config import Settings

Settings.model_config["env_file"] = None
os.environ["OPENAI_API_KEY"] = ""
