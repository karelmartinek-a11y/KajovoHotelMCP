#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def run(cmd: list[str], *, env_override: dict[str, str] | None = None) -> None:
    merged = os.environ.copy()
    if env_override:
        merged.update(env_override)
    subprocess.run(cmd, check=True, env=merged)


def ssh_base() -> tuple[list[str], dict[str, str] | None]:
    host = env("HOTEL_DEPLOY_HOST")
    user = env("HOTEL_DEPLOY_USER")
    port = env("HOTEL_DEPLOY_PORT")
    identity = env("SSH_IDENTITY_FILE")
    keepalive = ["-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=20"]
    if identity:
        return (
            ["ssh", *keepalive, "-p", port, "-i", identity, f"{user}@{host}"],
            None,
        )
    password = env("HOTEL_DEPLOY_PASS")
    if not password:
        raise SystemExit("Missing HOTEL_DEPLOY_PASS/SSH_IDENTITY_FILE for SSH deploy")
    return (
        ["sshpass", "-e", "ssh", *keepalive, "-p", port, f"{user}@{host}"],
        {"SSHPASS": password},
    )


def remote_script_text() -> str:
    return """#!/usr/bin/env bash
set -euo pipefail
umask 077
upload_home="${DEPLOY_UPLOAD_HOME:?Missing DEPLOY_UPLOAD_HOME}"
release_archive="${upload_home}/${RELEASE_ARCHIVE}"
release_root="/opt/kajovo-hotel-monorepo"
deploy_root="${upload_home}/kajovo-deploy-releases/${DEPLOY_SHA}"
preserve_dir="$(mktemp -d)"
vars_json="${upload_home}/kajovo-deploy-vars.json"
release_owner="$(id -un)"
release_group="$(id -gn)"
can_sudo=0
if sudo -n true >/dev/null 2>&1; then
  can_sudo=1
fi

run_release_root_cmd() {
  if [ "$can_sudo" -eq 1 ]; then
    sudo -n "$@"
  else
    "$@"
  fi
}

if [ ! -f "$release_archive" ]; then
  echo "Missing uploaded archive: $release_archive" >&2
  exit 1
fi
if run_release_root_cmd test -f "$release_root/infra/.env"; then
  mkdir -p "$preserve_dir/infra"
  run_release_root_cmd cat "$release_root/infra/.env" > "$preserve_dir/infra/.env"
fi
rm -rf "$deploy_root"
mkdir -p "$deploy_root"
tar -xzf "$release_archive" -C "$deploy_root"
mkdir -p "$deploy_root/infra"
if [ "$can_sudo" -eq 1 ]; then
  sudo -n chown -R "$release_owner:$release_group" "$deploy_root"
fi
if [ -f "$preserve_dir/infra/.env" ]; then
  mv "$preserve_dir/infra/.env" "$deploy_root/infra/.env"
elif [ ! -f "$deploy_root/infra/.env" ]; then
  : > "$deploy_root/infra/.env"
fi
export DEPLOY_VARS_PATH="$vars_json"
export DEPLOY_ROOT="$deploy_root"
python3 - <<'PY'
from pathlib import Path
import json
import os
import subprocess

env_path = Path(os.environ["DEPLOY_ROOT"]) / "infra/.env"
vars_path = Path(os.environ["DEPLOY_VARS_PATH"])
current = {}
for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
    if not raw_line or raw_line.lstrip().startswith("#") or "=" not in raw_line:
        continue
    key, value = raw_line.split("=", 1)
    current[key] = value

payload = json.loads(vars_path.read_text(encoding="utf-8"))
updates = {
    "KAJOVO_API_ADMIN_EMAIL": payload.get("KAJOVO_API_ADMIN_EMAIL") or payload.get("HOTEL_ADMIN_EMAIL", ""),
    "KAJOVO_API_ADMIN_PASSWORD": payload.get("KAJOVO_API_ADMIN_PASSWORD") or payload.get("HOTEL_ADMIN_PASSWORD", ""),
    "HOTEL_ADMIN_EMAIL": payload.get("HOTEL_ADMIN_EMAIL", ""),
    "HOTEL_ADMIN_PASSWORD": payload.get("HOTEL_ADMIN_PASSWORD", ""),
    "KAJOVO_API_VOICE_MASTER_KEY": payload.get("KAJOVO_API_VOICE_MASTER_KEY", ""),
    "KAJOVO_API_WEB_PUSH_VAPID_PUBLIC_KEY": payload.get("KAJOVO_API_WEB_PUSH_VAPID_PUBLIC_KEY", ""),
    "KAJOVO_API_WEB_PUSH_VAPID_PRIVATE_KEY": payload.get("KAJOVO_API_WEB_PUSH_VAPID_PRIVATE_KEY", ""),
    "KAJOVO_API_WEB_PUSH_VAPID_SUBJECT": payload.get("KAJOVO_API_WEB_PUSH_VAPID_SUBJECT", ""),
}
for key, value in updates.items():
    if value:
        current[key] = value

# Retired voice connectors must not survive the preserved environment.
for key in ("KAJAVOICEHA_MCP_TOKEN", "SMARTPLAN_VOICE_HOST_TOKEN"):
    current.pop(key, None)

env_path.write_text("".join(f"{key}={value}\\n" for key, value in sorted(current.items())), encoding="utf-8")
env_path.chmod(0o600)
PY
rm -rf "$preserve_dir"
rm -f "$release_archive"
rm -f "$vars_json"
export SKIP_GIT_SYNC=true
export DEPLOY_SOURCE_SHA="$DEPLOY_SHA"
"$deploy_root/infra/ops/deploy-production.sh"
cd "$deploy_root"
export COMPOSE_PROJECT_NAME=${COMPOSE_PROJECT_NAME:-kajovo-prod}
docker compose -f infra/compose.prod.yml -f infra/compose.prod.hotel-hcasc.yml ps -a
docker compose -f infra/compose.prod.yml -f infra/compose.prod.hotel-hcasc.yml logs api --tail=300 || true
docker compose -f infra/compose.prod.yml -f infra/compose.prod.hotel-hcasc.yml logs postgres --tail=80 || true
docker compose -f infra/compose.prod.yml -f infra/compose.prod.hotel-hcasc.yml logs admin --tail=80 || true
docker compose -f infra/compose.prod.yml -f infra/compose.prod.hotel-hcasc.yml logs web --tail=80 || true
"""


