"""Read-only copy of the CS team's status for each box (tracking number).

    docker compose run --rm --no-deps backend python -m app.cs_tracker

The only request that is not a GET is the sign-in. The CS tracker also returns emails, phone
numbers and notes; build_rows picks fields one by one so none of those are ever kept.
"""
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import httpx
from sqlalchemy import delete, exists, func, insert, or_, select
from sqlalchemy.orm import selectinload

from .core import settings
from .models import CrmSyncState, CsBoxStatus, Package, Shipment, now
from .utils import normalize_icris

STATE = 'cs_status'
CLOSED = {'delivered': 'Delivered', 'rts': 'Return to Sender', 'claim': 'Claim Issued'}
# Most serious first. The CS tracker has no "Lost" status; Investigation and Claim cover it.
RED = ['Claim Issued', 'Investigation', 'Return to Sender', 'Delivery Exception']
AMBER = ['Customs / Clearance', 'Duty & Payment']
NOT_ISSUES = {'None', 'Tracking note', 'Other'}  # same list as the CS tracker's realReason()
QUIET_DAYS = 3
RATE_DAYS = 90


class CsTrackerError(Exception):
    pass


class CsSignInRefused(CsTrackerError):
    """Five wrong passwords lock us out there, so callers must wait before trying again."""


def fetch(transport: httpx.BaseTransport | None = None) -> tuple[list, list, list]:
    password = settings.cs_tracker_password.get_secret_value()
    if not (settings.cs_tracker_url and password):
        raise CsTrackerError('Fill in CS_TRACKER_URL and CS_TRACKER_PASSWORD in .env first.')
    try:
        with httpx.Client(base_url=settings.cs_tracker_url, timeout=30, transport=transport) as client:
            login = client.post('/api/login', json={'username': settings.cs_tracker_user, 'password': password})
            if login.status_code in (401, 429):
                raise CsSignInRefused('The CS tracker refused the sign-in.')
            login.raise_for_status()

            def get(path):
                response = client.get(path)
                response.raise_for_status()
                return response.json()
            return (get('/api/cases?state=all')['cases'], get('/api/awbs')['awbs'], get('/api/reports')['late']['list'])
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        raise CsTrackerError(f'The CS tracker could not be read ({type(exc).__name__}).') from exc


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def build_rows(cases: list, awbs: list, late: list) -> list[dict]:
    late_numbers = {x['tracking'].upper() for x in late}
    rows = {}
    for a in awbs:
        if ups := a.get('ups'):
            rows[a['tracking'].upper()] = {'status': ups['category'], 'issue': None, 'last_scan': _day(ups.get('date')), 'claim': False,
                                           'is_open': ups['category'] not in CLOSED.values()}
    for c in cases:
        tracking = c['tracking'].upper()
        seen = rows.get(tracking) or {}
        stage = (c.get('claimStage') or '').strip()
        is_open = c['state'] == 'open'
        rows[tracking] = {
            'status': CLOSED.get(c['state']) or c.get('upsStatus') or seen.get('status'),
            'issue': c.get('issueType') if c.get('issueType') not in NOT_ISSUES else None,
            'last_scan': _day(c.get('upsScanDate')) or seen.get('last_scan'),
            'claim': is_open and bool(c.get('ern') or stage) and stage.lower() not in ('paid', 'rejected'),
            'is_open': is_open,
        }
    return [{'tracking': t, **r, 'late': r['is_open'] and t in late_numbers,
             'problem': r['is_open'] and bool(r['issue'] or r['claim'] or r['status'] in RED + AMBER)} for t, r in rows.items()]


def sync_cs_status(db, transport: httpx.BaseTransport | None = None) -> int:
    """Replace the copy with the CS tracker's current state. Keeps the old copy on any failure."""
    rows = build_rows(*fetch(transport))
    before = db.scalar(select(func.count()).select_from(CsBoxStatus))
    if not rows or len(rows) < before / 2:
        raise CsTrackerError(f'The CS tracker sent {len(rows)} boxes but {before} were known; keeping the old copy.')
    db.execute(delete(CsBoxStatus))
    db.execute(insert(CsBoxStatus), rows)
    _state(db).last_successful_sync_at = now()
    return len(rows)


