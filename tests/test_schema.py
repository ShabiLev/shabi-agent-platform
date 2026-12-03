from shabi_platform.core import load_schema

def test_schema_has_required_keys():
    schema=load_schema()
    assert schema["type"]=="object"
    assert {"schemaVersion","project","platform"}.issubset(schema["required"])
