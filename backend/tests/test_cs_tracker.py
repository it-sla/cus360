"""All values are made up; no real CS or customer data."""
from datetime import date
from types import SimpleNamespace as N

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from app import cs_tracker as cs, manifest_mailbox as mb
from app.db import SessionLocal
from app.models import Company, CsBoxStatus, Package, Shipment

A, B, C = (f'1ZTEST0300000000{i:02d}' for i in range(1, 4))


def case(tracking, **over):
    return {'tracking': tracking, 'state': 'open', 'upsStatus': 'In Transit', 'issueType': 'None', 'upsScanDate': '2026-12-28',
            'ern': 0, 'claimStage': None, 'email': 'a@b.test', 'phone': '1234567', 'lastNote': 'secret note', **over}


def tracker(cases, late=(), login=200):
    def handle(request):
        seen.append((request.method, request.url.path))
        return {'/api/login': httpx.Response(login, json={'ok': login == 200}), '/api/cases': httpx.Response(200, json={'cases': cases}),
                '/api/awbs': httpx.Response(200, json={'awbs': []}),
                '/api/reports': httpx.Response(200, json={'late': {'list': [{'tracking': t} for t in late]}})}[request.url.path]
    seen = []
    return N(seen=seen, transport=httpx.MockTransport(handle))


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setattr(cs.settings, 'cs_tracker_url', 'http://cs.test')
    monkeypatch.setattr(cs.settings, 'cs_tracker_password', SecretStr('x'))


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session
        session.rollback()


def test_rows_keep_no_contacts_and_judge_problems():
    rows = {r['tracking']: r for r in cs.build_rows(
        [case(A, issueType='Customs hold'), case(B, claimStage='Under review'), case(C, state='claim', claimStage='Paid')],
        [{'tracking': A, 'ups': {'category': 'Delivered', 'date': '2026-12-29'}}], [{'tracking': B}, {'tracking': C}])}
    assert not any(x in str(rows) for x in ('a@b.test', '1234567', 'secret'))
    assert (rows[A]['status'], rows[A]['problem'], rows[A]['late']) == ('In Transit', True, False)
    assert (rows[B]['claim'], rows[B]['problem'], rows[B]['late']) == (True, True, True)
    assert rows[C] == {'tracking': C, 'status': 'Claim Issued', 'issue': None, 'last_scan': date(2026, 12, 28), 'claim': False,
                       'is_open': False, 'late': False, 'problem': False}


def test_only_login_is_not_a_get_and_a_short_copy_is_refused(db):
    t = tracker([case(A), case(B), case(C)], late=[B])
    assert cs.sync_cs_status(db, t.transport) == 3
    assert [m for m, _ in t.seen] == ['POST', 'GET', 'GET', 'GET']
    with pytest.raises(cs.CsTrackerError, match='keeping the old copy'):
        cs.sync_cs_status(db, tracker([case(A)]).transport)
    assert db.scalar(select(func.count()).select_from(CsBoxStatus)) == 3


def test_refused_sign_in_stops_at_one_attempt():
    t = tracker([], login=401)
    with pytest.raises(cs.CsSignInRefused):
        cs.fetch(t.transport)
    assert t.seen == [('POST', '/api/login')]


def headline(pieces, *boxes):
    """boxes: (status, last scan day, optional issue) for each numbered box, or None when nothing is known."""
    numbers = [f'BOX{i}' for i in range(len(boxes))]
    shipment = N(shipment_number='BOX0', pieces=pieces, packages=[N(package_id=n, piece_number=i, package_weight=None, remarks=None)
                                                                 for i, n in enumerate(numbers)])
    statuses = {n: N(status=b[0], issue=b[2] if len(b) > 2 else None, last_scan=date(2026, 12, b[1]), late=False, claim=False) for n, b in zip(numbers, boxes) if b}
    out = cs.describe(shipment, statuses)
    return out['label'], out['tone']


D, T, X = ('Delivered', 28), ('In Transit', 28), ('Delivery Exception', 28)


@pytest.mark.parametrize('pieces,boxes,expected', [
    (1, [T], ('In Transit', 'grey')),
    (1, [None], (None, 'grey')),
    (6, [D] * 6, ('Delivered · 6 boxes', 'green')),
    (6, [D] * 5 + [T], ('5 of 6 delivered', 'grey')),
    (6, [D] * 5 + [X], ('Delivery Exception · 1 of 6', 'red')),
    (6, [D] * 4 + [X, ('Investigation', 28)], ('2 of 6 with a problem', 'red')),
    (6, [D] * 5 + [('In Transit', 20)], ('1 of 6 no recent scan', 'amber')),
    (1, [(*T, 'Customs hold')], ('Customs hold', 'amber')),
    (2, [T, (*T, 'Return to Sender')], ('Return to Sender · 1 of 2', 'red')),
    (1, [(None, 28, 'Return to Sender')], ('Return to Sender', 'red')),
    (2, [(*D, 'Customs hold'), D], ('Delivered · 2 boxes', 'green')),  # settled, so no longer an issue
    (6, [D], ('1 of 6 delivered', 'grey')),  # main box alone never reads as delivered
    (6, [T], ('In Transit · 1 of 6 known', 'grey')),
    (3, [T] * 3, ('In Transit · 3 boxes', 'grey')),
])
def test_headline(pieces, boxes, expected):
    assert headline(pieces, *boxes) == expected


