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
