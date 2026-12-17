import json
import os
import stat
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from uuid import UUID

import requests


class PaperclipError(Exception):
    pass


def uuid_value(value):
    try:
        return UUID(str(value))
    except ValueError:
        return None


@dataclass(frozen=True)
class Paperclip:
    url: str
    token: str = field(repr=False)
    company_id: str
    agent_id: str
    relay_agent_id: str
    thomas_user_id: int

    @classmethod
    def load(cls):
        path = os.environ.get('NOR_SHEF_STATE_FILE', '/state/nor-shef.json')
        if not path:
            raise PaperclipError
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(descriptor, 'rb') as state:
                info = os.fstat(state.fileno())
                if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600:
                    raise ValueError
                data = json.loads(state.read(8193))
            url = urlsplit(data['url'])
            if (url.scheme != 'https' or not url.hostname or url.username or url.password
                    or url.path.rstrip('/') or url.query or url.fragment or not data['token']):
                raise ValueError
            company, agent, relay = (str(UUID(data[key])) for key in ('company_id', 'agent_id', 'relay_agent_id'))
            user_id = data['thomas_user_id']
            if type(user_id) is not int or user_id < 1 or relay == agent or not isinstance(data['token'], str):
                raise ValueError
            return cls(url.geturl().rstrip('/'), data['token'], company, agent, relay, user_id)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
            raise PaperclipError from None

    def allows(self, request):
        return request.user.pk == self.thomas_user_id and request.space.pk == 1

    def request(self, method, path, payload=None):
        try:
            with requests.Session() as session:
                session.trust_env = False
                with session.request(
                    method, self.url + path, json=payload,
                    headers={'Authorization': f'Bearer {self.token}'},
                    allow_redirects=False, timeout=(3, 8), stream=True,
                ) as response:
                    if not 200 <= response.status_code < 300:
                        raise PaperclipError
                    body = bytearray()
                    for chunk in response.iter_content(65536):
                        body.extend(chunk)
                        if len(body) > 4 * 1024 * 1024:
                            raise PaperclipError
                    return json.loads(body)
        except (requests.RequestException, ValueError, RecursionError):
            raise PaperclipError from None

    def create_issue(self, draft_id):
        issue = self.request('POST', f'/api/companies/{self.company_id}/issues', {
            'title': 'NOR Kitchen conversation', 'visibility': 'private', 'parentId': None,
            'assigneeAgentId': self.agent_id, 'status': 'todo', 'allowDuplicate': True,
            'idempotencyKey': f'nor-kitchen:{draft_id}',
        })
        if (not isinstance(issue, dict) or issue.get('visibility') != 'private'
                or issue.get('assigneeAgentId') != self.agent_id or issue.get('companyId') != self.company_id):
            raise PaperclipError
        issue_id = uuid_value(issue.get('id'))
        if issue_id is None:
            raise PaperclipError
        return issue_id

    def comments(self, issue_id):
        comments = self.request('GET', f'/api/issues/{issue_id}/comments')
        if not isinstance(comments, list):
            raise PaperclipError
        return [row for row in comments if isinstance(row, dict) and row.get('issueId') == str(issue_id)]

    def post_comment(self, issue_id, body):
        comment = self.request('POST', f'/api/issues/{issue_id}/comments', {'body': body})
        comment_id = self.relay_comment_id(issue_id, comment, body)
        if comment_id is None:
            raise PaperclipError
        return comment_id

    def relay_comment_id(self, issue_id, comment, body):
        if (isinstance(comment, dict) and comment.get('issueId') == str(issue_id)
                and comment.get('authorAgentId') == self.relay_agent_id and comment.get('body') == body):
            return uuid_value(comment.get('id'))
        return None
