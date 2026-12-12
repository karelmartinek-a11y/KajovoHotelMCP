"""Prepare metadata-only layers pinned to inspected Hotel image identities."""
import argparse
import hashlib
import json
from pathlib import Path
import re

ROLES = {'kajovo-prod-api-1': 'api', 'kajovo-prod-admin-1': 'admin', 'kajovo-prod-web-1': 'web'}


def prepare(snapshot, declaration):
    if len(snapshot) != 3 or {row['name'] for row in snapshot} != set(ROLES):
        raise ValueError('Expected the three distinct Hotel containers')
    if json.loads(declaration)['service_id'] != 'kajovohotel':
        raise ValueError('Wrong service declaration')
    digest = hashlib.sha256(declaration).hexdigest()
    plan = []
    for row in snapshot:
        image = row['image']
        if not re.fullmatch(r'sha256:[a-f0-9]{64}', image):
            raise ValueError('An immutable image ID is required')
        role = ROLES[row['name']]
        base = f'kajovo-governance-base-{role}:{image[7:19]}'
        target = f'kajovo-hotel-governance-{role}:{image[7:19]}-{digest[:12]}'
        dockerfile = (f'FROM {base}\nCOPY kajovo-governance.json /kajovo-governance.json\n'
                      f'LABEL org.kajovo.governance.sha256="{digest}"\n')
        plan.append({'container': row['name'], 'role': role, 'base_id': image,
                     'base_tag': base, 'target': target, 'dockerfile': dockerfile})
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    declaration = (root / 'kajovo-governance.json').read_bytes()
    plan = prepare(json.loads(args.snapshot.read_text()), declaration)
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / 'kajovo-governance.json').write_bytes(declaration)
    for entry in plan:
        (args.output / ('Dockerfile.'+entry['role'])).write_text(entry['dockerfile'])
    (args.output / 'plan.json').write_text(json.dumps(plan, indent=2)+'\n')


if __name__ == '__main__':
    main()
