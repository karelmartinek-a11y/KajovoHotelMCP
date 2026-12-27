"""Hotel CML3: render a pinned Compose model without persisting environment values."""

import json
import re
from pathlib import Path

ROOT = Path("/srv/karel/cml2/apps/kajovo-hotel-monorepo")
STATE = Path("/srv/karel/cml2/data/kajovo-hotel-monorepo/worker-state")
FLOW = Path("/etc/kajovo-hotel/flow-client.sha256")
SERVICES = ("api", "web", "admin")
DATA = "kajovo-prod_api_data"
BINDS = {
    "/run/hotel-workers": STATE,
    "/run/flow-client.sha256": FLOW,
    "/run/hotel-authority": Path("/etc/kajovo-hotel-authority/client"),
    "/run/hotel-library": Path("/etc/kajovo-hotel-library/client"),
    "/run/reception-client.sha256": Path(
        "/etc/kajovorecepce-hotel/reception-client.sha256"
    ),
}


def release_path(version, sha):
    if not re.fullmatch(r"v\.\d{4}(?:\.\d{2}){4}\.beta", version) or not re.fullmatch(
        "[0-9a-f]{40}", sha
    ):
        raise ValueError("Invalid release identity")
    return ROOT / "releases" / f"{version}-app-{sha[:12]}"


def mounts(current, release):
    expected = {**BINDS, "/app/app": release / "app"}
    by_target = {m["Destination"]: m for m in current}
    if set(by_target) != set(expected) | {"/app/data"} or len(by_target) != len(
        current
    ):
        raise ValueError("Unexpected API mounts")
    data = by_target["/app/data"]
    if data["Type"] != "volume" or data["Name"] != DATA or not data["RW"]:
        raise ValueError("Unexpected API data volume")
    result = [
        dict(type="volume", source=DATA, target="/app/data", volume={"nocopy": True})
    ]
    for target, path in expected.items():
        old = by_target[target]
        if old["Type"] != "bind" or old["RW"]:
            raise ValueError("Expected read-only bind")
        if target in (
            "/run/hotel-library",
            "/run/hotel-authority",
            "/run/reception-client.sha256",
        ):
            if old["Source"] != str(path):
                raise ValueError("Credential source changed")
        result.append(
            dict(
                type="bind",
                source=str(path),
                target=target,
                read_only=True,
                bind={"create_host_path": False},
            )
        )
    return result


def render(base, live, version, sha, digest):
    """Use only the existing infrastructure definitions, never copy old API overrides."""
    release = release_path(version, sha)
    services = {}
    for name in SERVICES:
        container = live[name]
        cfg = container["Config"]
        service = dict(base["services"][name])
        if (
            service["image"] != container["Image"]
            or service["container_name"] != container["Name"][1:]
        ):
            raise ValueError("Image or container drift")
        if set(service["networks"]) != set(container["NetworkSettings"]["Networks"]):
            raise ValueError("Network drift")
        service.pop("depends_on", None)
        service["pull_policy"] = "never"
        labels = service["labels"].copy()
        labels["cz.hcasc.cml.layout.source"] = sha
        if name == "api":
            service["volumes"] = mounts(container["Mounts"], release)
            service["ports"] = ["127.0.0.1:18205:8000/tcp"]
            service["command"] = cfg["Cmd"]
            keys = set(service["environment"]) | {
                "HOTEL_WORKER_GATE",
                "HOTEL_LEGACY_OWNER_EPOCH",
                "HOTEL_LEGACY_KAJOVOFLOW_EPOCH",
                "HOTEL_LEGACY_KAJOVORECEPCE_EPOCH",
                "PYTHONDONTWRITEBYTECODE",
            }
            service["environment"] = {
                k: "${CML3_HOTEL_API_" + k + "?required}" for k in sorted(keys)
            }
            service["environment"]["KAJOVO_API_APP_VERSION"] = version
            service["environment"]["HOTEL_WORKER_GATE"] = "/run/hotel-workers/active"
            labels.update(
                {
                    "cz.hcasc.cml.ui.source": sha,
                    "cz.hcasc.cml.api.source": sha,
                    "cz.hcasc.cml.ui.version": version,
                    "cz.hcasc.cml.artifact.sha256": digest,
                }
            )
        elif container["Mounts"] or service.get("environment"):
            raise ValueError("Unexpected frontend configuration")
        service["labels"] = labels
        services[name] = service
    model = dict(
        name="kajovo-prod",
        services=services,
        networks=base["networks"],
        volumes={DATA: {"external": True, "name": DATA}},
    )
    if "/incoming/" in json.dumps(model):
        raise ValueError("Dependency on incoming")
    return model
