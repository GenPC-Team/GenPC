"""Shared planning contract for semantic refinement, independent of category."""
from src.semantic_handle_refinement import INSTRUCTIONS, schema

COMPLETION_SCHEMA = {
    'type': 'object', 'properties': {
        'action': {'type': 'string', 'enum': ['STOP', 'REASSESS']},
        'reason': {'type': 'string'},
        'evidence': {'type': 'array', 'items': {'type': 'string'}},
    }, 'required': ['action', 'reason', 'evidence'], 'additionalProperties': False,
}

COMPLETION_INSTRUCTIONS = '''Audit a proposed end to geometric refinement.
Independently inspect the entire current object across the paired views and
automatic residual crops. The planning inventory is a hypothesis, not authority.
Find any confidently corresponding part still needing meaningful correction;
distinguish missing scan data, noise and genuine pose/shape errors. Use REASSESS
if a supported actionable discrepancy or an untried appropriate route remains,
and identify the part and views concretely. Use STOP for adequate fit or only
genuinely uncertain/exhausted residuals, stating the limitation. Check natural
complete structure and attachments. Do not demand matching unobserved surfaces
to partial holes, invent fixed strain ratios, or use GT/offline metrics.'''


def planning_contract(*, observation_field=False, posterior=False, autonomous=False):
    contract = schema()
    contract['properties']['part_motion'] = {'type': 'string', 'enum': ['rigid_pose', 'shape_change', 'uncertain']}
    contract['properties']['shape_change_evidence'] = {'type': 'array', 'items': {'type': 'string'}}
    contract['properties']['structural_invariants'] = {'type': 'array', 'items': {'type': 'string'}}
    contract['properties']['attachment_motion'] = {'type': 'string', 'enum': ['fixed_pivot', 'free_rigid', 'uncertain']}
    contract['properties']['preferred_operator'] = {'type':'string','enum':['rigid','similarity','axial','smooth']}
    contract['required'].append('preferred_operator')
    location=contract['properties']['handles']['items']['properties']['source']
    contract['properties']['pivot_source']={'type':'array','items':location,'minItems':0,'maxItems':1}
    contract['required'] += ['part_motion', 'shape_change_evidence', 'structural_invariants', 'attachment_motion', 'pivot_source']
    instructions = INSTRUCTIONS + '''
Select preferred_operator to match the diagnosed correction: rigid for pose,
similarity for uniform intrinsic size error, axial for supported length error
in an elongated part whose transverse dimensions should remain unchanged,
smooth for supported nonuniform
shape error. Rigid-pose contracts always execute rigid only. For shape_change
the preferred solver is reviewed first; other authorized solvers remain fallback
options under unchanged geometry and structural review. Do not choose smooth
merely to compensate for uncertain correspondence. For nonlocal actions this
field is unused; set rigid.
Correspondence validation exposes lifted 3D pair distances before deformation,
including failed proposals marked correspondence_validated=false. These are
diagnostics, not authorization for scaling. Use reliable pair distances to
distinguish pose from intrinsic size without spending several rigid rounds first.
On a window failure, nearby visible source_alternatives/target_alternatives may
be available with exact cross-view projections. Verify semantic surface identity
before selecting one. Do not expand a window onto unrelated geometry just to
pass validation. An empty list means no supported nearby alternative, not
permission to select a hidden surface.
Axial correction jointly fits pose and one positive scale along the selected
core's principal axis, preserving transverse dimensions and straight lines in
the core. It requires observed longitudinal extent evidence, an identifiable
axis and reliable surface correspondences. Do not select it for foreshortening
alone or an ambiguous/non-elongated part. Attachment transitions still require
review; fixed_pivot versus free_rigid determines whether the mount can move.
History retains all round outcomes and rejection reasons, with detailed solver
evidence for the latest two rounds; full traces remain saved.
Available local solvers are coherent rigid part motion and low-frequency RBF
bending/proportion correction, with smooth intrinsic attachment transitions.
Evidence-supported shape_change also tests uniform part scaling with rotation
and translation before flexible RBF: this preserves straight lines, flat
surfaces and proportions. The goal is to correct the prior using the physical
partial observations, not to freeze an erroneous prior. Distinguish projected
size/foreshortening from intrinsic size using lifted 3D correspondences and
landmark_geometry diagnostics when available. Source/target pair-distance
discrepancy may indicate size error OR wrong surface correspondences; verify
identity before acting. All six rendered views come from one partial scan;
they expose its 3D layout but are not six independent acquisition observations.
Before DEFORM_REGION, explicitly classify part_motion. Use rigid_pose when the
part shape is plausible and its position/orientation is wrong; this permits only
rigid part candidates. Use shape_change only with concrete multi-view evidence
that the part's intrinsic shape/proportions are wrong, recorded separately in
shape_change_evidence. A pose mismatch or lower nearest-distance score is not
shape-change evidence. Use uncertain when this distinction cannot be supported;
inspect correspondence or KEEP_CURRENT rather than bending a potentially rigid
part. State structural_invariants (for example straightness, flatness, relative
dimensions, attachment axis or articulation) that must survive the operation.
These are inferred from observed geometry and object construction, not category
lookup rules. Nonlocal observation/posterior tools must not bypass a rigid part
diagnosis. A failed rigid proposal calls for better part extent/correspondence or
stopping, not an unannounced nonrigid fallback. Inspect the full physical part,
including the mounting transition; preserve an already plausible rigid connection.
For rigid_pose explicitly choose attachment_motion: fixed_pivot if the visible
attachment position is already plausible and only the distal orientation needs
correction; free_rigid if evidence supports moving the attachment with the part;
uncertain if neither is supported. For fixed_pivot provide exactly one
pivot_source location on the visible PRIOR mounting boundary, separate from
the observed surface correspondence handles. This is a prior-derived attachment
hypothesis, not a measured partial point; explain its uncertainty. Missing scan
support at the connection does not by itself prohibit testing this hypothesis.
All ordinary handles still require real observed correspondences. The solver
keeps this source pivot stationary and fits rotation to the observed handles.
For free_rigid use an empty pivot_source. Free rigid motion may move a misplaced
attachment; do not pull a compact rigid shoulder into a long neck. Do not freeze
an attachment known to be misplaced just to preserve the generated prior.
Missing scan connections are unknown; visible distal surfaces can still support
a correction while an unseen connection stays complete and plausible.

For DEFORM_REGION, provide separate prior windows and observed target_windows
for the SAME physical part in the SAME TWO views. Source and target landmarks
are reprojected into both windows before solving. Never match a neighbouring
limb or opposite surface just because it is close. Use fresh grid coordinates;
zoom labels retain the original panel percentages. Include the part's attachment
boundary and exclude unrelated parts. For other actions windows may be empty.

REFINE_ALIGNMENT is a conditional tool for a shared global pose/scale offset
supported by several reliable, spatially distinct parts. A single differently
posed part should not move the whole object. The front-end registration already
provides a common frame. Do not select alignment merely to exercise the tool;
explicitly describe the common offset if it is needed.

Each proposal is checked against current and fixed initial regional observation
support, geometry integrity and whole-object structural review. Approval means
a comparison baseline, not frozen coordinates. Only explicitly listed protected
slots are immobile; zero protected slots means every part may improve.
Edge strain is descriptive, not a universal material limit. Do not invent a
1.5 expansion, 0.6 compression or other strain-ratio acceptance cutoff.

After a rejection, use its exact evidence to revise correspondence, step or
tool. Do not repeat exhausted deterministic updates at unchanged geometry.
KEEP_CURRENT requires either adequate supported fit or concrete exhaustion of
appropriate alternatives; uncertainty alone should first prompt inspection of
another supplied view or region. Semantic identity, natural complete structure,
attachments and observed depth must agree, not just projected overlap or a
global nearest-distance score. Ground truth and offline metrics are unavailable.
'''
    if observation_field:
        contract['properties']['action']['enum'].append('REFINE_OBSERVED')
        instructions += '''
REFINE_OBSERVED uses the existing narrow continuous observation field for small
distributed surface residuals when part poses are reasonable. It is a candidate
requiring the same review, not an automatic acceptance or part-correspondence
guarantee. Full, half and quarter steps are tested.
'''
    if posterior:
        contract['properties']['action']['enum'].append('UPDATE_POSTERIOR')
        instructions += '''
UPDATE_POSTERIOR uses the existing coarse-to-fine partial transport and
PosteriorAdapter with the saved acquisition camera. Consider it for broad
distributed mismatch. It is an alternative to semantic part correction and
fine observation updates, not mandatory. Do not use it to collapse unseen
complete structure into missing scan data. All proposals receive the same
fixed-reference checks and review.
'''
    if autonomous:
        issue = {'type': 'object', 'properties': {
            'part': {'type': 'string'},
            'kind': {'type': 'string', 'enum': ['global_pose', 'local_pose', 'local_shape', 'distributed_surface', 'uncertain']},
            'views': {'type': 'array', 'items': {'type': 'integer'}},
            'evidence': {'type': 'string'},
            'status': {'type': 'string', 'enum': ['actionable', 'uncertain', 'resolved']},
        }, 'required': ['part', 'kind', 'views', 'evidence', 'status'], 'additionalProperties': False}
        contract['properties']['mismatch_inventory'] = {'type': 'array', 'items': issue}
        contract['properties']['stopping_assessment'] = {'type': 'string'}
        contract['required'] += ['mismatch_inventory', 'stopping_assessment']
        instructions += '''
This run is autonomous: no human circles, part hints, previous plans or accepted
intermediate shapes are supplied. Inspect all views and build a fresh whole-object
mismatch_inventory each round, ordered by meaningful actionable discrepancy.
Track the SAME physical parts across views: repeated projections are not separate
parts. Inspect extremities, supports, terminal directions and attachment transitions
as well as the main body. Do not assume that correcting one region fixes another.
Record uncertain identity explicitly rather than inventing correspondence.

Additional automatically selected residual crops highlight positive observed
support errors. They are attention cues, NOT semantic labels or independent
measurements. Inspect the full views too: the largest geometric residual may
not be the largest semantic mismatch. A correct hidden completion is not an error
because the scan lacks it. Discover windows and surface landmarks yourself.

Choose a tool from the diagnosed error type. If a localized corresponding part
is wrong, prioritize that part and its attachment over small distributed score
gains. If multiple parts share an offset, consider alignment; if errors are
distributed with plausible part poses, consider posterior or observation updates.
After each accepted update, inspect the entire object again for remaining or new
issues. KEEP_CURRENT with no actionable inventory entries ends the run; explain
adequate fit versus exhausted/uncertain residuals in stopping_assessment. Do not
claim completeness when uncertainty remains or the iteration budget is exhausted.
'''
    else:
        instructions += '''
Optional user feedback images are correspondence hints. Infer coordinates from
the current paired grids, not from an annotated board with a different layout.
Focus on the indicated mismatch while checking the entire object for regression.
'''
    return instructions, contract
