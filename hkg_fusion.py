"""Merge HKIA passenger rows with a dated VariFlight 1 result."""
import re


def flight_key(value):
    return re.sub(r'[^A-Z0-9]', '', str(value or '').upper())


def has_status(value):
    return str(value or '').strip().casefold() not in {
        '', 'unknown', 'n/a', 'null', '未提供', '未知', '不詳', '不详'
    }


def airport_status(row):
    row = dict(row)
    if not has_status(row.get('status')):
        row['status'] = 'Scheduled'
        row['status_inferred'] = True
    return row


def coalesce_routes(rows):
    """Combine only records with the same flight number, date and scheduled time."""
    result, seen = [], {}
    for original in rows:
        row = dict(original)
        key = (row.get('date'), row.get('plan'), flight_key(row.get('flight')))
        if not key[2] or key not in seen:
            seen[key] = row
            result.append(row)
            continue
        prior = seen[key]
        for field, fallback in (('codes', 'code'), ('aliases', 'flight')):
            values = (prior.get(field) or [prior.get(fallback)]) + (row.get(field) or [row.get(fallback)])
            prior[field] = list(dict.fromkeys(v for v in values if v))
        for field in ('terminal', 'gate', 'hall', 'belt', 'status'):
            if not prior.get(field) and row.get(field):
                prior[field] = row[field]
    return result


def merge_rows(vf_rows, hk_rows):
    """Match within direction, date and remote airport, including codeshares."""
    index = {}
    for i, row in enumerate(hk_rows):
        for alias in row.get('aliases') or [row.get('flight')]:
            for code in row.get('codes') or [row.get('code')]:
                key = (row.get('date'), str(code or '').upper(), flight_key(alias))
                if key[1] and key[2]:
                    index.setdefault(key, set()).add(i)
    used = {}
    preferred = {}
    result = []
    for vf in vf_rows:
        row = dict(vf)
        key = (row.get('date'), str(row.get('code', '')).upper(), flight_key(row.get('flight')))
        candidates = index.get(key, set())
        if len(candidates) == 1:
            i = next(iter(candidates))
            hk = hk_rows[i]
            # Only a uniquely matched official physical flight may coalesce marketing codes.
            primary = flight_key(hk.get('flight'))
            is_primary = flight_key(vf.get('flight')) == primary
            row['flight'] = hk.get('flight') or row.get('flight')
            row['aliases'] = list(dict.fromkeys(flight_key(a) for a in
                [row['flight']] + (hk.get('aliases') or []) + [vf.get('flight')] if flight_key(a)))
            if hk.get('codes'):
                row['codes'] = list(hk['codes'])
            for field in ('terminal', 'gate'):
                if hk.get(field):
                    if field == 'terminal' and hk.get('terminal_inferred') and row.get('terminal'):
                        continue
                    row[field] = hk[field]
                    if field == 'terminal':
                        row['terminal_inferred'] = bool(hk.get('terminal_inferred'))
            if hk.get('hall'):
                row['hall'] = hk['hall']
            if hk.get('belt'):
                row['belt'] = hk['belt']
            if has_status(hk.get('status')):
                row['status'] = hk['status']
            elif not has_status(row.get('status')):
                row['status'] = 'Scheduled'
                row['status_inferred'] = True
            # A timestamp in the latest airport status supersedes older time fields.
            status_time = re.match(r'^(At gate|Est at|Dep|Landed)\s+(\d{1,2}:\d{2})', hk.get('status') or '', re.I)
            if status_time:
                row['actual'] = ''
                row['estimated'] = ''
            row['hkia_matched'] = True
            if i in used:
                if is_primary and not preferred[i]:
                    result[used[i]] = row
                    preferred[i] = True
                continue
            used[i] = len(result)
            preferred[i] = is_primary
        result.append(row)
    result.extend(airport_status(row) for i, row in enumerate(hk_rows) if i not in used)
    return sorted(result, key=lambda r: (r.get('date', ''), r.get('plan', ''), r.get('flight', '')))


def match_remote_hkia(rows, hk_rows, airport):
    """Add HKIA codeshares to remote flights without copying HKG times or status."""
    index = {}
    for hk in hk_rows:
        if airport not in (hk.get('codes') or [hk.get('code')]):
            continue
        for alias in hk.get('aliases') or [hk.get('flight')]:
            key = (hk.get('date'), flight_key(alias))
            if key[1]:
                index.setdefault(key, []).append(hk)
    result, matched = [], False
    for original in rows:
        row = dict(original)
        if row.get('code') == 'HKG':
            candidates = index.get((row.get('date'), flight_key(row.get('flight'))), [])
            if len(candidates) == 1:
                hk = candidates[0]
                row['aliases'] = list(dict.fromkeys([row.get('flight')] +
                    (hk.get('aliases') or [hk.get('flight')])))
                row['hkia_matched'] = True
                matched = True
        result.append(row)
    return result, matched
