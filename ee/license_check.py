import os

def is_enterprise_enabled() -> bool:
    return bool(os.getenv("SCHEMABRIDGE_LICENSE_KEY", "").strip())
