from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read from environment variables. For local development, docker-compose.yml and .env set them."""

    model_config = SettingsConfigDict(env_ignore_empty=True, hide_input_in_errors=True)

    database_url: str
    admin_key: SecretStr | None = Field(default=None, min_length=32)  # not set: the admin endpoints are closed
    cookie_secure: bool = True  # the login cookie is only sent over HTTPS
    log_json: bool = True  # false: coloured lines for people


settings = Settings()