def write_remote_vars(path: Path) -> None:
    keys = [
        "HOTEL_ADMIN_EMAIL",
        "HOTEL_ADMIN_PASSWORD",
        "KAJOVO_API_ADMIN_EMAIL",
        "KAJOVO_API_ADMIN_PASSWORD",
        "KAJOVO_API_VOICE_MASTER_KEY",
        "KAJOVO_API_WEB_PUSH_VAPID_PUBLIC_KEY",
        "KAJOVO_API_WEB_PUSH_VAPID_PRIVATE_KEY",
        "KAJOVO_API_WEB_PUSH_VAPID_SUBJECT",
    ]
    payload = {key: env(key) for key in keys}
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def upload(local_path: Path, remote_path: str) -> None:
    ssh_cmd, ssh_env = ssh_base()
    if remote_path.startswith("~/"):
        relative_target = remote_path[2:]
        relative_parent = str(Path(relative_target).parent)
        remote_target_expr = f"\"$HOME\"/{shlex.quote(relative_target)}"
        remote_parent_expr = "\"$HOME\"" if relative_parent in {"", "."} else f"\"$HOME\"/{shlex.quote(relative_parent)}"
    else:
        remote_target_expr = shlex.quote(remote_path)
        remote_parent_expr = shlex.quote(str(Path(remote_path).parent))
    payload = local_path.read_bytes()
    merged = os.environ.copy()
    if ssh_env:
        merged.update(ssh_env)
    subprocess.run(
        [
            *ssh_cmd,
            f"set -euo pipefail; umask 077; mkdir -p {remote_parent_expr}; cat > {remote_target_expr}",
        ],
        check=True,
        env=merged,
        input=payload,
    )


