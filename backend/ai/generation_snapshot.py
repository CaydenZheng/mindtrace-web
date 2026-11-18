"""Immutable, local generation inputs, separate from public UI usage metrics."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from ai import client


def snapshot(*, generation_id, operation, record_id, record_revision, content,
             messages, filled, max_tokens, output_ids, source_generation_id=None):
    payload = {'schema_version': '1.0', 'generation_id': generation_id, 'operation': operation,
               'record_id': record_id, 'record_revision': record_revision,
               'content': content, 'messages': deepcopy(messages),
               'template': {'name': filled.template_name, 'version': filled.template_version} if filled else None,
               'parameters': {'model': client.AI_MODEL, 'max_tokens': max_tokens,
                              'json_object': True, 'reasoning_effort': 'low', 'disable_thinking': False},
               'output_ids': list(output_ids), 'source_generation_id': source_generation_id,
               'created_at': datetime.now(timezone.utc).isoformat(),
               'capture': 'sanitized_application_input_before_provider_dispatch',
               'provider_retry_parameters': 'see_usage_trace'}
    payload['input_sha256'] = hashlib.sha256(json.dumps(
        {'content': content, 'messages': messages}, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return payload
