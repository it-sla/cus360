"""Users panel checklist: every email send to a known user is recorded (sent/failed) and
the admin users list reports the latest attempt per kind."""
import smtplib
import uuid
from unittest.mock import MagicMock, patch

from sqlalchemy import text

from app import email_notifications as en
from app.db import SessionLocal
from app.models import User


def _smtp_on():
    return (patch.object(en.settings, 'smtp_username', 'fake@gmail.com'),
            patch.object(en.settings.smtp_password, 'get_secret_value', return_value='fake-app-password'))


def _user_row(client, email):
    res = client.get('/api/v1/admin/users', params={'q': email})
    assert res.status_code == 200
    return next(u for u in res.json()['items'] if u['email'] == email)


def test_setup_email_sent_then_failed_shows_latest_status(client):
    email = f'setup-{uuid.uuid4().hex[:8]}@test.example'
    created = client.post('/api/v1/admin/users', json={'email': email, 'display_name': 'Setup Mail Test', 'role': 'user'})
    assert created.status_code == 201
    uid = created.json()['id']
    assert _user_row(client, email)['emails'] == {}
    try:
        ok_cm = MagicMock()
        a, b = _smtp_on()
        with a, b, patch('app.email_notifications.smtplib.SMTP', return_value=ok_cm):
            res = client.post(f'/api/v1/admin/users/{uid}/send-setup-email')
        assert res.status_code == 200
        body = res.json()
        assert body['sent'] is True and body['setup_link']
        assert ok_cm.__enter__.return_value.sendmail.call_args.args[1] == [email]
        row = _user_row(client, email)
        assert row['emails']['setup']['status'] == 'sent'
        assert row['setup_link_expires_at']

        a, b = _smtp_on()
        with a, b, patch('app.email_notifications.smtplib.SMTP', side_effect=smtplib.SMTPAuthenticationError(535, b'bad')):
            res = client.post(f'/api/v1/admin/users/{uid}/send-setup-email')
        assert res.json()['sent'] is False
        setup = _user_row(client, email)['emails']['setup']
        assert setup['status'] == 'failed' and setup['error'] == 'SMTPAuthenticationError'
    finally:
        db = SessionLocal()
        db.execute(text("DELETE FROM activity_logs WHERE entity_id = :id"), {'id': uid})
        db.execute(text("DELETE FROM users WHERE id = :id"), {'id': uid})
        db.commit(); db.close()


def test_setup_email_without_smtp_is_recorded_as_failed(client):
    email = f'nosmtp-{uuid.uuid4().hex[:8]}@test.example'
    uid = client.post('/api/v1/admin/users', json={'email': email, 'display_name': 'No SMTP', 'role': 'user'}).json()['id']
    try:
        with patch.object(en.settings, 'smtp_username', ''), \
             patch('app.email_notifications.smtplib.SMTP') as smtp:
            res = client.post(f'/api/v1/admin/users/{uid}/send-setup-email')
        body = res.json()
        assert body['sent'] is False and body['smtp_configured'] is False and body['setup_link']
        smtp.assert_not_called()
        setup = _user_row(client, email)['emails']['setup']
        assert setup['status'] == 'failed' and setup['error'] == 'SMTP not configured'
    finally:
        db = SessionLocal()
        db.execute(text("DELETE FROM activity_logs WHERE entity_id = :id"), {'id': uid})
        db.execute(text("DELETE FROM users WHERE id = :id"), {'id': uid})
        db.commit(); db.close()


def test_alert_sends_are_recorded_per_user():
    """_send_email with a user records an email_sent row tagged with its kind; without a
    user (no db/user passed) it records nothing."""
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.email == 'test-admin@customer360.test').one()
        a, b = _smtp_on()
        with a, b, patch('app.email_notifications.smtplib.SMTP', return_value=MagicMock()):
            assert en._send_email(u.email, 's', 't', 'h', db=db, user=u, kind='weekly_report') is True
            assert en._send_email(u.email, 's', 't', 'h') is True
        db.flush()
        n = db.execute(text("""SELECT count(*) FROM activity_logs WHERE entity_id = :id AND action = 'email_sent'
                               AND metadata_json->>'kind' = 'weekly_report' AND created_at > now() - interval '1 minute'"""),
                       {'id': u.id}).scalar()
        assert n == 1
    finally:
        db.rollback(); db.close()


def test_sales_leads_get_summary_emails_users_do_not(client):
    """Sales leads are on the company-wide mailing lists (digest, breach alert, weekly
    report) alongside admins; plain users never are."""
    ids, sent = [], []
    try:
        for role in ('sales_lead', 'user'):
            email = f'{role}-{uuid.uuid4().hex[:8]}@test.example'
            ids.append((client.post('/api/v1/admin/users', json={'email': email, 'display_name': role, 'role': role}).json()['id'], email))
        db = SessionLocal()
        try:
            with patch.object(en.settings, 'weekly_report_email_enabled', True), \
                 patch.object(en, '_smtp_configured', return_value=True), \
                 patch.object(en, '_send_email', side_effect=lambda to, *a, **k: sent.append(to) or True):
                en.send_weekly_report(db)
        finally:
            db.rollback(); db.close()
        assert ids[0][1] in sent
        assert ids[1][1] not in sent
    finally:
        db = SessionLocal()
        for uid, _ in ids:
            db.execute(text("DELETE FROM activity_logs WHERE entity_id = :id"), {'id': uid})
            db.execute(text("DELETE FROM users WHERE id = :id"), {'id': uid})
        db.commit(); db.close()


def test_immediate_breach_alert_reads_legacy_notified_list():
    """The live state row was still in the old {"notified_company_ids": [...]} shape, which
    crashed every run (TypeError on list >= str). It must load, count those companies as
    already alerted (no burst of old breaches), and be rewritten in the {id: ts} shape."""
    from sqlalchemy import select
    from app.models import CrmSyncState
    from app.tier_alerts import get_tier_shipping_gap_breaches
    db = SessionLocal()
    state = db.scalar(select(CrmSyncState).where(CrmSyncState.entity_type == en._IMMEDIATE_NOTIFIED_ENTITY))
    original = dict(state.cursor_json or {}) if state else None
    sent = []
    try:
        ids = [b['company_id'] for b in get_tier_shipping_gap_breaches(db)]
        if not state:
            state = CrmSyncState(entity_type=en._IMMEDIATE_NOTIFIED_ENTITY, cursor_json={})
            db.add(state)
        state.cursor_json = {'notified_company_ids': ids + ['00000000-0000-0000-0000-00000000dead']}
        db.commit()
        with patch.object(en.settings, 'tier_alert_email_enabled', True), \
             patch.object(en, '_smtp_configured', return_value=True), \
             patch.object(en, '_send_email', side_effect=lambda to, *a, **k: sent.append(to) or True):
            result = en.send_immediate_tier_breach_emails(db)
        assert result['new_breaches'] == 0 and sent == []
        db.refresh(state)
        assert 'notified_company_ids' not in state.cursor_json
        assert set(ids) <= set(state.cursor_json)
        assert all(isinstance(v, str) for v in state.cursor_json.values())
    finally:
        if original is None:
            db.execute(text("DELETE FROM crm_sync_state WHERE entity_type = :e"), {'e': en._IMMEDIATE_NOTIFIED_ENTITY})
        else:
            state.cursor_json = original
        db.commit(); db.close()
