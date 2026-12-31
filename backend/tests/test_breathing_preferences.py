import unittest

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.v1.preferences import get_breathing_settings, save_breathing_settings
from app.models.preference import BreathingPreference
from app.models.user import User
from app.schemas.preference import BreathingSettings


class BreathingPreferencesTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        BreathingPreference.__table__.create(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.user = User(id=1)
        self.settings = BreathingSettings(
            technique="Box breathing", minutes=60, scene="ocean", level=35,
            style="bamboo", volume=0, enabled=True, skip=False,
        )

    def test_account_isolation_and_updates(self):
        self.assertIsNone(get_breathing_settings(self.db, self.user))
        for duration in (60, 15):
            self.settings.minutes = duration
            save_breathing_settings(self.settings, 1, self.db, self.user)
            self.assertEqual(get_breathing_settings(self.db, self.user), self.settings.model_dump())
        self.assertIsNone(get_breathing_settings(self.db, User(id=2)))
        with self.assertRaises(HTTPException):
            save_breathing_settings(self.settings, 2, self.db, self.user)

    def test_invalid_choices(self):
        for key, value in (("minutes", 65), ("volume", -1), ("level", 101),
                           ("style", "unknown"), ("scene", "../file"), ("skip", "no")):
            with self.assertRaises(ValidationError):
                BreathingSettings(**{**self.settings.model_dump(), key: value})
