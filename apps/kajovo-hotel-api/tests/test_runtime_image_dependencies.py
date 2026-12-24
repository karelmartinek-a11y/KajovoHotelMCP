from pathlib import Path


def test_country_dependency_is_present_in_production_image_and_ci_gate():
    root = Path(__file__).resolve().parents[3]
    assert "pycountry==24.6.1" in (root / "apps/kajovo-hotel-api/Dockerfile").read_text()
    assert "firebase-admin==7.7.0" in (root / "apps/kajovo-hotel-api/Dockerfile").read_text()
    workflow = (root / ".github/workflows/ci-gates.yml").read_text()
    assert "api-runtime-image:" in workflow
    assert "docker run --rm --entrypoint python kajovo-api-ci" in workflow
    assert "from app.main import app" in workflow


def test_every_runtime_image_contains_the_governance_declaration():
    from pathlib import Path
    root = Path(__file__).resolve().parents[3]
    for role in ('api', 'admin', 'web'):
        source = (root / f'apps/kajovo-hotel-{role}/Dockerfile').read_text()
        assert 'COPY kajovo-governance.json /kajovo-governance.json' in source


def test_metadata_layers_require_exact_image_ids_and_have_no_run_commands():
    import importlib.util
    import json
    from pathlib import Path

    import pytest

    root = Path(__file__).resolve().parents[3]
    spec = importlib.util.spec_from_file_location('governance_images', root / 'scripts/prepare_governance_images.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    snapshot = [{'name': name, 'image': 'sha256:' + str(i) * 64}
                for i, name in enumerate(module.ROLES, 1)]
    declaration = json.dumps({'service_id': 'kajovohotel'}).encode()
    plan = module.prepare(snapshot, declaration)
    assert len(plan) == 3
    assert all('RUN ' not in item['dockerfile'] for item in plan)
    assert all('COPY kajovo-governance.json /kajovo-governance.json' in item['dockerfile'] for item in plan)
    assert [item['base_id'] for item in plan] == [item['image'] for item in snapshot]
    with pytest.raises(ValueError):
        module.prepare(snapshot[:2], declaration)
    with pytest.raises(ValueError):
        module.prepare([snapshot[0], snapshot[0], snapshot[2]], declaration)
    with pytest.raises(ValueError):
        module.prepare([{**snapshot[0], 'image': 'latest'}, *snapshot[1:]], declaration)
    with pytest.raises(ValueError):
        module.prepare(snapshot, b'{"service_id":"other"}')
