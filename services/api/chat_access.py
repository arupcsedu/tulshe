"""Owner authorization for chat-bound jobs and their generated artifacts.

Ordinary workspace jobs/uploads retain their existing sharing behavior. Chat
ownership always comes from durable chat/turn rows, never a supplied owner ID.
These helpers do not touch LRU time, hydrate content, or change job receipts.
"""
from collections.abc import Mapping
import re

from psycopg.types.json import Jsonb

from .errors import fail


def _unavailable():
    fail(404, 'not_found', 'Resource is unavailable.')


def _identifier(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}', value) is not None


def _row(conn, table, workspace_id, value):
    if not _identifier(workspace_id):
        _unavailable()
    if isinstance(value, str):
        if not _identifier(value):
            _unavailable()
        # table is an internal literal from the two callers below.
        value = conn.execute('SELECT * FROM '+table+' WHERE id=%s AND workspace_id=%s',
                             (value, workspace_id)).fetchone()
    if (not isinstance(value, Mapping) or value.get('workspace_id') != workspace_id
            or not _identifier(value.get('id'))):
        _unavailable()
    return value


def _visible_chat_condition(job_alias, user_placeholder='%s'):
    return f"""EXISTS (
      SELECT 1 FROM chat_sessions ca_chat
      JOIN chat_turns ca_turn ON ca_turn.chat_id=ca_chat.id
      JOIN users ca_user ON ca_user.id=ca_chat.user_id AND ca_user.deleted_at IS NULL
      JOIN memberships ca_member ON ca_member.user_id=ca_user.id AND ca_member.workspace_id=ca_chat.workspace_id
      JOIN projects ca_project ON ca_project.id=ca_chat.project_id AND ca_project.workspace_id=ca_chat.workspace_id AND ca_project.archived=false
      WHERE ca_chat.id={job_alias}.payload->'chat'->>'chat_id'
        AND ca_turn.id={job_alias}.payload->'chat'->>'turn_id'
        AND ca_turn.prompt_sha256={job_alias}.payload->'chat'->>'prompt_sha256'
        AND ca_turn.job_id={job_alias}.id
        AND ca_chat.workspace_id={job_alias}.workspace_id
        AND ca_chat.project_id={job_alias}.project_id
        AND ca_chat.user_id={job_alias}.user_id
        AND ca_chat.user_id={user_placeholder} AND ca_chat.deleted_at IS NULL
    )"""


def _visible_stage_chat_condition(job_alias):
    """A stage inherits a linked plan's chat ACL without claiming its turn job.

    A pending chat turn may not have a video job yet. Older planning receipts
    have no chat link and retain creator-only access; a present but invalid or
    deleted binding never degrades to that legacy rule.
    """
    return f"""NOT EXISTS (
      SELECT 1 FROM video_prompt_plan_stages ca_stage_link
      JOIN video_prompt_plans ca_plan ON ca_plan.id=ca_stage_link.plan_id
      WHERE ca_stage_link.job_id={job_alias}.id AND ca_plan.payload ? 'chat'
        AND NOT EXISTS (
          SELECT 1 FROM chat_sessions ca_plan_chat
          JOIN chat_turns ca_plan_turn ON ca_plan_turn.chat_id=ca_plan_chat.id
          WHERE ca_plan_chat.id=ca_plan.payload->'chat'->>'chat_id'
            AND ca_plan_turn.id=ca_plan.payload->'chat'->>'turn_id'
            AND ca_plan_turn.prompt_sha256=ca_plan.payload->'chat'->>'prompt_sha256'
            AND ca_plan_chat.deleted_at IS NULL
            AND ca_plan_chat.user_id=ca_viewer.user_id
            AND ca_plan_chat.user_id={job_alias}.user_id
            AND ca_plan_chat.workspace_id={job_alias}.workspace_id
            AND ca_plan_chat.project_id={job_alias}.project_id
            AND ca_plan.user_id={job_alias}.user_id
            AND ca_plan.workspace_id={job_alias}.workspace_id
            AND ca_plan.project_id={job_alias}.project_id
        )
    )"""


