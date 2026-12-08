// Generated from backend Pydantic output schema. Do not edit by hand.

export interface BoundaryConditions {
  type: "dirichlet";
  bias_v: number;
  ignore_doping: boolean;
  domain_assumption: string;
}

export interface ElectrostaticConfig {
  mode: "band_edges" | "external_potential" | "equilibrium_sp";
  left_boundary: PotentialBoundary;
  right_boundary: PotentialBoundary;
  fermi_mode: "fixed_fermi" | "fixed_sheet_density";
  fermi_level_ev: number;
  sheet_density_cm2: number;
  max_iterations: number;
  potential_tolerance_v: number;
  density_tolerance: number;
  mixing: number;
  max_states: number;
}

export interface EpitaxyStructure {
  substrate: string;
  layers: (Layer)[];
}

export interface ExperimentRecord {
  id: string;
  sample_id: string;
  measurement: string;
  value: number | null;
  unit: string;
  conditions: string;
  notes: string;
  structure_snapshot: EpitaxyStructure | null;
}

export interface InterfaceParameters {
  left_layer_id: string;
  right_layer_id: string;
  sheet_density_cm2: number;
  grading_width_nm: number;
  source: string;
  notes: string;
}

export interface Layer {
  period?: PeriodMember | null;
  id: string;
  material: "GaAs" | "AlGaAs" | "InGaAs" | "InAlAs" | "InP" | "GaN" | "AlGaN";
  composition_definition: string;
  al_fraction: number;
  thickness_nm: number;
  doping_type: "none" | "n" | "p";
  doping_cm3: number | null;
  donors_cm3: number;
  acceptors_cm3: number;
  crystal_phase: string;
  orientation: string;
  strain: "ignored" | "relaxed" | "strained";
  locked: boolean;
  notes: string;
  source: string;
}

export interface PeriodMember {
  block: string;
  cycle: number;
  slot: number;
}

export interface PotentialBoundary {
  kind: "potential" | "displacement";
  value: number;
}

export interface ProvenanceRecord {
  value: number | null;
  unit: string;
  origin: "manual" | "image" | "literature" | "estimate" | "ai" | "solver";
  source_id: string | null;
  temperature_k: [number, number];
  composition_range: [number, number];
  uncertainty: number | null;
  verification_status: string;
}

export interface SimulationConfig {
  grid_scheme: "legacy_uniform" | "aligned_fv";
  domain_check: boolean;
  domain_extension_nm: number;
  grid_tolerance_ev: number;
  domain_tolerance_ev: number;
  boundary_probability_limit: number;
  temperature_k: number;
  dz_nm: number;
  states: number;
  heavy_holes: boolean;
  refine_check: boolean;
  energy_shift_ev: number;
  random_seed: number;
  timeout_seconds: number;
}

export interface SketchField {
  role: string;
  raw_text: string;
  value: number | null;
  unit: string | null;
  region: [number, number, number, number] | null;
  method: string;
  confidence_description: string;
  confirmed: boolean;
}

export interface SketchInterpretation {
  input_type: "band" | "layers" | "unknown";
  calibrated: boolean;
  image_data: string | null;
  fields: (SketchField)[];
  alternatives: (string)[];
  calibration: Record<string, number>;
  relative_points: ([number, number])[];
}

export interface TargetBandProfile {
  calibrated: boolean;
  well_count: number;
  width_nm: number | null;
  barrier_ev: number | null;
  transition_ev: number | null;
  points: ([number, number])[];
  notes: string;
}

export interface Diagnostics {
  self_consistency: Record<string, unknown> | null;
  electron_count_complete: boolean | null;
  hole_count_complete: boolean | null;
  cache_hit: boolean;
  checks: Record<string, unknown>;
  relative_residual: number;
  actual_dz_nm: number;
  grid_points: number;
  effective_interfaces_nm: (number)[];
  interface_snap_max_nm: number;
  normalization_error: number;
  refinement_delta_ev: number | null;
  numerically_converged: boolean;
  model_applicable: boolean;
  experimentally_calibrated: boolean;
  requested_states: number;
  bound_state_count_complete: boolean;
}

export interface MaterialLayerResult {
  id: string;
  material: string;
  al_fraction: number;
  thickness_nm: number;
  parameters: Record<string, number>;
  mismatch: number;
  source_id: string;
  parameter_records: Record<string, ProvenanceRecord>;
}

export interface Project {
  schema_version: "1.2";
  material_set_id: string;
  id: string;
  name: string;
  revision: number;
  created_at: string;
  updated_at: string;
  structure: EpitaxyStructure;
  target: TargetBandProfile;
  config: SimulationConfig;
  boundary: BoundaryConditions;
  electrostatics: ElectrostaticConfig;
  interfaces: (InterfaceParameters)[];
  sketch: SketchInterpretation;
  provenance: (ProvenanceRecord)[];
  experiments: (ExperimentRecord)[];
  assumptions: (string)[];
}

export interface QuantumState {
  index: number;
  energy_ev: number;
  confinement_ev: number;
  psi: (number)[];
  density_per_nm: (number)[];
  boundary_probability: number;
  region_probabilities: Record<string, number>;
  numerically_localized: boolean;
}

export interface Transition {
  energy_ev: number;
  wavelength_nm: number;
  overlap: number;
  label: string;
}

export interface SimulationResult {
  z_nm: (number)[];
  ec_ev: (number)[];
  ev_ev: (number)[];
  gap_ev: (number)[];
  interfaces_nm: (number)[];
  layer_index: (number)[];
  band_plot_z_nm: (number)[];
  band_plot_ec_ev: (number)[];
  band_plot_ev_ev: (number)[];
  grid_scheme: "legacy_uniform" | "aligned_fv";
  grid_faces_nm: (number)[];
  integration_weights_nm: (number)[];
  domain_nm: [number, number];
  schema_version: "1.0" | "1.1" | "1.2";
  electrostatics: Record<string, unknown> | null;
  solver_version: string;
  material_version: string;
  input_hash: string;
  project_revision: number;
  created_at: string;
  random_seed: number;
  model: string;
  energy_reference: string;
  units: Record<string, string>;
  electrons: (QuantumState)[];
  holes: (QuantumState)[];
  transition: Transition | null;
  layers: (MaterialLayerResult)[];
  diagnostics: Diagnostics;
  warnings: (string)[];
  input_snapshot: Project;
}