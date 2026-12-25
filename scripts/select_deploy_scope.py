"""Explicit commit trailer selects API/admin; invalid reduced scopes fail closed."""
import subprocess
import sys


def select_scope(message, paths):
    trailers = [line.removeprefix('Hotel-Deploy-Scope:').strip() for line in message.splitlines() if line.startswith('Hotel-Deploy-Scope:')]
    if not trailers:
        return 'full'
    if trailers != ['api-admin']:
        raise ValueError('invalid_explicit_deploy_scope')
    allowed_prefixes = ('apps/kajovo-hotel-api/', 'apps/kajovo-hotel-admin/', 'packages/dagmar-', 'packages/voice-core', 'docs/')
    allowed_files = {'AGENTS.md', 'README.md', '.github/workflows/ci-gates.yml', '.github/workflows/deploy-production.yml',
        'scripts/select_deploy_scope.py', 'scripts/verify_live_admin_users_smoke.mjs', 'scripts/mail_mcp_fixture_acceptance.py', 'scripts/github_deploy_via_ssh.py', 'scripts/verify_voice_memory_postgres.py',
        'scripts/release_gate.py', 'scripts/tests/test_release_gate.py', 'scripts/protected_runtime_snapshot.py', 'scripts/verify_deploy_snapshot.py',
        'scripts/verify_voice_core_copy_out.py', 'scripts/verify_dagmar_copy_out.py', 'scripts/verify_voice_mcp_live_readonly.py',
        'infra/ops/deploy-production.sh', 'infra/compose.prod.yml', 'infra/.env.example', 'packages/shared/src/generated/client.ts',
        'examples/dagmar-host/native_acceptance.py', 'examples/dagmar-host/README.md', 'examples/dagmar-host/verify_mcp.py', 'examples/dagmar-host/native-test-catalog.json',
        'scripts/voice_smart_live_smoke.py', 'scripts/voice_registry_live_smoke.py',
        'scripts/verify_voice_mcp_compatibility.py', 'scripts/verify_voice_core_proxy.py'}
    if not paths or any(not (path.startswith(allowed_prefixes) or path in allowed_files) for path in paths):
        raise ValueError('api_admin_scope_contains_other_sources')
    return 'api-admin'


def select_users_smoke_mode(paths):
    """UI, housekeeping projections and WhatsApp routing do not authorize users or onboarding mail."""
    prefixes = ('packages/ui/', 'packages/shared/src/i18n/', 'apps/kajovo-hotel-web/',
                'apps/kajovo-hotel-admin/', 'apps/kajovo-hotel-api/tests/', 'docs/')
    files = {'apps/kajovo-hotel-api/app/services/breakfast/whatsapp_client.py',
             'apps/kajovo-hotel-api/app/services/lost_found_whatsapp.py',
             'kajovo-governance.json',
             'apps/kajovo-hotel-api/app/services/housekeeping.py',
             'apps/kajovo-hotel-api/app/services/housekeeping_reservations.py',
             'AGENTS.md', 'README.md', 'pnpm-lock.yaml', '.github/workflows/ci-gates.yml',
             '.github/workflows/deploy-production.yml', 'scripts/select_deploy_scope.py',
             'scripts/verify_live_admin_users_smoke.mjs'}
    return 'read-only' if paths and all(path.startswith(prefixes) or path in files for path in paths) else 'full'


if __name__ == '__main__':
    sha = sys.argv[1]
    message = subprocess.check_output(['git', 'show', '-s', '--format=%B', sha], text=True)
    paths = subprocess.check_output(['git', 'diff-tree', '--no-commit-id', '--name-only', '-r', sha], text=True).splitlines()
    print(select_users_smoke_mode(paths) if sys.argv[2:] == ['--users-smoke'] else select_scope(message, paths))
