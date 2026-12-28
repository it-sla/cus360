"""CRM customer contacts: exact ICRIS, fill blanks only, differing duplicate rows keep both."""
import uuid

from app.crm_parser import parse_customer_info
from app.crm_sync import sync_customer_contacts
from app.db import SessionLocal
from app.models import Company

HEAD = ['Sno', 'Company Name', 'Icris', 'Last Shipment', 'Type', 'User', 'Win', 'Owner Name', 'Owner Address', 'Phone/Mobine', 'Email']


def page(*rows):
    def tr(cells):
        return '<tr>' + ''.join(f'<td>{c}</td>' for c in cells) + '</tr>'
    return (f'<html><table id="MainContent_tbl_Header">{tr(HEAD)}</table>'
            f'<table id="MainContent_tbl_Quotation">{"".join(tr(r) for r in rows)}</table></html>')


def row(icris, owner='', address='', phone='', email='', shipped=''):
    return ['1', 'Acme', icris, shipped, 'SME', 'PR', '', owner, address, phone, email]


def run(company_fields, *rows):
    icris = 'T' + uuid.uuid4().hex[:7].upper()
    db = SessionLocal()
    try:
        company = Company(icris_number=icris, company_name='Acme', normalized_name='acme', **company_fields)
        db.add(company)
        db.flush()
        parsed = parse_customer_info(page(*[row(f' {icris.lower()} ', **r) for r in rows]))
        stats = sync_customer_contacts(db, parsed)
        db.flush()
        db.refresh(company)
        return company, stats
    finally:
        db.rollback()
        db.close()


def test_fills_blanks_from_any_duplicate_row():
    c, stats = run({}, {}, {'owner': 'Test Owner', 'address': 'Test Street', 'phone': '9800000000', 'email': 'a@b.com'})
    assert (c.owner_name, c.address, c.phone, c.email) == ('Test Owner', 'Test Street', '9800000000', 'a@b.com')
    assert stats['companies_updated'] == 1 and stats['combined'] == []


def test_never_overwrites_or_touches_manual_fields():
    c, _ = run({'phone': '111', 'manual_override_fields': ['address']}, {'phone': '222', 'address': 'Test Street'})
    assert c.phone == '111' and c.address is None


def test_differing_duplicates_keep_both_newest_shipment_first():
    c, stats = run({}, {'phone': '984-111', 'owner': 'Ram', 'shipped': '01/05/2024'},
                   {'phone': '984222', 'owner': ' ram ', 'email': 'a@b.com c@d.com', 'shipped': '03/09/2026'})
    assert c.phone == '984222 / 984-111' and c.owner_name == 'ram'
    assert c.email == 'a@b.com / c@d.com'
    assert sorted(x['field'] for x in stats['combined']) == ['email', 'phone']


def test_placeholders_and_bad_emails_are_ignored():
    c, _ = run({}, {'phone': '-', 'email': 'none', 'address': '.'})
    assert (c.phone, c.email, c.address) == (None, None, None)
