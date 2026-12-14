#!/usr/bin/env python3
"""Run mocked/synthetic tests without loading local credentials."""
from pathlib import Path
import os,subprocess,sys
root=Path(__file__).resolve().parents[1]
env={k:v for k,v in os.environ.items() if k in ("PATH","HOME","TMPDIR","LANG")}
env.update(FEISHU_APP_ID="cli_offline_test",FEISHU_APP_SECRET="offline-test",LLM_API_KEY="offline-test",LLM_BASE_URL="https://example.invalid/v1",LLM_MODEL="offline-model",PYTHON_DOTENV_DISABLED="1",PYTHONDONTWRITEBYTECODE="1")
code="""import socket,sys,pytest
socket.socket.connect=lambda *a,**kw: (_ for _ in ()).throw(RuntimeError("NETWORK_DISABLED_IN_TESTS"))
socket.create_connection=socket.socket.connect
socket.getaddrinfo=socket.socket.connect
sys.exit(pytest.main(["-q","tests"]+sys.argv[1:]))
"""
sys.exit(subprocess.call([sys.executable,"-c",code]+sys.argv[1:],cwd=root,env=env))
