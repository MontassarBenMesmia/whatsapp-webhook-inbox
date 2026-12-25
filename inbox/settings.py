import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    platform_secret: str = field(repr=False)
    demo_mode: bool = False
    retention_days: int = 30

    @classmethod
    def from_env(cls) -> "Settings":
        secret = os.environ.get("PLATFORM_SECRET", "")
        if len(secret) < 16:
            raise SystemExit("PLATFORM_SECRET must be set to at least 16 characters")
        return cls(
            database_url=os.environ["DATABASE_URL"],
            platform_secret=secret,
            demo_mode=os.environ.get("DEMO_MODE") == "1",
            retention_days=int(os.environ.get("RETENTION_DAYS", "30")),
        )
