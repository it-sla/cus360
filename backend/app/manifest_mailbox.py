"""Get every box's tracking number from the UPS manifest emails. The CRM only has the main one.

    docker compose run --rm --no-deps backend python -m app.manifest_mailbox --days 30 [--save]

Without --save it only compares the emails with the CRM data. With it, box numbers go into
`packages` and nothing else is written: the CRM stays the source for shipments and money.
The mailbox is opened read-only, so nothing is marked read, moved or deleted.
"""
import argparse
import email
import imaplib
import re
import ssl
from datetime import date, datetime, timedelta
from email import policy
from email.utils import parseaddr

from sqlalchemy import select, text

from .core import settings
from .manifest_email import read_hkg_manifest, read_np_manifest
from .models import MasterAirWaybill, Package, Shipment

MAX_MESSAGE_BYTES = 25 * 1024 * 1024


class MailboxError(Exception):
    pass


def fetch_messages(days: int):
    """Yield raw messages from the allowed senders, oldest first."""
    senders = [s.strip().lower() for s in settings.manifest_mail_senders.split(',') if s.strip()]
    password = settings.manifest_mail_password.get_secret_value()
    if not (senders and settings.manifest_mail_username and password):
        raise MailboxError('Fill in MANIFEST_MAIL_USERNAME, MANIFEST_MAIL_PASSWORD and MANIFEST_MAIL_SENDERS in .env first.')
    # imaplib does not verify the server certificate unless given a context.
    box = imaplib.IMAP4_SSL(settings.manifest_mail_host, 993, ssl_context=ssl.create_default_context(), timeout=30)
    try:
        try:
            box.login(settings.manifest_mail_username, password)
        except imaplib.IMAP4.error:
            raise MailboxError('The mail server refused the sign-in. Check the address and app password in .env.') from None
        box.select('INBOX', readonly=True)
        since = (date.today() - timedelta(days=days)).strftime('%d-%b-%Y')
        ids = {i for s in senders for i in box.search(None, 'SINCE', since, 'FROM', f'"{s}"')[1][0].split()}
        for i in sorted(ids, key=int):
            size = re.search(rb'RFC822\.SIZE (\d+)', box.fetch(i, '(RFC822.SIZE)')[1][0])
            if size and int(size.group(1)) > MAX_MESSAGE_BYTES:
                continue
            raw = box.fetch(i, '(BODY.PEEK[])')[1][0][1]
            # The server matches FROM loosely (display names too); check the real address.
            if parseaddr(str(email.message_from_bytes(raw, policy=policy.default)['From']))[1].lower() in senders:
                yield raw
    finally:
        box.logout()


def read_message(raw: bytes) -> dict | None:
    """Parse one email. None when it has no NP Manifest attached (replies and so on)."""
    message = email.message_from_bytes(raw, policy=policy.default)
    files = {}
    for part in message.iter_attachments():
        name = (part.get_filename() or '').strip().lower()
        if name.startswith('np manifest') and name.endswith('.xls'):
            files['np'] = part.get_payload(decode=True)
        elif name.startswith('hkg manifest') and name.endswith('.xlsx'):
            files['hkg'] = part.get_payload(decode=True)
    if 'np' not in files:
        return None
    result = {'received': message['Date'].datetime if message['Date'] else None, 'shipments': [], 'hkg': None, 'problems': []}
    # The top header is the one our own mail server added; lower ones could be forged.
    if not re.search(r'\b(dkim|dmarc)=pass\b', str(message.get('Authentication-Results', '')), re.I):
        result['problems'].append('sender not verified by the mail server')
    try:
        manifest = read_np_manifest(files['np'])
        result['shipments'] = manifest['shipments']
        result['problems'] += manifest['problems']
        if 'hkg' not in files:
            raise ValueError('no HKG Manifest attached')
        result['hkg'] = hkg = read_hkg_manifest(files['hkg'])
    except ValueError as exc:
        result['problems'].append(str(exc))
        return result
    boxes = {p['package_id'] for s in result['shipments'] for p in s['packages']}
    if boxes != hkg['tracking']:
        result['problems'].append(f'{len(boxes ^ hkg["tracking"])} boxes are in only one of the two files')
    body = message.get_body(('plain', 'html'))
    words = re.sub(r'<[^>]+>|&nbsp;|\s', ' ', body.get_content()) if body else ''
    found = re.search(r'alert\s+Date\s*:?\s*(\d{1,2}-[A-Za-z]{3}-\d{4})', words, re.I)
    if not found:
        result['problems'].append('no Pre-alert Date in the email')
    elif datetime.strptime(found.group(1), '%d-%b-%Y').date() != hkg['manifest_date']:
        result['problems'].append(f'email says {found.group(1)}, HKG file says {hkg["manifest_date"]}')
    return result


