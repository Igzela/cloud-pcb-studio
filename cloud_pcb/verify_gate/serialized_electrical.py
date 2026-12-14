"""Recompute electrical evidence for a saved four-layer optimization candidate."""
import json

from shapely.errors import GEOSException

from cloud_pcb.verify_gate.gerber_drc import audit_general_board


def _canonical(rows):
    """Ignore traversal order and union-find IDs, preserving pad groups and multiplicities."""
    if not isinstance(rows, list):
        return None
    normalized = []
    for row in rows:
        if not isinstance(row, dict):
            return None
        item = row.copy()
        if 'pad_groups' in item:
            groups = item['pad_groups']
            if not isinstance(groups, dict) or not all(
                isinstance(group, list) and all(isinstance(label, str) for label in group)
                for group in groups.values()
            ):
                return None
            item['pad_groups'] = sorted(sorted(group) for group in groups.values())
        normalized.append(json.dumps(item, sort_keys=True))
    return sorted(normalized)


def recheck_electrical(board, claimed):
    """Require validated pad inventory first. Ignore unrelated mechanical and RF fields."""
    table = {net.number: net.name for net in board.nets}
    for i, track in enumerate(board.traceItems):
        if type(track.net) is not int or not table.get(track.net):
            return dict(status='UNKNOWN', error=f'unresolved track or via net at index {i}')
    for i, zone in enumerate(board.zones):
        if zone.filledPolygons and (type(zone.net) is not int or not table.get(zone.net)
                                    or table[zone.net] != zone.netName):
            return dict(status='UNKNOWN', error=f'unresolved filled zone net at index {i}')
    try:
        measured = audit_general_board(board, {'components': []}, {}, [], drilled=True)
    except (ValueError, KeyError, GEOSException) as exc:
        return dict(status='UNKNOWN', error=str(exc))
    fields = ('lvs_opens', 'lvs_shorts', 'via_in_pad_violations')
    # Router claims describe the uncut copper. Compare like for like, then
    # gate on actual connectivity after removing the non-plated holes.
    nominal = dict(measured, lvs_opens=measured['nominal_lvs_opens'])
    mismatches = [key for key in fields if _canonical(claimed.get(key)) != _canonical(nominal[key])]
    return dict(status='FAIL' if mismatches or any(measured[k] for k in fields) else 'PASS',
                mismatches=mismatches, **{key: measured[key] for key in (*fields, 'lvs_open_locations', 'nominal_lvs_opens')})
