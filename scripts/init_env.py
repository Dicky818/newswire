#!/usr/bin/env python3
"""Create .env with a fresh token; refuse to overwrite an existing configuration."""
from pathlib import Path
import secrets
import os
root = Path(__file__).resolve().parent.parent
path = root / '.env'
if path.exists():
    print('.env already exists; left unchanged')
else:
    text = (root / '.env.example').read_text().replace('replace-with-a-long-random-token',secrets.token_urlsafe(32))
    fd = os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as stream:
        stream.write(text)
    print('.env created with private permissions and a random pipeline token')
