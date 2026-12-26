"""Regressões das falhas achadas ao juntar os PRs no lote de teste."""

from app import backup, database, queue_manager
from app.transcription import checkpoint


def test_restaurar_backup_recria_a_fila(tmp_path, monkeypatch):
    database.init_db()
    queue_manager.ensure_table()
    pacote = backup.create_backup()
    backup.restore_backup(pacote)
    assert queue_manager.list_items() == []


def test_checkpoint_com_bloco_faltando_retranscreve_a_partir_do_buraco(tmp_path):
    comum = {"mkv_sig": "x", "mode": "segmented", "host_count": 0, "discord_count": 0}
    checkpoint.append_whisper_chunk(tmp_path, chunk_index=1, segments=[{"text": "bloco1"}], **comum)
    checkpoint.append_whisper_chunk(tmp_path, chunk_index=3, segments=[{"text": "bloco3"}], **comum)
    lido = checkpoint.load_whisper_checkpoint(tmp_path, mkv_sig="x", mode="segmented")
    assert lido["completed_chunks"] == 1
    assert [s["text"] for s in lido["raw_segments"]] == ["bloco1"]