def _state(db) -> CrmSyncState:
    state = db.scalar(select(CrmSyncState).where(CrmSyncState.entity_type == STATE))
    if not state:
        state = CrmSyncState(entity_type=STATE, cursor_json={})
        db.add(state)
        db.flush()
    return state


def run_if_due(db) -> str | None:
    """Every 15 minutes; an hour after a refused sign-in. Returns the result when it ran."""
    if not (settings.cs_tracker_url and settings.cs_tracker_password.get_secret_value()):
        return None
    last = _state(db).cursor_json or {}
    wait = timedelta(minutes=60 if last.get('result') == 'refused' else 15)
    if last.get('at') and now() - datetime.fromisoformat(last['at']) < wait:
        db.rollback()
        return None
    try:
        sync_cs_status(db)
        result = 'synced'
    except CsTrackerError as exc:
        db.rollback()
        result = 'refused' if isinstance(exc, CsSignInRefused) else 'failed'
    _state(db).cursor_json = {'at': now().isoformat(), 'result': result}
    db.commit()
    return result


def shipments_with(condition):
    """Shipment ids where any box, main or extra, meets a CsBoxStatus condition."""
    numbers = select(CsBoxStatus.tracking).where(condition)
    return select(Shipment.id).where(or_(
        Shipment.shipment_number.in_(numbers),
        Shipment.id.in_(select(Package.shipment_id).where(Package.package_id.in_(numbers)))))


def load_statuses(db, shipments) -> dict[str, CsBoxStatus]:
    numbers = {s.shipment_number for s in shipments} | {p.package_id for s in shipments for p in s.packages}
    return {r.tracking: r for r in db.scalars(select(CsBoxStatus).where(CsBoxStatus.tracking.in_(numbers)))}


def describe(shipment, statuses: dict) -> dict:
    """One line for the whole AWB plus each box. The most serious box decides the line."""
    packages = sorted(shipment.packages, key=lambda p: p.piece_number)
    if not any(p.package_id == shipment.shipment_number for p in packages):
        packages = [None, *packages]
    boxes = []
    for p in packages:
        tracking = p.package_id if p else shipment.shipment_number
        r = statuses.get(tracking)
        boxes.append({'tracking': tracking, 'main': tracking == shipment.shipment_number,
                      'weight': p.package_weight if p else None, 'weight_note': p.remarks if p else None,
                      'status': r.status if r else None, 'issue': r.issue if r else None, 'last_scan': r.last_scan if r else None,
                      'late': bool(r and r.late), 'claim': bool(r and r.claim), 'quiet': False})
    total = max(shipment.pieces or 1, len(boxes))
    newest = max((b['last_scan'] for b in boxes if b['last_scan']), default=None)
    for b in boxes:
        b['tone'] = _tone(b['status'])
        # Only worth saying when the other boxes have moved on without it.
        b['quiet'] = bool(b['status'] and b['status'] not in CLOSED.values() and b['last_scan']
                          and (newest - b['last_scan']).days >= QUIET_DAYS)
    label, tone = _headline([b for b in boxes if b['status'] or b['issue']], total)
    return {'label': label, 'tone': tone, 'total': total, 'numbered': len(boxes), 'boxes': boxes}


def _tone(status):
    return 'red' if status in RED else 'amber' if status in AMBER else 'green' if status == 'Delivered' else 'grey'