def run_remote(command: str) -> None:
    ssh_cmd, ssh_env = ssh_base()
    run([*ssh_cmd, command], env_override=ssh_env)


def certificate_verification_script() -> str:
    return r"""set -euo pipefail
certificate="$(
  openssl s_client \
    -connect hotel.hcasc.cz:443 \
    -servername hotel.hcasc.cz \
    -verify_return_error \
    </dev/null 2>/dev/null |
    openssl x509 -outform PEM
)"
printf '%s\n' "$certificate" | openssl x509 -checkend 2592000 -noout
echo 'Production TLS certificate validity: PASS (>30 days)'
"""


def cmd_verify_certificate() -> None:
    run(["bash", "-c", certificate_verification_script()])


def pre_upload_cleanup_script() -> str:
    return r"""set -euo pipefail
upload_home="$HOME"
release_dir="$upload_home/kajovo-deploy-releases"

echo "Disk usage before deploy cleanup:"
df -h "$upload_home"

# Incomplete archives are never runtime inputs. A successful upload is removed
# by the remote deploy script immediately after extraction.
find "$upload_home" -maxdepth 1 -type f -name 'kajovo-deploy-*.tar.gz' -delete

# Containers run from built images and named data volumes, not from these source
# trees. Keep the newest completed source tree as a rollback/runtime-artifact
# reference and remove older copies before uploading the next release.
RELEASE_DIR="$release_dir" python3 - <<'PY'
import os
import shutil
import subprocess
from pathlib import Path

root = Path(os.environ["RELEASE_DIR"])
if root.is_dir():
    releases = sorted(
        (path for path in root.iterdir() if path.is_dir() and not path.is_symlink()
         and len(path.name) == 40 and all(c in "0123456789abcdef" for c in path.name)),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for stale in releases[1:]:
        print(f"Removing stale deploy source tree: {stale.name}")
        try:
            shutil.rmtree(stale)
        except PermissionError:
            # Earlier root deployments may own only this generated metadata subtree.
            artifacts = stale / "artifacts"
            if artifacts.is_symlink() or artifacts.stat().st_uid != 0:
                raise
            api = os.environ.get("COMPOSE_PROJECT_NAME", "kajovo-prod") + "-api-1"
            image = subprocess.check_output(["docker", "inspect", api, "--format", "{{.Image}}"], text=True).strip()
            if len(image) != 71 or not image.startswith("sha256:") or any(c not in "0123456789abcdef" for c in image[7:]):
                raise RuntimeError("immutable_cleanup_image_required")
            cleanup = "from pathlib import Path; import shutil; root=Path('/cleanup'); [(shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()) for p in root.iterdir()]"
            subprocess.run(["docker", "run", "--rm", "--pull=never", "--network=none", "--read-only",
                "--cap-drop=ALL", "--security-opt=no-new-privileges:true", "--user=0:0", "--pids-limit=32", "--memory=128m", "--cpus=0.5",
                "--mount", "type=bind,src=" + str(artifacts) + ",dst=/cleanup,bind-recursive=disabled",
                "--entrypoint=python", image, "-c", cleanup], check=True, timeout=60)
            artifacts.rmdir()
            shutil.rmtree(stale)
PY

# These commands remove only cache and images that are not referenced by a
# container. Named database/media volumes and running images are untouched.
docker builder prune -af
docker image prune -af

echo "Disk usage after deploy cleanup:"
df -h "$upload_home"
"""


def cmd_prepare_upload() -> None:
    run_remote(pre_upload_cleanup_script())


def cmd_check_helper() -> None:
    run_remote(
        "set -euo pipefail; "
        "sudo -n /usr/local/bin/kajovo-sync-hotel-nginx --help >/dev/null; "
        "test -w /opt/kajovo-hotel-monorepo; "
        "echo 'Remote nginx sync helper + deploy tree access: PASS'"
    )


