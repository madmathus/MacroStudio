"""Convert a prompt to macro data using an optional local Ollama model."""
import http.client
import json

MODEL = 'qwen2.5:3b'
SCHEMA = {
    'type': 'object',
    'required': ['repeat', 'steps', 'question'],
    'additionalProperties': False,
    'properties': {
        'repeat': {'type': 'boolean'},
        'question': {'type': 'string'},
        'steps': {
            'type': 'array',
            'maxItems': 100,
            'items': {
                'type': 'object',
                'required': ['key', 'ms', 'action'],
                'additionalProperties': False,
                'properties': {
                    'key': {'type': 'string'},
                    'ms': {'anyOf': [
                        {'type': 'integer', 'minimum': 1, 'maximum': 86400000},
                        {'type': 'string', 'enum': ['hold']},
                    ]},
                    'action': {'type': 'string', 'enum': ['hold', 'press', 'down', 'up']},
                },
            },
        },
    },
}

INSTRUCTIONS = """Translate the user's request into the macro JSON schema.
Output macro data only. Actions run sequentially. Repeat by default unless the
user asks to run once. Bytes of code, scripts and commands are unsupported.
Convert all durations to milliseconds. Idle, do nothing, pause, rest means key
WAIT, action hold, with the requested duration. A normal tap uses action press,
30 ms by default. For a timed key hold use action hold and the duration. For a
continuous hold with no later steps, use action hold, ms "hold", repeat false.
Use action down/up with ms 1 for keys explicitly kept down across other steps
and released later. For a tap every N ms, split the interval into press and WAIT
steps totaling N ms. Use LCLICK/RCLICK for mouse clicks. Keys may be characters,
standard key names or chords like CTRL+C. F8 and PAGE DOWN are reserved.
Examples:
"hold w for two seconds, then do nothing for a second" ->
{"repeat":true,"question":"","steps":[{"key":"W","ms":2000,"action":"hold"},{"key":"WAIT","ms":1000,"action":"hold"}]}
"press space, chill for half a second, press space again, just once" ->
{"repeat":false,"question":"","steps":[{"key":"SPACE","ms":30,"action":"press"},{"key":"WAIT","ms":500,"action":"hold"},{"key":"SPACE","ms":30,"action":"press"}]}
If necessary information is missing or the request is unsupported, return
empty steps and a short question or explanation. Otherwise set question to "".
"""


def interpret(prompt):
    if len(prompt) > 4000:
        raise ValueError('Shorten the description to 4,000 characters for local AI.')
    payload = {
        'model': MODEL,
        'messages': [
            {'role': 'system', 'content': INSTRUCTIONS},
            {'role': 'user', 'content': prompt},
        ],
        'format': SCHEMA,
        'stream': False,
        'keep_alive': 0,
        'options': {'temperature': 0, 'num_predict': 2048},
    }
    connection = http.client.HTTPConnection('127.0.0.1', 11434, timeout=120)
    try:
        connection.request('POST', '/api/chat', json.dumps(payload),
                           {'Content-Type': 'application/json'})
        response = connection.getresponse()
        if response.status == 404:
            raise ValueError(f'The local model is missing. In PowerShell, run ollama pull {MODEL}.')
        if response.status != 200:
            raise ValueError(f'Ollama returned HTTP {response.status}. Check that Ollama is running.')
        content = response.read(262145)
        if len(content) > 262144:
            raise ValueError('The local model returned too much data.')
    except ConnectionRefusedError as exc:
        raise ValueError('Install Ollama from ollama.com/download/windows and open it. '
                         f'Then run ollama pull {MODEL} in PowerShell and try again.') from exc
    except TimeoutError as exc:
        raise ValueError('Local AI took too long. Try a shorter description.') from exc
    except (http.client.HTTPException, OSError) as exc:
        raise ValueError('Could not communicate with Ollama. Restart Ollama and try again.') from exc
    finally:
        connection.close()

    try:
        response_data = json.loads(content)
        result = json.loads(response_data['message']['content'])
        if set(result) != {'repeat', 'steps', 'question'} or not isinstance(result['question'], str):
            raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError('Local AI did not return a valid macro. Try rephrasing.') from exc
    if result['question']:
        raise ValueError(result['question'][:500])
    return {'repeat': result['repeat'], 'steps': result['steps']}
