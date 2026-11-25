"""Disclose the workspace retention cap already enforced by job quotes."""
from copy import deepcopy


def apply_workspace_retention(feed:dict,workspace_retention_days:int|None)->dict:
    """Copy a catalog and shorten existing retention terms for this workspace.

    The catalog supplies plan/source limits and workspace policy is validated
    before storage. This projection neither discovers nor changes that policy.
    """
    result=deepcopy(feed)
    if workspace_retention_days is not None:
        for capability in result['capabilities']:
            existing=capability.get('retention_days')
            if existing is not None:
                capability['retention_days']=min(existing,workspace_retention_days)
    return result