def parsed(*numbers, weight=62, problems=()):
    return {'problems': list(problems), 'shipments': [{'shipment_number': numbers[0], 'weight_kg': weight, 'packages': [
        {'package_id': n, 'weight_kg': None if i == 0 else 23} for i, n in enumerate(numbers)]}]}


def test_save_boxes_then_search_list_and_summary(client):
    with SessionLocal() as db:
        assert mb.save_boxes(db, parsed(A, B)) == {'added': 0, 'waiting': 1, 'held': False}
        db.add(Shipment(shipment_number=A, source='crm', pieces=2))
        db.flush()
        assert mb.save_boxes(db, parsed(A, B, problems=['x']))['held'] is True
        assert mb.save_boxes(db, parsed(A, B))['added'] == 2
        assert mb.save_boxes(db, parsed(A, B))['added'] == 0
        assert [int(p.package_weight) for p in db.scalars(select(Package).where(Package.package_id.in_([A, B])).order_by(Package.piece_number))] == [39, 23]
        cs.sync_cs_status(db, tracker([case(A, state='delivered'), case(B, upsStatus='Delivery Exception'), case(C)]).transport)
        db.commit()
    try:
        [item] = client.get('/api/v1/shipments', params={'q': B}).json()['items']
        assert item['shipment_number'] == A and item['cs']['label'] == 'Delivery Exception · 1 of 2'
        assert A in [i['shipment_number'] for i in client.get('/api/v1/shipments', params={'cs': 'problem'}).json()['items']]
        assert [b['tracking'] for b in client.get(f"/api/v1/shipments/{item['id']}").json()['cs']['boxes']] == [A, B]
        summary = client.get('/api/v1/cs/summary').json()
        assert (summary['open_boxes'], summary['problem_boxes'], summary['problem_awbs'], summary['unlinked']) == (1, 1, 1, 1)
        assert summary['updated_at']
    finally:
        with SessionLocal() as db:
            db.query(CsBoxStatus).delete()
            db.delete(db.scalar(select(Shipment).where(Shipment.shipment_number == A)))
            db.commit()


def test_company_cases_match_by_number_then_icris(client):
    """The unlinked box names another shipper's ICRIS, so it must not appear here."""
    other = '1ZOTHER10300000001'
    with SessionLocal() as db:
        company = Company(icris_number='TEST03', company_name='CS Test Co', normalized_name='cs test co', source='manual',
                          name_source='manual', assigned_ae_code='CSAE1')
        db.add(company)
        db.flush()
        cid = company.id
        s = Shipment(shipment_number=A, source='crm', pieces=2, company_id=cid, shipment_date=date.today())
        s.packages = [Package(package_id=A, piece_number=1), Package(package_id=B, piece_number=2)]
        db.add_all([s, Shipment(shipment_number='CSTESTNOCASE', source='crm', pieces=1, company_id=cid, shipment_date=date.today())])
        db.query(CsBoxStatus).delete()
        cs.sync_cs_status(db, tracker([case(A, state='delivered'), case(B, issueType='Customs hold'), case(C), case(other)], late=[B]).transport)
        db.commit()
    try:
        out = client.get(f'/api/v1/companies/{cid}/cs-cases').json()
        assert [(c['tracking'], c['is_open'], bool(c['shipment_id'])) for c in out['cases']] == [(A, 1, True), (C, 1, False)]
        assert out['cases'][0]['cs']['label'] == 'Customs hold · 1 of 2'
        assert out['totals'] == {'is_open': {'awbs': 2, 'boxes': 2}, 'late': {'awbs': 1, 'boxes': 1}, 'claim': {'awbs': 0, 'boxes': 0}}
        assert out['rate'] == {'days': 90, 'problems': 1, 'shipments': 2} and out['updated_at']
        with SessionLocal() as db:
            from fastapi import HTTPException
            from app.main import company_cs_cases
            assert company_cs_cases(cid, db, 'CSAE1')['cases']
            with pytest.raises(HTTPException) as refused:
                company_cs_cases(cid, db, 'OTHERAE')
            assert refused.value.status_code == 404
    finally:
        with SessionLocal() as db:
            db.query(CsBoxStatus).delete()
            for x in db.scalars(select(Shipment).where(Shipment.company_id == cid)):
                db.delete(x)
            db.flush()
            db.delete(db.get(Company, cid))
            db.commit()