def _visible_lineage_condition(job_alias, viewer='ca_viewer.user_id'):
    """Derived exports keep every source chat's current owner restriction.

    CASE keeps malformed scalar JSON away from array operators. A present
    invalid/empty lineage must never silently become an ordinary shared job.
    """
    values = f"{job_alias}.payload->'private_chat_ids'"
    return f"""CASE
      WHEN NOT ({job_alias}.payload ? 'private_chat_ids') THEN true
      WHEN jsonb_typeof({values})='array' THEN (
        {job_alias}.user_id={viewer}
        AND jsonb_array_length({values}) BETWEEN 1 AND 32
        AND (SELECT count(*)=count(DISTINCT ca_source_id.value)
             FROM jsonb_array_elements({values}) ca_source_id(value))
        AND NOT EXISTS (
          SELECT 1 FROM jsonb_array_elements({values}) ca_source_id(value)
          WHERE jsonb_typeof(ca_source_id.value)<>'string' OR NOT EXISTS (
            SELECT 1 FROM chat_sessions ca_source_chat
            JOIN users ca_source_user ON ca_source_user.id=ca_source_chat.user_id AND ca_source_user.deleted_at IS NULL
            JOIN memberships ca_source_member ON ca_source_member.user_id=ca_source_user.id AND ca_source_member.workspace_id=ca_source_chat.workspace_id
            JOIN projects ca_source_project ON ca_source_project.id=ca_source_chat.project_id AND ca_source_project.workspace_id=ca_source_chat.workspace_id AND ca_source_project.archived=false
            WHERE ca_source_chat.id=(ca_source_id.value #>> '{{}}')
              AND ca_source_chat.user_id={job_alias}.user_id
              AND ca_source_chat.user_id={viewer}
              AND ca_source_chat.deleted_at IS NULL
          )
        )
      ) ELSE false END"""


def lineage_live(conn, payload, user_id=None):
    """Check bounded source-chat lineage without reading prompts or touching LRU.

    Admission supplies its authenticated owner. Workers resolve that owner
    from the original quote, rather than trusting a user field in its JSON.
    """
    if not isinstance(payload, Mapping):
        return False
    if 'private_chat_ids' not in payload:
        return True
    ids = payload['private_chat_ids']
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 32
            or any(not _identifier(value) for value in ids) or len(set(ids)) != len(ids)):
        return False
    if user_id is None:
        if not _identifier(payload.get('id')):
            return False
        quote = conn.execute('SELECT user_id,payload FROM quotes WHERE id=%s', (payload['id'],)).fetchone()
        if (not isinstance(quote, Mapping) or not isinstance(quote.get('payload'), Mapping)
                or quote['payload'].get('private_chat_ids') != ids):
            return False
        user_id = quote.get('user_id')
    if not _identifier(user_id):
        return False
    # Send only the bounded ID list; prompts and result content are unnecessary.
    allowed = conn.execute('SELECT 1 FROM (SELECT %s::jsonb AS payload,%s::text AS user_id) ca_lineage WHERE '
                           +_visible_lineage_condition('ca_lineage', 'ca_lineage.user_id'),
                           (Jsonb({'private_chat_ids': ids}), user_id)).fetchone()
    return bool(allowed)


