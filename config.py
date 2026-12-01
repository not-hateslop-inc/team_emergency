"""Configuration; never display Settings or raw environment values."""
from pathlib import Path
import os
import json
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent


class Settings:
    def __init__(self, env_file=None, overrides=None):
        path=ROOT/'config/system.json'
        self.values=json.loads(path.read_text(encoding='utf-8')) if path.exists() else dict(dotenv_values(ROOT/'.env.example'))
        self.values.update(dotenv_values(env_file or ROOT / '.env'))
        self.values.update(os.environ)
        self.values.update(overrides or {})

    def get(self, key, default=''):
        value=self.values.get(key)
        return default if value is None or value=='' else value

    def flag(self, key, default=False):
        return str(self.get(key, str(default))).lower() in ('1', 'true', 'yes')

    def integer(self, key, default=0):
        return int(self.get(key, default))

    def number(self, key, default=0):
        return float(self.get(key, default))

    def path(self, key, default):
        p = Path(self.get(key, default))
        return p if p.is_absolute() else ROOT / p

    def model(self, role='default'):
        return self.get('LLM_' + role.upper() + '_MODEL') or self.get('LLM_DEFAULT_MODEL') or self.get('OPENAI_MODEL')

    def redact(self, value):
        import re
        text = str(value)
        for key, secret in self.values.items():
            if (key.endswith(('_KEY','_TOKEN')) or any(k in key for k in ('SECRET','PASSWORD'))) and secret and len(str(secret)) > 5:
                text = text.replace(str(secret), '[REDACTED]')
        text = re.sub(r'(Bearer\s+)[^\s\"\']+', r'\1[REDACTED]', text, flags=re.I)
        return re.sub(r'([?&](?:key|token|access_token)=)[^&\s]+', r'\1[REDACTED]', text, flags=re.I)

    def public(self):
        keys = ['LLM_PROVIDER', 'ALLOW_EXTERNAL_LLM_PROCESSING', 'ALLOW_SENSITIVE_DATA_TO_LLM',
                'MAX_LLM_CALLS_PER_RUN', 'MAX_TOTAL_TOKENS_PER_RUN', 'MAX_API_COST_USD_PER_RUN',
                'MAX_DISCOVERY_DEPTH', 'MAX_DISCOVERY_RESOURCES', 'NOTION_API_VERSION']
        return {k: self.get(k) for k in keys}
