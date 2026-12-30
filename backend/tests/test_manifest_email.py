"""All values are made up; no real customer data."""
from decimal import Decimal

import pytest

from app.imports import MANIFEST_HEADERS
from app.manifest_email import parse_rows, read_np_manifest

FIRST = {'Pieces': 1.0, 'Weight Unit': 'KGS', 'Bill Type': 'Non Document', 'Shipper_Name': 'TEST RUGS',
         'Importer Name': 'SAMPLE BUYER', 'Import Country': 'US', 'Billing Term Field': 'P/P',
         'Declared Value': 10.0, 'Value Currency': 'USD'}
BOX1, BOX2 = '1ZTEST010000000001', '1ZTEST010000000002'


def sheet(*rows):
    return [MANIFEST_HEADERS] + [[r.get(h, '') for h in MANIFEST_HEADERS] for r in rows]


def row(number='TEST01AAAAA', package=BOX1, weight=5.0, **extra):
    return {'Shipment Number': number, 'Package Id': package, 'Shipment Weight': weight, **extra}


def test_first_row_weight_is_the_shipment_total_not_a_box():
    result = parse_rows(sheet(
        row(weight=62.0, **{**FIRST, 'Pieces': 2.0}),
        row(package=BOX2, weight=23.0, **{'Weight Unit': 'Kgs', 'Billing Term Field': 'P/P'})))
    [s] = result['shipments']
    assert result['problems'] == []
    assert (s['shipment_number'], s['ups_shipment_number'], s['icris']) == (BOX1, 'TEST01AAAAA', 'TEST01')
    assert (s['weight_kg'], s['pieces'], s['pay_term']) == (Decimal(62), 2, 'PP')
    assert [(p['package_id'], p['weight_kg']) for p in s['packages']] == [(BOX1, None), (BOX2, 23)]


def test_single_box_keeps_its_weight_and_country_na_is_not_blank():
    [s] = parse_rows(sheet(row(**{**FIRST, 'Import Country': 'NA'})))['shipments']
    assert s['packages'][0]['weight_kg'] == 5
    assert s['import_country'] == 'NA'


@pytest.mark.parametrize('rows,expected', [
    ([row(**FIRST), row(**FIRST)], 'listed twice'),
    ([row(**FIRST), row(package='ABC', **FIRST)], 'not a UPS tracking number'),
    ([row(**FIRST), row(number='', package=BOX2, **FIRST)], 'no shipment number'),
    ([row(**{**FIRST, 'Pieces': 3.0})], 'says 3 pieces but lists 1'),
    ([row(**{**FIRST, 'Billing Term Field': 'X/X'})], 'unknown billing term'),
    ([row(**{**FIRST, 'Weight Unit': 'LBS'})], 'not in KGS'),
    ([row(weight='heavy', **FIRST)], 'is not a number'),
])
def test_bad_rows_are_reported(rows, expected):
    result = parse_rows(sheet(*rows))
    assert len(result['shipments']) == 1
    assert any(expected in p for p in result['problems'])


def test_wrong_files_are_refused():
    with pytest.raises(ValueError, match='Missing manifest columns: Package Id'):
        parse_rows([[h for h in MANIFEST_HEADERS if h != 'Package Id']])
    with pytest.raises(ValueError, match='no usable shipments'):
        parse_rows(sheet())
    with pytest.raises(ValueError, match='Not a readable NP Manifest'):
        read_np_manifest(b'not a spreadsheet')
