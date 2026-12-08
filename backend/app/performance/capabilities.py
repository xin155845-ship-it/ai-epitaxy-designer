from pydantic import Field
from .contracts import Contract, PredictionRequest


class CapabilityContext(Contract):
    solver_supported: bool = False
    electron_states: bool = False
    hole_states: bool = False
    result_valid: bool = True
    energy_reference_matches: bool = True
    validated_gain_model: bool = False
    injection_model: bool = False
    cavity_model: bool = False


class CapabilityDecision(Contract):
    allowed: bool
    missing_inputs: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    available_engines: list[str] = Field(default_factory=list)


def check_metric(request: PredictionRequest, context: CapabilityContext) -> CapabilityDecision:
    requirements={'transition_wavelength':['solver_supported','electron_states','hole_states','result_valid','energy_reference_matches'],
                  'lasing_wavelength':['solver_supported','electron_states','hole_states','result_valid','energy_reference_matches','validated_gain_model','injection_model','cavity_model']}
    if request.metric_id not in requirements:
        return CapabilityDecision(allowed=False,reasons=['Unknown or unregistered numerical metric'])
    missing=[key for key in requirements[request.metric_id] if not getattr(context,key)]
    return CapabilityDecision(allowed=not missing,missing_inputs=missing,
                              reasons=['Required validated physical inputs are missing'] if missing else [],
                              available_engines=['physics'] if not missing else [])
