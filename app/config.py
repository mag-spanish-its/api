from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read from environment variables. For local development, docker-compose.yml and .env set them."""

    model_config = SettingsConfigDict(env_ignore_empty=True, hide_input_in_errors=True)

    database_url: str  # as its_app, a user that only sees the rows of the learner it acts for
    owner_database_url: str | None = None  # for migrations and loading the domain model. The API works without it
    admin_key: SecretStr | None = Field(default=None, min_length=32)  # not set: the admin endpoints are closed
    openrouter_api_key: SecretStr | None = None  # not set: no AI models
    cookie_secure: bool = True  # the login cookie is only sent over HTTPS
    log_json: bool = True  # false: coloured lines for people


settings = Settings()
