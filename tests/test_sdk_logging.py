import logging
from sdk_log import ControlledSdkLog

def test_sdk_logs_do_not_expose_connection_urls_or_payloads():
    for raw in ("connected to wss://invalid/?secret=SYNTHETIC-KEY", "disconnected to SYNTHETIC-KEY", "handle message failed payload=SYNTHETIC-KEY"):
        rec=logging.LogRecord("Lark",logging.INFO,"/lark_oapi/ws/client.py",1,raw,(),None)
        assert ControlledSdkLog().filter(rec)
        assert "SYNTHETIC-KEY" not in rec.getMessage()
        if raw.startswith("connected to"):assert rec.getMessage().startswith("connected to")
        if raw.startswith("disconnected to"):assert rec.getMessage().startswith("disconnected to")
