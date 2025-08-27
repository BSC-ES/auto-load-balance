from pydantic import BaseModel
from typing import Optional

class Config(BaseModel):
    lb_method: str
    tts: float
    default_step: int
    step_fraction: float
    min_step: int
    sypd_variance_threshold: float
    max_nproc: int

class ToyModelConfig(BaseModel):
    status: bool