def compare(db, parsed: dict) -> dict:
    """Differences between one emailed manifest and the shipments the CRM sync saved."""
    hkg, sent = parsed['hkg'], {s['shipment_number']: s for s in parsed['shipments']}
    mawb = hkg and db.scalar(select(MasterAirWaybill).where(
        MasterAirWaybill.mawb_number == hkg['mawb_number'], MasterAirWaybill.manifest_date == hkg['manifest_date']))
    if not mawb:
        return {'mawb': None}
    saved = {s.shipment_number: s for s in db.scalars(select(Shipment).where(Shipment.mawb_id == mawb.id))}
    both = sent.keys() & saved.keys()

    def differ(ours, theirs):
        return sorted(n for n in both if getattr(saved[n], theirs) is not None and sent[n][ours] != getattr(saved[n], theirs))

    return {'mawb': mawb, 'only_in_email': sorted(sent.keys() - saved.keys()), 'only_in_app': sorted(saved.keys() - sent.keys()),
            'weight': differ('weight_kg', 'actual_weight'), 'term': differ('pay_term', 'pay_term'),
            'pieces': differ('pieces', 'pieces'), 'country': differ('import_country', 'import_country')}


def save_boxes(db, parsed: dict) -> dict:
    """Store the box numbers of shipments the CRM sync already brought in.

    An email with any problem is held whole: a wrong link would show a customer someone
    else's box. Shipments not in the app yet are counted as waiting and picked up next time.
    """
    result = {'added': 0, 'waiting': 0, 'held': bool(parsed['problems'])}
    if result['held']:
        return result
    saved = {s.shipment_number: s for s in db.scalars(select(Shipment).where(
        Shipment.shipment_number.in_([s['shipment_number'] for s in parsed['shipments']])))}
    known = set(db.scalars(select(Package.package_id).where(
        Package.package_id.in_([p['package_id'] for s in parsed['shipments'] for p in s['packages']]))))
    for s in parsed['shipments']:
        shipment = saved.get(s['shipment_number'])
        if not shipment:
            result['waiting'] += 1
            continue
        rest = [p['weight_kg'] for p in s['packages'][1:]]
        for number, box in enumerate(s['packages'], 1):
            if box['package_id'] in known:
                continue
            weight, note = box['weight_kg'], None
            if number == 1 and rest and s['weight_kg'] and None not in rest and s['weight_kg'] > sum(rest):
                weight, note = s['weight_kg'] - sum(rest), 'Weight worked out from the shipment total'
            db.add(Package(shipment_id=shipment.id, package_id=box['package_id'], piece_number=number,
                           package_weight=weight, weight_unit='KGS', remarks=note))
            result['added'] += 1
    db.flush()
    return result


def sync_boxes(db, days: int = 7) -> dict:
    total = {'emails': 0, 'added': 0, 'waiting': 0, 'held': 0}
    for raw in fetch_messages(days):
        if parsed := read_message(raw):
            total['emails'] += 1
            for key, value in save_boxes(db, parsed).items():
                total[key] += value
    db.commit()
    return total


def main():
    from .db import SessionLocal
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--days', type=int, default=30)
    parser.add_argument('--save', action='store_true')
    args = parser.parse_args()
    try:
        with SessionLocal() as db:
            if args.save:
                print('{emails} emails: {added} boxes added, {waiting} shipments not in the app yet, {held} emails held'.format(**sync_boxes(db, args.days)))
            else:
                report(db, args.days)
    except MailboxError as exc:
        raise SystemExit(str(exc)) from None


def report(db, days):
    db.execute(text('SET TRANSACTION READ ONLY'))
    count = 0
    for raw in fetch_messages(days):
        parsed = read_message(raw)
        if not parsed:
            continue
        count += 1
        hkg, result = parsed['hkg'], compare(db, parsed)
        print(f"\n{hkg['manifest_date'] if hkg else 'no date'}  MAWB {hkg['mawb_number'] if hkg else '?'}  "
              f"received {parsed['received'] or 'unknown'}  {len(parsed['shipments'])} shipments")
        if result['mawb'] is None:
            print('  not in the app')
        else:
            if parsed['received']:
                print(f"  email was {(result['mawb'].created_at - parsed['received']).total_seconds() / 3600:.0f} hours ahead of the CRM sync")
            for key, value in result.items():
                if key != 'mawb' and value:
                    print(f"  {key.replace("_", " ")}: {len(value)}  {', '.join(value[:3])}")
        for problem in parsed['problems']:
            print(f'  check: {problem}')
    print(f'\n{count} manifest emails read. Nothing was saved.')
    db.rollback()


if __name__ == '__main__':
    main()
