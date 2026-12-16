"""Read-only inventory probe inside the Hotel API container via its MCP grant."""
import subprocess


def main():
    return subprocess.call([
        "docker", "exec", "kajovo-prod-api-1", "python", "-c",
        "from app.services.better_hotel_mcp import request; "
        "rooms=request('/room-current-status')['data']; "
        "raise SystemExit(0 if rooms and all(isinstance(r,dict) for r in rooms) else 1)",
    ])


if __name__ == "__main__":
    raise SystemExit(main())