def verify_published_archive(archive: Path) -> None:
    sha = env("DEPLOY_SHA")
    if env("GITHUB_ACTIONS") == "true" or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise SystemExit("Direct deployment requires the full published main SHA")
    root = Path(__file__).resolve().parents[1]

    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=root, text=True).strip()

    origin = git("remote", "get-url", "origin").removesuffix(".git")
    repo = "karelmartinek-a11y/KajovoHotelMCP"
    if origin not in {f"git@github.com:{repo}", f"https://github.com/{repo}", f"ssh://git@github.com/{repo}"}:
        raise SystemExit("Unexpected Hotel origin")
    if git("rev-parse", "HEAD") != sha:
        raise SystemExit("DEPLOY_SHA differs from local HEAD")
    with tempfile.TemporaryFile() as expected, archive.open("rb") as actual:
        subprocess.run(["git", "archive", "--format=tar.gz", sha], cwd=root, stdout=expected, check=True)
        expected.seek(0)
        if hashlib.file_digest(expected, "sha256").digest() != hashlib.file_digest(actual, "sha256").digest():
            raise SystemExit("Release archive differs from the tested commit")
    if git("ls-remote", "--exit-code", "origin", "refs/heads/main").split() != [sha, "refs/heads/main"]:
        raise SystemExit("DEPLOY_SHA differs from GitHub main")


def cmd_deploy() -> None:
    archive = env("RELEASE_ARCHIVE")
    if not archive:
        raise SystemExit("Missing RELEASE_ARCHIVE")
    verify_published_archive(Path(archive))
    cmd_prepare_upload()
    upload(Path(archive), f"~/{archive}")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        remote_script = tmp / "kajovo-deploy-remote.sh"
        remote_vars = tmp / "kajovo-deploy-vars.json"
        remote_script.write_text(remote_script_text(), encoding="utf-8")
        write_remote_vars(remote_vars)
        remote_script.chmod(0o700)
        remote_vars.chmod(0o600)
        upload(remote_script, "~/kajovo-deploy-remote.sh")
        upload(remote_vars, "~/kajovo-deploy-vars.json")
    quoted_sha = shlex.quote(env("DEPLOY_SHA"))
    run_remote(
        "set -euo pipefail; "
        'upload_home="$HOME"; '
        f"env DEPLOY_UPLOAD_HOME=\"$upload_home\" DEPLOY_SHA={quoted_sha} HOTEL_DEPLOY_SCOPE={shlex.quote(env('HOTEL_DEPLOY_SCOPE', 'full'))} RELEASE_ARCHIVE={shlex.quote(archive)} "
        'bash "$upload_home/kajovo-deploy-remote.sh"; '
        'rm -f "$upload_home/kajovo-deploy-remote.sh"'
    )


def cmd_verify_artifact() -> None:
    deploy_sha = env("DEPLOY_SHA")
    quoted_sha = shlex.quote(deploy_sha)
    run_remote(
        "set -euo pipefail; "
        f"DEPLOY_SHA={quoted_sha} python3 - <<'PY'\n"
        "import json, os\n"
        "from pathlib import Path\n"
        "path = Path.home() / 'kajovo-deploy-releases' / os.environ['DEPLOY_SHA'] / 'artifacts/deploy-runtime/latest.json'\n"
        "if not path.exists():\n"
        "    raise SystemExit(f'Missing runtime artifact on server: {path}')\n"
        "payload = json.loads(path.read_text(encoding='utf-8'))\n"
        "expected = os.environ['DEPLOY_SHA']\n"
        "actual = str(payload.get('sha') or '')\n"
        "if actual not in {expected, expected[:7]}:\n"
        "    raise SystemExit(f'deploy artifact SHA mismatch: expected {expected}, got {actual}')\n"
        "print('Deploy runtime artifact SHA on server: PASS')\n"
        "PY"
    )


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit(
            "Usage: github_deploy_via_ssh.py "
            "<check-helper|deploy|verify-certificate|verify-artifact>"
        )
    command = sys.argv[1]
    if command == "check-helper":
        cmd_check_helper()
    elif command == "deploy":
        cmd_deploy()
    elif command == "verify-certificate":
        cmd_verify_certificate()
    elif command == "verify-artifact":
        cmd_verify_artifact()
    else:
        raise SystemExit(f"Unknown command: {command}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
