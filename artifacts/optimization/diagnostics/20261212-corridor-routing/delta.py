"""Report every change of net identity and every skew status change, even at equal totals."""
from pathlib import Path
import json
import sys


def delta(data):
    a,b = data['source'],data['locked']
    def opens(x):
        return {item['net'] for item in x['lvs_opens']}
    def statuses(x):
        return {(item['pos_net'],item['neg_net']):item['status'] for item in x['pairs']}
    old,new = statuses(a),statuses(b)
    if old.keys() != new.keys() or len(old)!=len(a['pairs']) or len(new)!=len(b['pairs']):
        raise ValueError('Pair inventory changed')
    return dict(target=data['target'], target_open=[data['target'] in opens(x) for x in (a,b)],
                fixed_preserved=b['preserved']['passed'], target_repeated_in_session=b['target_in_ses'],
                unrouted=[x['stats']['unrouted'] for x in (a,b)],
                native_violations=[x['stats']['violations'] for x in (a,b)],
                opens=[len(opens(x)) for x in (a,b)],
                new_opens=sorted(opens(b)-opens(a)), resolved=sorted(opens(a)-opens(b)),
                pair_changes=[dict(nets=pair,before=old[pair],after=new[pair])
                              for pair in old if old[pair]!=new[pair]],
                reference_status=data['reference']['status'],
                reference_delta_mm2={k:v.get('change_mm2') for k,v in data['reference']['layers'].items()})


if __name__ == '__main__':
    root = Path(sys.argv[1])
    print(json.dumps({case:delta(json.loads((root/case/'audit.json').read_text()))
                      for case in ('case1','case4','case5')},indent=2))
