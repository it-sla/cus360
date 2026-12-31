"""Readers for the two spreadsheets UPS emails after each flight: "NP Manifest.xls" (the
shipments) and "HKG Manifest A.xlsx" (which carries the MAWB number, date and flight).

Reads only: returns plain data and never touches the database.

NP layout: one row per box, grouped by UPS's short shipment number. The first row of a
group carries the shipment's details, and its Shipment Weight is the TOTAL for the shipment;
later rows carry their own box weight. So never sum the weight column, and the first box's own
weight is not in the file. The app's tracking number (shipments.shipment_number) is the first
row's Package Id, not the short shipment number.
"""
import io
import re
from datetime import datetime

import openpyxl
import xlrd

from .utils import clean, decimal, extract_icris_from_tracking, integer

# Kept here, not in imports.py: the sync worker image has no pandas or rapidfuzz.
MANIFEST_HEADERS=["Shipment Number","Package Id","Pieces","Shipment Weight","Weight Unit","Bill Type","Shipper_Name","Shipper Address1","Shipper Address2","Shipper Address3","Shipper Postal Code","Shipper City Name","Export Country","Importer Name","Importer Adresse 1","Importer Adresse 2","Importer Adresse 3","Importer Postal Code","Importer City Name","Import Country","Importer Telephone Number","Description","Billing Term Field","Declared Value","Value Currency","TND"]
FIELD_MAP={"Pieces":"pieces","Shipment Weight":"shipment_weight","Weight Unit":"weight_unit","Bill Type":"bill_type","Shipper_Name":"shipper_name","Shipper Address1":"shipper_address_1","Shipper Address2":"shipper_address_2","Shipper Address3":"shipper_address_3","Shipper Postal Code":"shipper_postal_code","Shipper City Name":"shipper_city","Export Country":"export_country","Importer Name":"importer_name","Importer Adresse 1":"importer_address_1","Importer Adresse 2":"importer_address_2","Importer Adresse 3":"importer_address_3","Importer Postal Code":"importer_postal_code","Importer City Name":"importer_city","Import Country":"import_country","Importer Telephone Number":"importer_telephone","Description":"goods_description","Billing Term Field":"billing_term","Declared Value":"declared_value","Value Currency":"value_currency","TND":"tnd_value"}

SHEET = 'Query2'
PAY_TERMS = {'P/P': 'PP', 'F/C': 'FC', 'F/D': 'FD'}
# Read separately below because they need more than a trim.
_PARSED = {'Pieces', 'Shipment Weight', 'Weight Unit', 'Billing Term Field', 'Declared Value', 'TND'}


def read_np_manifest(data: bytes) -> dict:
    """Return {'shipments': [...], 'problems': [...]}.

    Raises ValueError when the file is not an NP Manifest at all. Anything wrong with an
    individual row is listed in `problems` instead, so a caller can hold the file for review.
    """
    try:
        sheet = xlrd.open_workbook(file_contents=data).sheet_by_name(SHEET)
    except Exception as exc:  # xlrd leaks assorted errors on damaged files
        raise ValueError(f'Not a readable NP Manifest: {exc}') from exc
    return parse_rows([sheet.row_values(i) for i in range(sheet.nrows)])


def parse_rows(rows: list[list]) -> dict:
    headers = [str(h).strip() for h in rows[0]] if rows else []
    missing = [h for h in MANIFEST_HEADERS if h not in headers]
    if missing:
        raise ValueError('Missing manifest columns: ' + ', '.join(missing))
    problems, groups, seen = [], {}, set()
    for number, values in enumerate(rows[1:], 2):
        row = {h: clean(v) for h, v in zip(headers, values)}
        if not any(row.values()):
            continue
        ups_number, tracking = row['Shipment Number'], (row['Package Id'] or '').upper()
        if not ups_number:
            problems.append(f'Row {number}: no shipment number')
            continue
        if not (len(tracking) == 18 and tracking.startswith('1Z') and tracking.isalnum()):
            problems.append(f'Row {number}: "{tracking}" is not a UPS tracking number')
            continue
        if tracking in seen:
            problems.append(f'Row {number}: {tracking} is listed twice')
            continue
        seen.add(tracking)
        groups.setdefault(ups_number, []).append((number, tracking, row))
    if not groups:
        raise ValueError('The manifest has no usable shipments')
    return {'shipments': [_shipment(k, v, problems) for k, v in groups.items()], 'problems': problems}


def _shipment(ups_number, boxes, problems):
    number, tracking, first = boxes[0]

    def num(row_number, row, column, convert=decimal):
        value = convert(row[column])
        if value is None and row[column] is not None:
            problems.append(f'Row {row_number}: {column} "{row[column]}" is not a number')
        return value

    shipment = {target: first[source] for source, target in FIELD_MAP.items() if source not in _PARSED}
    term = first['Billing Term Field']
    if term not in PAY_TERMS:
        problems.append(f'Row {number}: unknown billing term "{term or ""}"')
    if any((row['Weight Unit'] or '').upper() != 'KGS' for _, _, row in boxes):
        problems.append(f'{tracking}: weight is not in KGS')
    pieces = num(number, first, 'Pieces', integer)
    if pieces != len(boxes):
        problems.append(f'{tracking}: says {pieces} pieces but lists {len(boxes)}')
    shipment.update(
        shipment_number=tracking,
        ups_shipment_number=ups_number,
        icris=extract_icris_from_tracking(tracking),
        pay_term=PAY_TERMS.get(term),
        pieces=pieces,
        weight_kg=num(number, first, 'Shipment Weight'),
        declared_value=num(number, first, 'Declared Value'),
        tnd_value=num(number, first, 'TND'),
        packages=[{'package_id': t, 'weight_kg': None if i == 0 and len(boxes) > 1 else num(n, r, 'Shipment Weight')}
                  for i, (n, t, r) in enumerate(boxes)],
    )
    return shipment


def read_hkg_manifest(data: bytes) -> dict:
    """Return the MAWB number, date, flight and the set of box tracking numbers."""
    try:
        rows = list(openpyxl.load_workbook(io.BytesIO(data), data_only=True).worksheets[0].iter_rows(values_only=True))
    except Exception as exc:
        raise ValueError(f'Not a readable HKG Manifest: {exc}') from exc
    headers = [str(h or '').strip() for h in rows[0]] if rows else []
    wanted = ['Tracking Number', 'FlightNumber', 'Import Date', 'MAWB Number']
    if missing := [h for h in wanted if h not in headers]:
        raise ValueError('Missing HKG columns: ' + ', '.join(missing))
    records = [dict(zip(headers, r)) for r in rows[1:] if clean(dict(zip(headers, r))['Tracking Number'])]

    def only(column):
        values = {r[column] for r in records if clean(r[column])}
        if len(values) != 1:
            raise ValueError(f'HKG Manifest should have one {column}, found {len(values)}')
        return values.pop()

    mawb, day = re.sub(r'\D', '', str(only('MAWB Number'))), only('Import Date')
    if len(mawb) != 11:
        raise ValueError(f'HKG Manifest MAWB number "{mawb}" is not 11 digits')
    if not isinstance(day, datetime):
        raise ValueError(f'HKG Manifest date "{day}" is not a date')
    return {'mawb_number': mawb, 'manifest_date': day.date(), 'flight_number': clean(only('FlightNumber')),
            'tracking': {clean(r['Tracking Number']).upper() for r in records}}
