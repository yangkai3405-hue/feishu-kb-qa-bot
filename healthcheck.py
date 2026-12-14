"""Read local state only. This command never calls Feishu or a model API."""
from health import read_state


def main():
    state = read_state()
    if state is not None and state.get("status") == "connected":
        print("READY")
        return 0
    print("NOT_READY")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
