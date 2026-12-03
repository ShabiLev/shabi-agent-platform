import yaml
from shabi_platform.core import validate_manifest, build_plan, platform_root

def load_example(name):
    p=platform_root()/"examples"/name/".shabi"/"project.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8"))

def test_flowproof_manifest_valid(): assert validate_manifest(load_example('flowproof')) == []
def test_mongo_manifest_valid(): assert validate_manifest(load_example('mongo-reporting')) == []
def test_frontend_plan_uses_ui_roles_and_tools():
    p=build_plan('Add a new analytics dashboard screen',load_example('flowproof'))
    assert {'frontend','ui-ux','senior-qa'} <= set(p['agents']); assert {'playwright','skillui'} <= set(p['tools'])
def test_release_plan_includes_release_manager_and_flowproof():
    p=build_plan('Release version 2.1.0',load_example('flowproof'))
    assert 'release-manager' in p['agents']; assert p['workflow']=='release'; assert 'flowproof:independent_release_gate' in p['gates']
def test_mongo_plan_uses_mongodb_expert():
    p=build_plan('Create MongoDB aggregation for monthly customers',load_example('mongo-reporting'))
    assert {'mongodb','dba'} <= set(p['agents']); assert 'sql' not in p['agents']; assert 'playwright' not in p['tools']
