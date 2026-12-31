import unittest
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.v1 import sessions as api
from app.models.session import MeditationSession, MeditationSessionActivity
from app.models.meditation import Meditation
from app.models.user import User
from app.schemas.session import BreathingProgress, DeviceSyncRequest


class PracticeTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        MeditationSession.__table__.create(engine)
        MeditationSessionActivity.__table__.create(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.key = uuid4()

    def save(self, seconds, user=None):
        return api.save_breathing(BreathingProgress(
            attempt=self.key, device_id=42, technique="Box breathing",
            cycles=2, skip_holds=True, elapsed_sec=seconds,
        ), self.db, user)

    def test_retries_and_completion(self):
        for seconds in (0, 8, 4, 8, 16, 16):
            self.save(seconds)
        summary = api.progress_summary(42, "Asia/Kolkata", self.db, None)
        self.assertEqual((summary.today_seconds, summary.completed_sessions, summary.current_streak),
                         (16, 1, 1))
        self.assertEqual(self.db.query(MeditationSessionActivity).count(), 2)
        with self.assertRaises(HTTPException):
            self.save(17)

    def test_sync_and_ownership(self):
        row = self.save(5)
        with self.assertRaises(HTTPException):
            api.get_owned_session(self.db, row["id"], 42, None)
        user = User(id=7)
        api.sync_device_sessions(DeviceSyncRequest(device_id=42), self.db, user)
        self.assertEqual(api.progress_summary(42, "UTC", self.db, None).total_sessions, 0)
        self.assertEqual(api.progress_summary(87, "UTC", self.db, user).mindful_seconds, 5)
        with self.assertRaises(HTTPException):
            self.save(8, User(id=8))

    def test_mixed_history_and_combined_streak(self):
        # SQLite cannot parse PostgreSQL's JSON defaults.
        from sqlalchemy.schema import CreateTable
        ddl = str(CreateTable(Meditation.__table__).compile(self.db.bind))
        self.db.connection().exec_driver_sql(ddl.replace("::json", ""))
        self.db.add(Meditation(id=1, title="Calm", category="Sleep", level="beginner", duration_sec=90))
        self.db.add(MeditationSession(meditation_id=1, device_id=42, seconds_listened=50))
        self.db.commit()
        self.save(10)
        summary = api.progress_summary(42, "UTC", self.db, None)
        self.assertEqual((summary.today_seconds, summary.completed_sessions, summary.current_streak),
                         (60, 0, 1))
        history = api.session_history(42, 10, 0, self.db, None)
        self.assertEqual(history.total, 2)
        self.assertEqual(history.items[0].completed_cycles, 1)
        self.assertEqual(history.items[1].title, "Calm")

    def test_timed_box_practice_and_history(self):
        from sqlalchemy.schema import CreateTable
        ddl = str(CreateTable(Meditation.__table__).compile(self.db.bind))
        self.db.connection().exec_driver_sql(ddl.replace("::json", ""))

        for duration in (900, 1200, 3600):
            key = uuid4()
            for elapsed in (0, duration - 1, duration, duration):
                api.save_breathing(BreathingProgress(
                    attempt=key, device_id=42, technique="Box breathing",
                    duration_sec=duration, elapsed_sec=elapsed,
                ), self.db, None)
            item = api.session_history(42, 1, 0, self.db, None).items[0]
            self.assertTrue(item.is_completed)
            self.assertEqual(item.meditation_duration_sec, duration)
            self.assertEqual(item.completed_cycles, duration // 16)
            self.assertEqual(item.progress_percent, 100)
        summary = api.progress_summary(42, "UTC", self.db, None)
        self.assertEqual(summary.mindful_seconds, 5700)
        self.assertEqual(summary.completed_sessions, 3)

    def test_timed_box_always_has_holds(self):
        with self.assertRaises(HTTPException):
            api.save_breathing(BreathingProgress(
                attempt=self.key, device_id=42, technique="Box breathing",
                duration_sec=900, skip_holds=True, elapsed_sec=0,
            ), self.db, None)
