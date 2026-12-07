import stat

from kvm_serial.ai_config import load_ai_config, save_ai_config


def test_round_trip_local_system_prompt(tmp_path):
    path = tmp_path / ".kvm-sidecar-config.json"

    save_ai_config("Review screenshots carefully.", path)
    config = load_ai_config(path)

    assert config["system_prompt"] == "Review screenshots carefully."
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_missing_config_uses_default_prompt(tmp_path):
    config = load_ai_config(tmp_path / ".kvm-sidecar-config.json")

    assert config["system_prompt"]
