"""Material-only profiles for the solver-independent provider boundary."""
from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True)
class MaterialProfile:
    arrays: dict[str, np.ndarray]
    layer_materials: list[dict]
    interface_records: list[dict]
    material_version: str
