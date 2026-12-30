"""All values are made up; no real mailbox or customer data."""
import io
import ssl
from datetime import date, datetime
from email.message import EmailMessage

import openpyxl
import pytest
from pydantic import SecretStr

from app import manifest_mailbox as mb
from app.manifest_email import read_hkg_manifest

BOX = '1ZTEST010000000001'
HEADERS = ['Tracking Number', 'FlightNumber', 'Import Date', 'MAWB Number']


def hkg(*rows):
    book = openpyxl.Workbook()
    for r in [HEADERS, *rows]:
        book.active.append(r)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


GOOD = [BOX + '  ', 'CPA640', datetime(2026, 12, 13), '160 00000011']


def message(day='13-Dec-2026', verified=True, np=True, sender='UPS <ops@example.com>'):
    m = EmailMessage()
    m['From'], m['Date'] = sender, 'Sun, 13 Dec 2026 19:28:00 +0545'
    if verified:
        m['Authentication-Results'] = 'mx.example.com; dkim=pass'
    m.set_content(f'*** Pre- Alert***\nPre - alert Date : {day} Origin : KTM')
    if np:
        m.add_attachment(b'np', maintype='application', subtype='vnd.ms-excel', filename='NP Manifest.xls')
    m.add_attachment(hkg(GOOD), maintype='application', subtype='octet-stream', filename='HKG Manifest A..xlsx')
    return m.as_bytes()


@pytest.fixture(autouse=True)
def fake_np(monkeypatch):
    monkeypatch.setattr(mb, 'read_np_manifest', lambda _: {'problems': [], 'shipments': [
        {'shipment_number': BOX, 'packages': [{'package_id': BOX}]}]})


def test_hkg_reader():
    r = read_hkg_manifest(hkg(GOOD))
    assert (r['mawb_number'], r['manifest_date'], r['flight_number'], r['tracking']) == ('16000000011', date(2026, 12, 13), 'CPA640', {BOX})
    with pytest.raises(ValueError, match='one MAWB Number, found 2'):
        read_hkg_manifest(hkg(GOOD, [*GOOD[:3], '160 00000022']))


def test_message_checks():
    assert mb.read_message(message())['problems'] == []
    assert mb.read_message(message(np=False)) is None
    assert 'HKG file says 2026-12-13' in mb.read_message(message(day='14-Dec-2026'))['problems'][0]
    assert mb.read_message(message(verified=False))['problems'] == ['sender not verified by the mail server']


def test_mailbox_is_read_only_verified_and_checks_the_real_sender(monkeypatch):
    calls = []
    mails = {b'1': message(sender='"ops@example.com" <bad@evil.test>'), b'2': message()}

    class Fake:
        def __init__(self, host, port, ssl_context, timeout):
            assert ssl_context.verify_mode == ssl.CERT_REQUIRED and ssl_context.check_hostname

        def login(self, *_): pass
        def logout(self): calls.append('logout')
        def select(self, box, readonly=False): assert readonly
        def search(self, *_): return 'OK', [b'1 2']

        def fetch(self, i, what):
            calls.append(what)
            return 'OK', [b'1 (RFC822.SIZE 100)'] if 'SIZE' in what else [(b'', mails[i])]

    monkeypatch.setattr(mb.imaplib, 'IMAP4_SSL', Fake)
    monkeypatch.setattr(mb.settings, 'manifest_mail_username', 'me@example.com')
    monkeypatch.setattr(mb.settings, 'manifest_mail_password', SecretStr('x'))
    monkeypatch.setattr(mb.settings, 'manifest_mail_senders', 'ops@example.com')
    assert list(mb.fetch_messages(30)) == [mails[b'2']]
    assert set(calls) == {'(RFC822.SIZE)', '(BODY.PEEK[])', 'logout'}


def test_compare_lists_each_kind_of_difference():
    from app.db import SessionLocal
    from app.models import MasterAirWaybill, Shipment

    def ship(n, **over):
        return {'shipment_number': n, 'weight_kg': 5, 'pay_term': 'PP', 'pieces': 1, 'import_country': 'US', **over}
    same, changed, new, gone = (f'1ZTEST02000000000{i}' for i in range(1, 5))
    parsed = {'hkg': {'mawb_number': '16000000099', 'manifest_date': date(2026, 12, 13)},
              'shipments': [ship(same), ship(changed, weight_kg=4, pay_term='FD'), ship(new)]}
    with SessionLocal() as db:
        assert mb.compare(db, parsed) == {'mawb': None}
        mawb = MasterAirWaybill(mawb_number='16000000099', manifest_date=date(2026, 12, 13))
        db.add(mawb)
        db.flush()
        db.add_all(Shipment(shipment_number=n, source='crm', mawb_id=mawb.id, actual_weight=5, pay_term='PP', pieces=1,
                            import_country='US') for n in (same, changed, gone))
        db.flush()
        result = mb.compare(db, parsed)
        db.rollback()
    assert result.pop('mawb') is mawb
    assert result == {'only_in_email': [new], 'only_in_app': [gone], 'weight': [changed], 'term': [changed], 'pieces': [], 'country': []}
