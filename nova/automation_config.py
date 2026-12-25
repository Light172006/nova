"""User-owned allowlists for Windows automation."""

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class App(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    executable: str | None = Field(default=None, min_length=1)
    app_id: str | None = Field(default=None, min_length=1, max_length=1024)
    close_executable: str | None = Field(default=None, min_length=1)
    args: list[str] = Field(default_factory=list)

    @field_validator("app_id")
    @classmethod
    def validate_app_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value or not value.isprintable():
            raise ValueError("Copy a single AppID value from Get-StartApps.")
        if "!" in value and not re.fullmatch(r"[\w.-]+![\w.-]+", value, re.ASCII):
            raise ValueError("Use the complete packaged AppID in PackageFamily!Application form.")
        return value

    @model_validator(mode="after")
    def validate_target(self):
        if bool(self.executable) == bool(self.app_id):
            raise ValueError("Configure exactly one of executable or app_id.")
        if self.app_id and self.args:
            raise ValueError("Registered app IDs do not accept executable args.")
        return self


class AutomationSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    enabled: bool = False
    apps: dict[str, App] = Field(default_factory=dict)
    folders: dict[str, str] = Field(default_factory=dict)
    routines: dict[str, list[str]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_aliases(self):
        targets = [key.strip().casefold() for key in (*self.apps, *self.folders)]
        routines = [key.strip().casefold() for key in self.routines]
        if "" in targets or "" in routines:
            raise ValueError("Automation aliases must have a name.")
        if len(set(targets)) != len(targets) or len(set(routines)) != len(routines):
            raise ValueError("Automation aliases must be unique, ignoring case.")
        for steps in self.routines.values():
            if not steps or any(step.strip().casefold() not in targets for step in steps):
                raise ValueError("Each routine must list configured app or folder aliases.")
        return self
