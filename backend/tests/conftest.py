"""Test-wide setup.

Settings read backend/.env.local, so on a machine with a real OPENAI_API_KEY the app under test
would call OpenAI: that costs tokens and makes assertions depend on model output. Environment
variables take precedence over the env file, so blanking the key here keeps every test on the
deterministic LocalAgentModel. Real-model checks belong in `evals --model openai`.
"""

import os

os.environ["OPENAI_API_KEY"] = ""
