"""Compare native controls, including the cost of dropping fixed copper on SES import."""
from collections import Counter
from uuid import uuid5, NAMESPACE_URL
from tempfile import TemporaryDirectory
from seed import sha256, json, sys, Path, Board
from verify import audit, Segment, Position
from cloud_pcb.layout_route.dsn_ses_bridge import merge_ses_into_board


def check(folder, source, info, record):
    net = record['net']
    row, = [r for r in info['candidates'] if r['net']==net and r['0.16']['count']]
    if sha256(source.read_bytes()).hexdigest() != info['source']:
        raise ValueError('source board changed')
    counts, hashes, unconnected, drc, restored = [], [], [], [], []
    for arm in ['source','locked']:
        path = folder/arm
        if sha256((path/'board.dsn').read_bytes()).hexdigest() != record[arm]:
            raise ValueError('DSN changed')
        report = json.loads((path/'report.json').read_text())
        stats = report['stats']
        unresolved = Counter(x['net'] for x in report['unrouted'])
        if stats['unrouted'] != stats['unrouted_ignored_classes'] or stats['unrouted'] != unresolved.total():
            raise ValueError('unexpected routing work')
        counts.append(stats['unrouted'])
        unconnected.append(unresolved)
        drc.append(sorted(json.dumps(v,sort_keys=True) for v in report['clearance_violations']))
        ses = path/'result.ses'
        hashes.append(sha256(ses.read_bytes()).hexdigest())
        board = Board.from_file(str(source))
        if arm == 'locked':
            number, = [n.number for n in board.nets if n.name==net]
            points = row['0.16']['points']
            for (x,y),(u,v) in zip(points, points[1:]):
                board.traceItems.append(Segment(start=Position(X=x,Y=y), end=Position(X=u,Y=v),
                                               width=.16, tstamp=str(uuid5(NAMESPACE_URL,f"seed/{net}/{x}/{y}")), layer=row['layer'], net=number))
        board, parsed = merge_ses_into_board(board, ses)
        if parsed['segments'] or parsed['vias']:
            raise ValueError('Unexpected SES copper')
        with TemporaryDirectory() as tmp:
            saved = Path(tmp)/'result.kicad_pcb'
            board.to_file(str(saved))
            result = audit(Board.from_file(str(saved)))
        if result['lvs_shorts'] or result['via_in_pad_violations']:
            raise ValueError('electrical regression')
        restored.append(Counter(a['net'] for a in result['lvs_opens']))
    if hashes[0]!=hashes[1] or drc[0]!=drc[1]:
        raise ValueError('control drift')
    for left,right in [unconnected, restored]:
        if left != right + Counter([net]) or right[net]:
            raise ValueError('unexpected connectivity delta')
    return dict(net=net, native_unrouted=counts, retained_clearance_records=len(drc[0]),
                ses_sha256=hashes, electrical_open_nets=[r.total() for r in restored])


if __name__ == '__main__':
    folder = Path(__file__).parent
    info = json.loads((folder/'screen.json').read_text())
    seeds = json.loads((folder/'seed.json').read_text())
    print(json.dumps({case:check(Path(sys.argv[2])/case,Path(sys.argv[1])/case/'board_unrouted.kicad_pcb',
                     info[case], rows[0]) for case,rows in seeds.items() if rows},indent=2))
