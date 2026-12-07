#!/usr/bin/env python3
"""Call the private VPOD literature curation API using a provisioned credential."""

import argparse
import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


DEFAULT_URL = 'https://visphys.eemb.ucsb.edu'


class RefuseRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--token-file', type=Path, help='Read the bearer token from this private file')
    commands = parser.add_subparsers(dest='command', required=True)
    queue = commands.add_parser('queue', help='Read one private batch')
    queue.add_argument('--limit', type=int, default=15, choices=range(1, 31), metavar='1..30')
    queue.add_argument('--only-unreviewed', action='store_true',
                       help='Skip papers the agent has already deferred')
    decide = commands.add_parser('decide', help='Record one authorized curation decision')
    decide.add_argument('candidate_id', type=int)
    decide.add_argument('--input', type=argparse.FileType('r', encoding='utf-8-sig'), default=sys.stdin)
    args = parser.parse_args()

    base = os.environ.get('VPOD_CURATION_URL', DEFAULT_URL).rstrip('/')
    site = urlsplit(base)
    if site.scheme != 'https' or not site.hostname or site.username or site.password or site.path or site.query or site.fragment:
        parser.exit(2, 'Use an HTTPS origin for VPOD_CURATION_URL.\n')
    try:
        token = (args.token_file.read_text(encoding='utf-8-sig') if args.token_file is not None
                 else os.environ.get('VPOD_CURATION_TOKEN', '')).strip()
    except (OSError, UnicodeError):
        parser.exit(2, 'The configured VPOD token file could not be read.\n')
    if not token or not token.isascii() or any(character.isspace() for character in token):
        parser.exit(2, 'Supply a VPOD token with --token-file or VPOD_CURATION_TOKEN.\n')

    if args.command == 'queue':
        params = {'limit': args.limit}
        if args.only_unreviewed:
            params['only_unreviewed'] = 'true'
        path = '/api/curation/queue/?' + urlencode(params)
    else:
        path = f'/api/curation/candidates/{args.candidate_id}/decision/'
    headers = {'Authorization': 'Bearer ' + token, 'Accept': 'application/json'}
    data = None
    if args.command == 'decide':
        try:
            data = json.dumps(json.load(args.input)).encode()
        except ValueError as exc:
            parser.exit(2, f'Invalid decision JSON: {exc}\n')
        headers['Content-Type'] = 'application/json'

    try:
        request = Request(base + path, data=data, headers=headers)
        with build_opener(RefuseRedirects()).open(request, timeout=30) as response:
            print(json.dumps(json.load(response), indent=2))
    except HTTPError as exc:
        print(f'VPOD returned HTTP {exc.code}', file=sys.stderr)
        if exc.headers and exc.headers.get_content_type() == 'application/json':
            print(exc.read(4096).decode(errors='replace').replace(token, '[redacted]'), file=sys.stderr)
        return 1
    except (URLError, TimeoutError, ValueError):
        print('The VPOD API request failed or returned an invalid response.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