def visible_job_sql(job_alias='j'):
    """Return a list-query predicate with exactly one user-ID parameter.

    The caller must also apply its ordinary workspace/project scope. Only a
    simple trusted SQL alias is accepted; user input can never become SQL text.
    """
    if not isinstance(job_alias, str) or re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', job_alias) is None:
        raise ValueError('Choose a simple internal job SQL alias')
    stage_owner = f"""EXISTS (
      SELECT 1 FROM users ca_stage_user
      JOIN memberships ca_stage_member ON ca_stage_member.user_id=ca_stage_user.id
      JOIN projects ca_stage_project ON ca_stage_project.workspace_id=ca_stage_member.workspace_id
      WHERE ca_stage_user.id={job_alias}.user_id AND ca_stage_user.id=ca_viewer.user_id
        AND ca_stage_user.deleted_at IS NULL AND ca_stage_member.workspace_id={job_alias}.workspace_id
        AND ca_stage_project.id={job_alias}.project_id AND ca_stage_project.archived=false
        AND {_visible_stage_chat_condition(job_alias)}
    )"""
    # Bind the viewer once, even though both private-chat and private-planning
    # rules use it. List callers therefore always supply exactly one parameter.
    return f"""EXISTS (SELECT 1 FROM (SELECT %s::text AS user_id) ca_viewer WHERE
      (COALESCE({job_alias}.payload->>'internal_purpose','') NOT IN ('video_prompt_plan','model_lab') OR {stage_owner})
      AND (NOT ({job_alias}.payload ? 'chat') OR {_visible_chat_condition(job_alias, 'ca_viewer.user_id')})
      AND ({_visible_lineage_condition(job_alias)}))"""


def visible_asset_sql(asset_alias='a'):
    """Return the matching generated-asset list predicate, with one user ID."""
    if not isinstance(asset_alias, str) or re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', asset_alias) is None:
        raise ValueError('Choose a simple internal asset SQL alias')
    origin = f"{asset_alias}.metadata->'manifest'->>'job_id'"
    return f"({origin} IS NULL OR EXISTS (SELECT 1 FROM jobs ca_origin WHERE ca_origin.id={origin} AND {visible_job_sql('ca_origin')}))"


def assert_job(conn, workspace_id, user_id, job_or_id):
    """Return the row after checking a private chat's current canonical owner."""
    if not _identifier(user_id):
        _unavailable()
    row = _row(conn, 'jobs', workspace_id, job_or_id)
    payload = row.get('payload')
    if not isinstance(payload, Mapping):
        _unavailable()
    if ('chat' not in payload and 'private_chat_ids' not in payload
            and payload.get('internal_purpose') not in {'video_prompt_plan','model_lab'}):
        return row
    if 'chat' in payload:
        binding = payload['chat']
        if (not isinstance(binding, Mapping) or not _identifier(binding.get('chat_id'))
                or not _identifier(binding.get('turn_id')) or not isinstance(binding.get('prompt_sha256'), str)
                or re.fullmatch('[a-f0-9]{64}', binding['prompt_sha256']) is None):
            _unavailable()
    allowed = conn.execute('SELECT 1 FROM jobs ca_job WHERE ca_job.id=%s AND ca_job.workspace_id=%s AND '
                           +visible_job_sql('ca_job'), (row['id'], workspace_id, user_id)).fetchone()
    if not allowed:
        _unavailable()
    return row


def assert_asset(conn, workspace_id, user_id, asset_or_id):
    """Guard a generated artifact through its original canonical job binding.

    Shared uploads have no generated manifest/job ID and keep their existing
    workspace policy. Copies retain the manifest origin and stay private while
    that origin belongs to a private chat.
    """
    if not _identifier(user_id):
        _unavailable()
    row = _row(conn, 'assets', workspace_id, asset_or_id)
    metadata = row.get('metadata')
    if not isinstance(metadata, Mapping):
        _unavailable()
    manifest = metadata.get('manifest')
    if manifest is None:
        return row
    if not isinstance(manifest, Mapping):
        _unavailable()
    if 'job_id' not in manifest:
        return row
    if not _identifier(manifest['job_id']):
        _unavailable()
    # A permitted copy can live in a different project/workspace from its
    # generated origin. Preserve existing copy authorization for legacy jobs;
    # a chat origin still requires that chat's current owner and membership.
    origin = conn.execute('SELECT * FROM jobs WHERE id=%s', (manifest['job_id'],)).fetchone()
    if not isinstance(origin, Mapping) or not isinstance(origin.get('payload'), Mapping):
        _unavailable()
    if ('chat' in origin['payload'] or 'private_chat_ids' in origin['payload']
            or origin['payload'].get('internal_purpose') in {'video_prompt_plan','model_lab'}):
        assert_job(conn, origin.get('workspace_id'), user_id, origin)
    return row
