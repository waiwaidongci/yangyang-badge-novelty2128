from pydantic import BaseModel, ConfigDict, Field

from src.constants.workflow import RunStatus


class RunCreate(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    label: str = Field(min_length=2, max_length=140)
    dataset_id: int = Field(gt=0)
    shift: str = Field(default='default', min_length=1, max_length=64, pattern=r'[A-Za-z0-9_.-]+')
    settings: dict[str, float] = Field(default_factory=dict, max_length=20)


class RunInfo(BaseModel):
    id: int
    label: str
    dataset_id: int
    created_at: str
    status: RunStatus
    settings: dict
    shift: str
    decision: str | None
    reserved: float = 0.0
    refunded: float = 0.0
    published_at: str | None = None
    cancelled_at: str | None = None
