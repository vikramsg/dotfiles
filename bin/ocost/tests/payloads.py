from pydantic import BaseModel

from ocost.models import Project, Stats


class ProjectOutput(BaseModel):
    project: Project


class ProjectRows(BaseModel):
    projects: list[ProjectOutput]


class ReportOutput(ProjectRows):
    data: Stats
