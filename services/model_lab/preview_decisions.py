"""Static phase schemas for prospectively qualified private-preview decisions.

Definitions and synthetic fixture values grant no parser qualification. The
ordinary registered-format/native profile gates own all actual model admission.
This module performs no registry writes, configuration changes or model calls.
"""
from copy import deepcopy
import re

from .roles import ROLE_IDS,PRIVATE_PREVIEW_SCOPE
from services.workers import json_presets
from services.workers.text_parsing import validate


class DecisionContractError(ValueError):pass


def require(value):
    if not value:raise DecisionContractError('MODEL_LAB_PREVIEW_DECISION_CONTRACT')


def expected_action(role,slot):
    require(role in ROLE_IDS and type(slot)is str)
    if role=='master'and slot in {'master-plan','master-execute'}:return 'execute'
    if role=='master'and slot=='master-final':return 'complete'
    if role.endswith('_developer')and slot=='develop-'+role:return 'execute'
    if role.endswith('_verifier')and slot=='verify-'+role:return 'complete'
    raise DecisionContractError('MODEL_LAB_PREVIEW_DECISION_CONTRACT')


def format_definition(action):
    require(type(action)is str and action in {'execute','complete'})
    properties={
        'role':{'type':'string','enum':list(ROLE_IDS)},
        'summary':{'type':'string','minLength':1,'maxLength':1000},
        'verdict':{'type':'string','enum':['accept','revise','block']},
        'feedback':{'type':'array','minItems':0,'maxItems':4,
                    'items':{'type':'string','minLength':1,'maxLength':500}},
        'next_task':{'type':'string','enum':[action,'revise','block']}}
    return {'label':'Private preview decision: '+action,
        'instruction':('Choose accept, revise or block from the actual supplied evidence. '
            'The current phase permits accept only with next_task='+action+'. '
            'A revise verdict requires next_task=revise; a block verdict requires next_task=block. '
            'All three verdicts remain available. Never change a veto into accept. '
            'Use the exact role ID in the request. Return only the closed structured decision.'),
        'schema':{'type':'object','properties':properties,'required':list(properties),'additionalProperties':False},
        # Explicit synthetic protocol example, never a model verdict/approval.
        'fixture_value':{'role':'master','summary':'Synthetic phase-contract fixture; no execution or approval.',
                         'verdict':'revise','feedback':['Synthetic fixture only.'],'next_task':'revise'}}


def preset(action):
    """Derive the same opaque identity as the existing trusted registry."""
    return json_presets._registered_definition(format_definition(action))


def registry_document():
    return {'version':1,'formats':[format_definition(action)for action in ['execute','complete']]}


def packet_contract(role,packet):
    require(type(packet)is dict and packet.get('agent_scope')==PRIVATE_PREVIEW_SCOPE
            and packet.get('schema_version')=='ltx-production-agent-evidence-v1')
    task=packet.get('role_task');require(type(task)is dict)
    action=expected_action(role,packet.get('slot'))
    require(task.get('task_kind')=='paired_private_video_inference'
            and task.get('role_id')==role and task.get('slot')==packet['slot']
            and task.get('requested_decision')==action and packet.get('requested_action')==action)
    marker=packet.get('private_video_preview');scope=packet.get('preview_scope')
    from services.workers.media.native.private_ltx_profile import preview_scope
    try:preview_scope(scope)
    except ValueError:raise DecisionContractError('MODEL_LAB_PREVIEW_DECISION_CONTRACT')from None
    require(type(marker)is dict and type(scope)is dict
            and marker.get('schema_version')=='ltx-private-video-preview-parent-v1'
            and scope.get('schema_version')=='ltx-private-video-preview-scope-v1'
            and all(marker.get(key)==scope.get(key)for key in ['profile_id','profile_sha256','request_id'])
            and all(type(packet.get(key))is str and re.fullmatch('[a-f0-9]{64}',packet[key])
                    for key in ['config_sha256','full_packet_digest']))
    definition=preset(action)
    return {'schema_version':'ltx-private-preview-decision-contract-v1','expected_action':action,
        'preset_id':definition['preset_id'],'schema_sha256':definition['schema_sha256'],
        'tokenizer_policy_sha256':definition['tokenizer_policy_sha256'],'schema':deepcopy(definition['schema'])}


def registered_preset(contract):
    """No fallback: registration and independent native qualification are required.

    This checks registration only; the ordinary quote/worker must separately
    admit the current native parser, schema, tokenizer and runtime profile.
    """
    try:definition=json_presets.get_preset(contract['preset_id'])
    except(ValueError,TypeError,KeyError):
        raise DecisionContractError('MODEL_LAB_PREVIEW_DECISION_PRESET_UNREGISTERED')from None
    require(definition['schema_sha256']==contract['schema_sha256']
            and definition['tokenizer_policy_sha256']==contract['tokenizer_policy_sha256']
            and definition['schema']==contract['schema'])
    return definition['preset_id']


def prompt_instruction(contract):
    action=contract['expected_action']
    return ('\nProspective private-preview stage contract: '+contract['schema_version']+
        '. Accept, revise and block remain available. '
        'For THIS phase, accept requires next_task="'+action+'". '
        'Revise requires next_task="revise"; block requires next_task="block". '
        'Do not override a veto. Exact phase schema SHA-256 '+contract['schema_sha256']+'. '
        'The selected registered output format supplies the complete schema.\n')


def validate_decision(value,role,contract):
    try:validate(value,contract['schema'])
    except ValueError:raise DecisionContractError('MODEL_LAB_PREVIEW_DECISION_SCHEMA')from None
    require(value['role']==role)
    require(value['next_task']==(contract['expected_action']if value['verdict']=='accept'else value['verdict']))
    return value
