import pytest
from unittest.mock import MagicMock
from api.mongodb import MongoJobMetadata, get_mongo_metadata

def test_mongodb_requires_uri(monkeypatch):
 monkeypatch.delenv("MONGODB_URI",raising=False)
 with pytest.raises(ValueError):MongoJobMetadata()

def test_get_mongo_metadata_returns_none_when_unset(monkeypatch):
 monkeypatch.delenv("MONGODB_URI",raising=False)
 assert get_mongo_metadata() is None

def test_mongo_job_metadata_operations(monkeypatch):
 mock_client=MagicMock()
 mock_db=MagicMock()
 mock_jobs=MagicMock()
 mock_events=MagicMock()
 mock_db.__getitem__.side_effect=lambda name: mock_jobs if name=="jobs" else mock_events
 mock_client.__getitem__.return_value=mock_db
 mock_client.admin.command.return_value={"ok":1}
 monkeypatch.setattr("api.mongodb.MongoClient",lambda *a,**kw:mock_client)
 monkeypatch.setenv("MONGODB_URI","mongodb://fake-uri:27017")
 mongo=MongoJobMetadata()
 assert mongo.ping() is True
 mongo.upsert_job({"job_id":"j-1","status":"queued"})
 assert mock_jobs.replace_one.called
 mongo.append_event("j-1","job.started",stage="step1")
 assert mock_events.insert_one.called
 mongo.close()
 assert mock_client.close.called
