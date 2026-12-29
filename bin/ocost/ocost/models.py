"""Validate consumed API fields without dropping unconsumed response data."""

import json
from datetime import date
from math import fsum
from typing import Annotated, Self

from pydantic import BaseModel, Field, ModelWrapValidatorHandler, field_validator, model_validator


class APIModel(BaseModel, extra="allow", strict=True, allow_inf_nan=False):
    """Validate API values without coercion and retain unrecognized fields."""


class Cache(APIModel):
    """Tokens read from and written to the model cache."""

    read: int | float
    write: int | float


class Tokens(APIModel):
    """The five independently counted token categories."""

    input: int | float
    output: int | float
    reasoning: int | float
    cache: Cache

    def values(self) -> list[int | float]:
        """Return counters in input, output, reasoning, cache read/write order."""
        return [self.input, self.output, self.reasoning, self.cache.read, self.cache.write]


class ModelRef(APIModel):
    """Provider, model and optional variant that identify a usage row."""

    provider_id: str = Field(alias="providerID")
    id: str
    variant: str | None = None


class ModelUsage(APIModel):
    """Cost in USD, assistant steps, and tokens attributed to a model."""

    model: ModelRef
    cost: int | float
    steps: Annotated[int, Field(ge=0)]
    tokens: Tokens


class Activity(APIModel):
    """Assistant steps recorded on a calendar date."""

    date: date
    steps: Annotated[int, Field(ge=0)]

    @field_validator("date", mode="before")
    @classmethod
    def _parse_date(cls, value: object) -> object:
        return date.fromisoformat(value) if isinstance(value, str) else value


class ToolTotals(APIModel):
    """Tool calls broken down by outcome."""

    calls: Annotated[int, Field(ge=0)]
    succeeded: Annotated[int, Field(ge=0)]
    failed: Annotated[int, Field(ge=0)]
    unfinished: Annotated[int, Field(ge=0)]


class Tools(APIModel):
    """Tool totals and the API's passthrough metadata about their scope."""

    totals: ToolTotals

    @model_validator(mode="after")
    def _validate_mode(self) -> Self:
        match self.model_extra:
            case {"mode": str()}:
                return self
            case _:
                raise ValueError("expected tools.mode to be a string")


class TimeRange(APIModel):
    """API time bounds in milliseconds since the Unix epoch."""

    start: int | float = Field(alias="from")
    to: int | float


class Stats(APIModel):
    """Usage statistics over one range, with optional API breakdowns."""

    range: TimeRange
    cost: int | float
    sessions: Annotated[int, Field(ge=0)]
    subagents: Annotated[int, Field(ge=0)]
    prompts: Annotated[int, Field(ge=0)]
    steps: Annotated[int, Field(ge=0)]
    tokens: Tokens
    models: list[ModelUsage]
    activity: list[Activity] | None = None
    active_days: Annotated[int, Field(ge=0)] | None = Field(None, alias="activeDays")
    streak: Annotated[int, Field(ge=0)] | None = None
    tools: Tools | None = None

    @model_validator(mode="wrap")
    @classmethod
    def _preserve_wire_fields(cls, value: object, handler: ModelWrapValidatorHandler[Self]) -> Self:
        # Materialize JSON fields before alias lookup so colliding Python names remain extras.
        stats = handler(value)
        if isinstance(value, dict) and "activeDays" not in value:
            # An extra named active_days must not mark the aliased field as set.
            stats.model_fields_set.discard("active_days")
        return stats

    def has_usage(self) -> bool:
        """Return whether any reported usage is worth showing in a project row."""
        return any([self.cost, self.sessions, self.subagents, self.prompts, self.steps, *self.tokens.values()]) or bool(
            self.models
        )


class StatsResponse(APIModel):
    """Usage response including any metadata outside its statistics."""

    data: Stats


class Project(APIModel):
    """Discovered project with its stable ID and canonical directory."""

    id: Annotated[str, Field(min_length=1)]
    canonical: Annotated[str, Field(min_length=1)]


class ProjectUsage(BaseModel, frozen=True):
    """Usage attributed to one discovered project."""

    project: Project
    usage: StatsResponse


class Report(BaseModel, frozen=True):
    """Overall statistics and per-project responses for the same window."""

    overall: StatsResponse
    projects: list[ProjectUsage]

    def ordered_projects(self) -> list[ProjectUsage]:
        """Rank projects by descending cost, then canonical path and ID."""
        return sorted(self.projects, key=lambda row: (-row.usage.data.cost, row.project.canonical, row.project.id))

    def cost_difference(self) -> float:
        """Return the signed difference between project costs and the overall cost in USD."""
        return fsum(row.usage.data.cost for row in self.projects) - self.overall.data.cost

    def to_json(self) -> str:
        """Serialize responses and their metadata using API keys without filling omitted fields."""
        result = self.overall.model_dump(mode="json", by_alias=True, exclude_unset=True)
        result["projects"] = [
            {
                "project": row.project.model_dump(mode="json", by_alias=True, exclude_unset=True),
                "usage": row.usage.model_dump(mode="json", by_alias=True, exclude_unset=True),
            }
            for row in self.ordered_projects()
        ]
        return json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)
