"""Point every test at the test database BEFORE app.config is imported anywhere.
(app.config reads the environment once, at import time.)"""
import os

os.environ.update({
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL", "postgresql://localhost:5432/krikbuzz_test"),
    "BALL_INTERVAL_MS": "300",
    "JWT_SECRET": "test-secret-0123456789-0123456789-abcdef",
    "SEED_ADMIN_EMAIL": "admin@test.dev", "SEED_ADMIN_PASSWORD": "admin-pass-1",
    "SEED_FAN_EMAIL": "", "SEED_FAN_PASSWORD": "",
    "GEMINI_API_KEY": "", "GROQ_API_KEY": "", "REDIS_URL": "",
})
