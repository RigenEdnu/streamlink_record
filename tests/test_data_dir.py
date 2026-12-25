import os
from modules import state_manager, uploader


def test_data_dir_override(tmp_path, monkeypatch):
    target = tmp_path / "custom_data"
    monkeypatch.setenv("DATA_DIR", str(target))
    assert state_manager.get_state_file_path() == str(target / "state.json")
    assert state_manager.get_queue_file_path() == str(target / "queue_state.json")
    assert uploader.get_history_file_path() == str(target / "archive_history.json")


def test_data_dir_default_not_hf_root(monkeypatch):
    monkeypatch.delenv("DATA_DIR", raising=False)
    path = state_manager.get_state_file_path()
    assert os.path.basename(path) == "state.json"
    assert path.endswith(os.path.join("data", "state.json"))