def _headline(known, total):
    if not known:
        return None, 'grey'

    def of(status):
        n = sum(b['status'] == status for b in known)
        return status if total == 1 else f'{status} · {n} of {total}'
    have = {b['status'] for b in known}
    if len(have & set(RED)) > 1:  # naming only the worst would hide the other box
        return f"{sum(b['status'] in RED for b in known)} of {total} with a problem", 'red'
    for status in RED + AMBER:
        if status in have:
            return of(status), _tone(status)
    # UPS may still say "In Transit" while CS has logged an issue: show the issue.
    if issues := [b['issue'] for b in known if b['issue'] and b['status'] not in CLOSED.values()]:
        worst = next((i for i in issues if i in RED or 'claim' in i.lower()), None)
        issue = worst or issues[0]
        return issue if total == 1 else f'{issue} · {issues.count(issue)} of {total}', 'red' if worst else 'amber'
    if quiet := sum(b['quiet'] for b in known):
        return f'{quiet} of {total} no recent scan', 'amber'
    delivered = sum(b['status'] == 'Delivered' for b in known)
    if delivered == total:
        return 'Delivered' if total == 1 else f'Delivered · {total} boxes', 'green'
    if delivered:
        return f'{delivered} of {total} delivered', 'grey'
    status = known[0]['status']
    if len(known) < total:
        return f'{status} · {len(known)} of {total} known', 'grey'
    return (of(status) if len(have) > 1 else status if total == 1 else f'{status} · {total} boxes'), 'grey'


def company_cases(db, company) -> dict:
    """This customer's CS cases, one per AWB. Matched by AWB or box number; a case whose AWB is
    not here yet is matched by the ICRIS inside its 1Z number. Never by name."""
    shipments = db.scalars(select(Shipment).options(selectinload(Shipment.packages)).where(
        Shipment.company_id == company.id, Shipment.id.in_(shipments_with(CsBoxStatus.tracking.is_not(None))))).all()
    icris = normalize_icris(company.icris_number)
    unlinked = db.scalars(select(CsBoxStatus).where(
        func.upper(func.substr(CsBoxStatus.tracking, 1, 8)) == f'1Z{icris}',
        ~exists().where(Package.package_id == CsBoxStatus.tracking),
        ~exists().where(Shipment.shipment_number == CsBoxStatus.tracking))).all() if len(icris) == 6 else []
    statuses = load_statuses(db, shipments) | {r.tracking: r for r in unlinked}
    since = date.today() - timedelta(days=RATE_DAYS)
    cases, had_problem = [], 0
    for s in [*shipments, *(SimpleNamespace(id=None, shipment_number=r.tracking, pieces=1, packages=[], shipment_date=None,
                                            import_country=None) for r in unlinked)]:
        known = [r for n in {s.shipment_number, *(p.package_id for p in s.packages)} if (r := statuses.get(n))]
        if s.id and s.shipment_date and s.shipment_date >= since:
            had_problem += any(r.issue or r.claim or r.status in RED + AMBER for r in known)
        cases.append({'shipment_id': s.id, 'tracking': s.shipment_number, 'shipment_date': s.shipment_date, 'country': s.import_country,
                      'cs': describe(s, statuses),
                      **{k: sum(getattr(r, k) for r in known) for k in ('is_open', 'problem', 'late', 'claim')}})
    cases.sort(key=lambda c: (bool(c['is_open']), bool(c['problem']), c['shipment_date'] or date.min), reverse=True)
    return {
        'updated_at': db.scalar(select(CrmSyncState.last_successful_sync_at).where(CrmSyncState.entity_type == STATE)),
        'totals': {k: {'awbs': sum(bool(c[k]) for c in cases), 'boxes': sum(c[k] for c in cases)} for k in ('is_open', 'late', 'claim')},
        'rate': {'days': RATE_DAYS, 'problems': had_problem, 'shipments': db.scalar(select(func.count()).select_from(Shipment).where(
            Shipment.company_id == company.id, Shipment.shipment_date >= since))},
        'cases': cases,
    }


def main():
    from .db import SessionLocal
    with SessionLocal() as db:
        try:
            count = sync_cs_status(db)
        except CsTrackerError as exc:
            raise SystemExit(str(exc)) from None
        db.commit()
        print(f'{count} box statuses copied from the CS tracker.')


if __name__ == '__main__':
    main()
