"""Keep SDK connection diagnostics without printing URLs, payloads or exceptions."""
import logging

class ControlledSdkLog(logging.Filter):
    def filter(self, record):
        raw=record.getMessage()
        markers=("disconnected to", "connected to", "receive message loop exit", "trying to reconnect", "connect failed", "ping failed")
        state=next((item for item in markers if item in raw), "SDK event")
        record.msg=state+" [details suppressed]"
        record.args=()
        record.exc_info=None
        record.exc_text=None
        record.stack_info=None
        return True

def install():
    logger=logging.getLogger("Lark")
    if not any(isinstance(f,ControlledSdkLog) for f in logger.filters):
        logger.addFilter(ControlledSdkLog())
