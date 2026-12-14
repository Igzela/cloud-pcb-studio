"""Check consistency of via motion diagnostics without interpreting an open as success."""
from pathlib import Path
import json
from ownership import digest

folder = Path(__file__).parent
for q in (16,64):
    reports = [json.loads((folder/f'open_via_{name}{q}.json').read_text())
               for name in ('limits','extension','spokes')]
    assert {r['source'] for r in reports}=={digest(folder/f'open_paths{q}.json')}
    assert all(len(r['results'])==2 for r in reports)
    for old,ext,run in zip(*(r['results'] for r in reports),strict=True):
        assert old['middle']==ext['middle']==run['middle']
        assert len(ext['moves'])==2 and ext['remaining_incident']==2
        assert ext['moves'][-1]['end']==ext['target']==run['target']
        assert all(t['distance_mm']==0 for t in ext['moves'][0]['adjacent']['rays'])
        limits = {tuple(t['direction']):t['distance_mm'] for t in ext['moves'][-1]['adjacent']['rays']}
        assert len(limits)==8 and len(run['trials'])==70
        assert any(t['signal'] for t in run['trials']) and any(not t['signal'] for t in run['trials'])
        for trial in run['trials']:
            assert 0<trial['mm']<=limits[tuple(trial['direction'])]
            rail = trial['rail']
            assert (rail is not None)==(trial['signal'] and trial['adjacent'])
            if rail:
                assert not rail['target'] and rail['via_mm']>.36 and rail['other_mm']>.15
print('saved via motion controls passed')
